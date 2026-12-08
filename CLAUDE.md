# CLAUDE.md — fogos_triage

Contexto para o Claude Code. Sistema operacional de previsão e triagem de
incêndios florestais para Portugal (apoio à decisão ANEPC/bombeiros).

## O que o sistema faz

A partir das ocorrências da API fogos.pt, com dados de terreno e
meteorologia, calcula o comportamento esperado do fogo (taxa de propagação,
intensidade, comprimento de chama) e classifica cada ocorrência por
prioridade de intervenção P1-P4. Usa o motor Rothermel-Andrews 2018 + Byram
+ Van Wagner, sobre os modelos de combustível portugueses (Fernandes 2009).

## Arquitetura

Quatro componentes:
- **worker** (`services/worker/`) — faz polling à fogos.pt a cada 120s,
  ingere ocorrências, corre triagem, persiste no Postgres
- **API** (`services/api/`) — FastAPI, expõe os dados em REST
- **PostgreSQL + PostGIS** — 6 tabelas + 1 view
- **redis** — fila para simulações ForeFire (ainda não usada)

Regra de dependências fundamental: `services/` depende de `src/`, NUNCA o
contrário. O `src/fogos_triage/` é uma biblioteca pura (motor de fogo,
domínio, repositórios) — não conhece HTTP nem filas. Manter esta separação.

## Estrutura

```
src/fogos_triage/      biblioteca (importável, sem efeitos secundários)
  engine.py            adapter para wildfire_ROS_models (motor de fogo)
  triage.py            serviço de triagem + scoring P1-P4
  fuel_models.py       loader dos modelos de combustível PT
  schemas.py           dataclasses do domínio
  landscape.py         leitura dos rasters TIFF
  weather.py           Open-Meteo + wind adjustment + humidades
  ingestion/           cliente fogos.pt + adapters
  db/                  repositórios asyncpg
services/worker/       processo de ingestão + triagem
services/api/          API REST FastAPI
migrations/            schema SQL (PostGIS)
tests/                 testes (ver secção Testes)
```

## Comandos

```bash
# Subir tudo (Docker)
docker compose up postgres -d
docker compose up worker -d --build
docker compose up api -d --build

# IMPORTANTE: o comando é "docker compose" (com espaço), não "docker-compose"

# Testes que não precisam de Postgres
python tests/test_pipeline.py
python tests/test_api_integration.py    # 39 testes

# Testes que precisam de Postgres a correr
export DATABASE_URL=postgresql://localhost/fogos
python tests/test_e2e_postgres.py
python tests/test_open_meteo.py

# API local sem Docker
uvicorn services.api.main:app --reload --port 8000
```

## Armadilhas conhecidas (IMPORTANTE)

Estas foram descobertas a testar — não são óbvias a olhar para o código:

1. **Dockerfiles precisam de `git` e `scikit-learn`.** A imagem
   `python:3.12-slim` não traz `git` (necessário para o pip instalar a
   wildfire_ROS_models do GitHub). E a wildfire_ROS_models precisa de
   `scikit-learn` em runtime. Ambos têm de estar no `apt-get`/`pip install`
   dos dois Dockerfiles (worker e api). Sem eles: o build falha, ou o motor
   de fogo carrega a devolver zeros (`chamas 0.0m`).

2. **`DEV_MODE=true` usa terreno FALSO.** Com DEV_MODE, o worker usa um
   MockLandscapeReader — terreno fixo igual para todo o país (FM227, pinhal,
   400m, 15° declive). As triagens funcionam mas NÃO são previsões reais.
   Para terreno real: pôr os 7 TIFFs em `data/landscape/` e DEV_MODE=false.

3. **fogos.pt está atrás de Cloudflare.** O cliente usa `curl_cffi`
   (impersona Chrome) para passar. Se der 403, pode ser bloqueio de IP —
   ver README. NUNCA usar httpx simples para a fogos.pt.

4. **asyncpg não desserializa JSONB por defeito.** Vem como string. O pool
   tem de ser criado com `init_pool()` (que regista codecs JSON) ou
   passando `init=_init_connection`. Sem isso, colunas como `scenarios_json`
   rebentam ao ler.

5. **A view `active_fires_with_triage` filtra `is_active`/`is_terminated`
   internamente e não as expõe.** Queries contra a VIEW não podem referir
   essas colunas. Queries contra a TABELA `occurrences` podem.

6. **Naturezas relevantes para triagem:** 3101 (Povoamento Florestal),
   3103 (Mato), 3105 (Agrícola), 3109 (Gestão de Combustível). As de
   queimada/prevenção (3111, 4335) NÃO disparam triagem — é por design.

## Meteorologia

A triagem usa **Open-Meteo** (API aberta, sem autenticação) para a meteo no
ponto exato do fogo. O worker chama `fetch_open_meteo()`, grava o snapshot
em `weather_snapshots` (com `source='open_meteo'`), e usa-o na triagem.
Se o Open-Meteo falhar, há fallback para defaults conservadores.

Nota: a fogos.pt também traz meteo IPMA anexa, mas optou-se por Open-Meteo
por dar interpolação à coordenada (a IPMA é da estação mais próxima, que
pode estar a 15-20 km). A função `fogos_weather_to_conditions` em
`ingestion/adapters.py` ainda existe mas já não é usada na triagem.

## Convenções

- Unidades internas do motor: English Units (Rothermel). Conversão para
  SI/métrico só na fronteira (API, logs). Outputs ao utilizador em m/min,
  kW/m, metros.
- SQL direto com asyncpg, sem ORM (decisão deliberada — queries poucas,
  PostGIS mais simples assim, container mais leve).
- API: schemas Pydantic em `services/api/schemas.py` são uma camada de
  tradução — o domínio (`src/`) usa dataclasses e não conhece a API.
- Prioridades: P1≥70, P2 50-70, P3 25-50, P4<25.
- Categorias tácticas por comprimento de chama: <1.2m manual; 1.2-2.4m
  direto difícil; 2.4-3.4m máquinas; >3.4m indireto.

## Testes

- `test_pipeline.py`, `test_aggregation.py` — motor de fogo (sem Postgres)
- `test_parser_offline.py` — parser fogos.pt com payload cacheado
- `test_api_smoke.py`, `test_api_integration.py` — API (TestClient, mocks)
- `test_e2e_postgres.py` — cadeia completa (precisa de Postgres; sem
  Docker, um Postgres+PostGIS temporário via `mamba create -p ~/pgtest
  postgresql postgis` serve)
- `test_grelha_chegada.py` — grelha à hora de chegada (geometria sintética)
- `test_triage_freeze.py`, `test_extincao.py`, `test_paragem_noite.py`,
  `test_copas_projecoes.py` — sem Postgres
- `test_vento_fraco.py` — aviso de vento fraco do simulador (sem Postgres)
- `test_open_meteo.py` — fluxo de meteo (precisa de Postgres)
- `test_fogos_client.py` — cliente fogos.pt (precisa de internet)

Antes de dar por concluída uma alteração, correr pelo menos
`test_api_integration.py` e, se mexeu na BD, `test_e2e_postgres.py`.

## Estado atual

Funcional e testado: motor de fogo, worker, schema PostGIS, API REST
(9 endpoints), ingestão fogos.pt, Open-Meteo. Testado localmente em Docker
de ponta a ponta.

Por fazer (próximos passos, por ordem sugerida):
- Setup Railway para deploy (os Dockerfiles e railway.json já existem)
- ForeFire-runner em container (simulação detalhada — estrutura de
  `simulation_jobs` e endpoints `/simulate`, `/jobs` já preparada)
- Validação histórica contra incêndios ICNF
- Frontend desktop (React + MapLibre) — consome a API REST
- Distância a aglomerados populacionais (CAOP + OSM) para o scoring

## Humidade dos combustíveis vivos (LFMC)

Vem de `src/fogos_triage/lfmc_climatologia.py`: climatologia sazonal
(harmónicas no dia do ano) + precipitação acumulada a 180 dias, ajustada
a 1339 medições de campo do ICNF (`LFM/`). Coeficientes em
`data/lfmc_climatologia_pt.csv`, reajustáveis com
`scripts/ajusta_lfmc_climatologia.py`.

Substituiu a estimativa por VIIRS/Yebra 2007, **removida** por reprovar
na validação: no herbáceo dava viés de +110 pontos percentuais e
correlação zero (r = −0.03) com o terreno. Não tentar voltar aos modelos
MODIS "recomendados" pelos autores — foram testados e são piores. Ver
`LFMC_CLIMATOLOGIA_PLAN.md`, que registra tudo o que foi testado e
rejeitado.

A curva do herbáceo só é válida entre 1 de Maio e 29 de Setembro (DJ
122-272, onde há medições); fora dela devolve um valor verde declarado no
CSV. Sem esse limite a harmónica extrapola para −354% em Janeiro.

## Triagem: vizinhança, coordenada e extinção

- **Vizinhança:** o combustível dominante é escolhido por maioria simples
  (não combustíveis incluídos) num raio de **300 m** (`NEIGHBOURHOOD_RADIUS_M`,
  amostragem a 30 m). Contra o SGIF 2026, na coordenada final dá AUC 0.81
  para fogos ≥ 100 ha.
- **Triagem provisória:** a 1.ª triagem usa a 1.ª coordenada da fogos.pt,
  muitas vezes o centro da localidade (625 m do fogo, mediana). Fica
  `coord_provisional = TRUE` até uma correção de localização.
- **Re-triagem:** refaz-se quando a coordenada muda mais de 50 m (ver
  `triage_state`), **mesmo com a ocorrência já terminada**. A fogos.pt
  corrige muitas vezes a coordenada ao fechar; antes, 18% das ocorrências
  nunca eram triadas no ponto final.
- **Histórico de localização:** `occurrence_history` guarda a coordenada
  (migração 007); `change_type = 'location'` quando só ela muda.
- **Capacidade de extinção:** `extincao.py` tem as classes de Alexander
  (5 classes, por omissão) e de Andrews & Rothermel (4). Os limiares estão
  em `LIMIARES_EXTINCAO.md`. A API devolve `extinction_class/label/text`
  por cenário, calculados da FLI; não ficam guardados na BD.
- **Antes de cada deploy que mexa na triagem:** correr
  `python scripts/validacao_sgif/avalia_triagem.py`. Compara com o SGIF
  2026, com referência de AUC ≥ 100 ha de 0.81 (coordenada final) e 0.67
  (1.ª coordenada).

## Fogo de copas e projeções

- `crown_fire.py`: iniciação Van Wagner 1977, velocidade Cruz et al. 2005
  (ativo/passivo pelo CAC), fração de copa ardida (forma CFFDRS no
  passivo), intensidade com a copa e chama de Thomas.
- **Triagem: só aviso.** `_check_crown` marca o `fire_type`
  (TORCHING/CROWNING) e preenche `crown_*`, mas a ROS, a FLI, a chama e a
  severidade continuam as de superfície.
- **Simulador:** `fogo_copas=False` por omissão (True só para estudos).
  No PT-FireSprd piorou os perímetros, porque a forma da elipse continua a
  de superfície.
- **Porquê:** o copado do landscape de produção (`Landscape_COS_2025_cog.tif`)
  não é fiável:
  - CBD constante por modelo de combustível;
  - copa em píxeis com TreeCoverDensity = 0 (12.7% dos píxeis);
  - CBH ≈ 0.3–0.4 × SH, mediana 0.9 m: a copa "arde" com qualquer fogo.

  Ver `COPADO_PLAN.md`; está parado à espera de informação sobre a origem
  das bandas.
- `spotting.py`: distância máxima de projeção de Albini (superfície 1983;
  copas ativas, Albini et al. 2012), porta direta do `behave` do Missoula
  Fire Lab com as mesmas constantes. `tests/test_copas_projecoes.py` bate
  com os valores dos testes oficiais.
  - Só terreno plano; sem árvores isoladas.
  - Na triagem, só a de superfície, como indicador. O simulador não lança
    focos secundários.

## Simulador: omissões (desde 2026-12-07)

- Rajadas (`use_gusts=True`), LB `alexander_10m` (`MODELO_LB_OMISSAO`) e
  herbáceo `borda_chuva` (`lfmc_borda_chuva`: depois de 29/09 o pasto só
  reverdece com 50 mm de chuva). É a melhor variante do PT-FireSprd com o
  COS 2025 e a única com a forma certa.
- A triagem continua com a climatologia simples (sem `borda_chuva`), porque
  foi assim que foi validada contra o SGIF.
- `scripts/validacao_ptfiresprd/perimetros.py` mantém `--lb
  anderson_meia_chama` por omissão, para os nomes das saídas não mudarem.
- **Duração até 72 h** (`DURACAO_MAX_H`; opções 1–24, 36, 48, 72 h). Na
  produção, dos fogos com pico ≥ 200 operacionais o p95 até "Em
  Resolução" é 49.5 h e só um passa as 72 h. Acima de 24 h, sem
  resolução fixada, o simulador corre a 30 m (`RESOLUCAO_LONGA_M`): a
  10 m, 28.5 h levavam ~5 min; a 30 m, 72 h num fogo de 6 500 ha levam
  ~6 min. Até 24 h fica a nativa (10 m). Perímetros até às 72 h.
- **Vento fraco (S3):** se o vento sustentado médio nas horas simuladas
  for < 3 m/s (`VENTO_FRACO_MS`), o `meta.vento_fraco` leva a média e as
  horas fracas, e a interface mostra um aviso de que a direção é pouco
  fiável. Com < 3 m/s, o ERA5 fica a 73° (mediana) da direção observada.
  Um conjunto de 8 direções foi testado e rejeitado
  (`scripts/validacao_ptfiresprd/direcoes_incertas.py`): não melhora,
  porque o que falha é a área e não a direção.

## Simulação a partir da ocorrência: ignição editável (F2)

- `POST /simulate` aceita `ignition_lat`/`ignition_lon` (os dois ou
  nenhum). Sem eles, usa a coordenada atual da ocorrência (a última da
  fogos.pt). O job confirma que o ponto está dentro do landscape.
- `simulation_jobs` guarda o ponto usado e o da ocorrência (migração 008).
  O `meta` do resultado traz `occurrence_point` e `ignition_offset_m`.
- `GET /tiles/fuel-model/point?lat=&lon=` (sem API key, como os tiles)
  devolve o modelo sob o marcador: `fuel_model_raw` distingue urbano,
  regadio, água e rocha; `burnable` e `inside`.
- Frontend: marcador arrastável ou clique no mapa, "Repor local da
  ocorrência". Avisos para coordenada provisória, não combustível e
  desvio > 5 km. Botão "Simular" também nos cartões da Lista.

## Grelha à hora de chegada e capacidade de extinção por período (F1)

- `grelha_chegada.py` substitui a grelha da hora 0 (`_build_ros_grid`,
  removida). É preenchida dentro do `_propagate`: em cada passo, as células
  por arder junto à frente que ficaram dentro do polígono recebem `t_h` e
  os valores do ponto da frente mais próximo. Em cada perímetro há uma
  varrida completa. Só onde arde; não depende do `bbox_km`.
- **ROS local ≠ ROS do vértice.** O `ros` de cada vértice em `verts` é o
  da cabeça (Rothermel na direção máxima). A grelha usa a velocidade
  **normal** (deslocamento de Richards projetado na normal à frente) e
  FLI = FLI_cabeça × R_local / R_cabeça. É isso que distingue cabeça,
  flancos e cauda.
- Aviso de copas por célula: FLI local ≥ I₀ de Van Wagner com a CBH do
  píxel. Só sinal (o copado do COS 2025 dá avisos a mais).
- O resultado traz `pixel_grid` (células com `t_h`, `ros_m_min`, `fi_kw_m`,
  `flame_m`, `classe` de Alexander, `classe_ar`, `copas`; `inicial` no
  perímetro dado), `periodos` (um por intervalo entre perímetros: área,
  ha/h, m/h, ROS/FLI/chama máx e p90, área por classe, % da frente por
  classe, classe da cabeça e dos flancos, copas) e `extincao` (limiares e
  textos de `extincao.py`). Mais de 20 000 células → blocos k×k no GeoJSON
  (as estatísticas usam sempre a grelha fina).
- Cabeça = pontos da frente com R_local ≥ 0.6 × R do ponto mais rápido da
  frente (classe = a pior); flancos = 0.2–0.6 (classe = a dominante).
- Custo: +12% sobre a propagação a 10 m. Sem a grelha antiga (~17 s), a
  simulação fica mais rápida do que antes.
- Interface: camadas "Classe" (Alexander / Andrews & Rothermel) e
  "Chegada", seletor "ardido até t", tabela por período com o texto de
  capacidade de extinção. Resultados antigos abrem com ROS/FLI/Chama.
- `scripts/comparacao_anepc/simula.py` resume a `pixel_grid`: desde o F1
  são valores da frente local (mais baixos do que os da cabeça), não
  comparáveis com corridas anteriores.

## Landscape

- Um só landscape, o de produção: `Landscape_COS_2025_cog.tif` (R2
  `landscape_pt/`, local em `data/landscape_pt/`).
- Usa-se na aplicação e em **todos** os testes e validações (PT-FireSprd
  incluído). Decisão de 2026-12-04.
- O `Landscape_PT_2026_v2_cog.tif` e o landscape ICNF das validações
  antigas já não são referência.

## Notas de trabalho

- Ao mexer nos Dockerfiles, não remover o `git` nem o `scikit-learn`.
- Ao criar pools asyncpg, usar sempre `init_pool()`.
- O projeto usa `src/` layout — instalar com `pip install -e .` antes de
  correr testes ou o código não é encontrado.
- Reportar à wildfire_ROS_models (CNRS): bug do `fuelDens_lbft3` mal
  etiquetado, e a dependência hard em TensorFlow no `__init__.py`.
