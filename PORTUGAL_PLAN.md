# Plano — versão "portugal" (branch + environment Railway)

Estado: **plano, nada implementado** (2026-12-04).

Ponto de partida:
- A branch `portugal` existe no GitHub e aponta para o mesmo commit que
  `alto_minho` (de42af4).
- Na `alto_minho` há 46 ficheiros alterados ou novos por commitar: LFMC
  climatologia, copas e projeções, combate/paragem, solar, validações.
- Produção atual = Railway env `alto_minho`.

## 1. O que os testes nos disseram (base das prioridades)

| Validação | Resultado | Consequência |
|---|---|---|
| Triagem vs SGIF 2026 | AUC ~0.6 com a 1.ª coordenada. Com a coordenada final e a regra de maioria a 300 m: AUC 0.81. A re-triagem falha em 33% das correções. | O maior ganho da triagem está na **coordenada**, não na física. |
| Triagem: HPA/FLI vs FRE observado | A FLI acerta o nível, mas não ordena (Spearman 0.15). A ROS ordena (0.61). | O score não deve ser só FLI. |
| PT-FireSprd ROS | Com LFMC borda_chuva, copas e rajadas, 83% dos fogos ficam dentro de ×2. | Física da ROS aceitável. |
| PT-FireSprd perímetros | Melhor variante: rajadas + borda_chuva + alexander_10m. Bate o nulo quando a direção acerta; 23% dos casos vão a mais de 90° da direção certa. Copas no simulador pioram. | Mudar as omissões. Tratar a direção como incerta com vento fraco. |
| Combate/noite (Fase 0+3) | A noite não é o problema. Parar em "Em Resolução" passa a razão de área de ×8 para ×1.5–2.4. O C1 cerca o fogo de vez e esmaga os fogos ≥ 500 ha. | Paragem já. C1 só depois de redesenhado. |
| ICNF vs ANEPC | O landscape ANEPC dá ~2× a área e encaixa pior. ICNF a 50 m ≈ ICNF. | Manter o landscape ICNF. |
| WindNinja | A direção do ERA5 já acerta 15–30° com vento > 4 m/s. | Não é prioridade. |

## 2. Próximos passos recomendados

### Triagem
- **T1 — Coordenada (maior ganho medido)**
  - Marcar a triagem como *provisória* enquanto a fogos.pt não corrigir a
    coordenada (centróide da aldeia → ponto do fogo).
  - Re-triar sempre que a coordenada muda. Hoje a re-triagem falha em 33%
    das correções; investigar no worker o `needs_triage` / triagem
    congelada.
  - Raio da regra de maioria: 50 → 300 m (a variante "majority-all 300 m"
    da validação SGIF).
- **T2 — Score:** combinar ROS (ordena) com a categoria por FLI (nível).
  Mais tarde, exposição: distância a aglomerados (CAOP + OSM).
- **T3 — Banco de avaliação fixo:** script que corre o código atual
  offline sobre os fogos SGIF 2026 (`scripts/validacao_sgif/`) e dá
  AUC/recall. Corre antes de cada deploy da triagem.
- **T4 — Incluir o que já existe e está validado:** LFMC climatologia e
  correção do Simard à noite.
  - **Copas na triagem:** enquanto o copado do COS 2025 não for corrigido
    (`COPADO_PLAN.md`, parado por falta de informação), o fogo de copas
    não substitui a ROS/FLI/chama do cenário. Fica só como aviso
    ("condições para fogo de copas") ou desligado.
  - **Projeções:** ficam como indicador.

### Validação com o landscape de produção (pré-requisito)
- **V0:** refazer com o `Landscape_COS_2025_cog.tif` as Fases 1–3 do
  PT-FireSprd e a calibração do combate. Até agora as validações usaram
  o v2026 ou o ICNF.
  - É só CPU (algumas horas por variante) e corre enquanto se programa
    F1/F2.
  - As omissões de S1 só se confirmam depois da V0.

### Simulador
- **S1 — Novas omissões:**
  - rajadas + LFMC borda_chuva + LB `alexander_10m`;
  - copas desligadas no simulador até rever o teto de CBD (0.45);
  - na triagem, as copas ficam.
- **S2 — Paragem em "Em Resolução"** (feito).
  - Limite de duração subido para 72 h, com 30 m acima de 24 h (FEITO
    2026-12-08; ver CLAUDE.md, "Simulador: omissões").
- **S3 — Direção incerta com vento < 3 m/s:** só aviso no resultado
  (FEITO 2026-12-08; `meta.vento_fraco`). O conjunto de 8 direções foi
  testado e rejeitado (ver VALIDACAO_PTFIRESPRD_PLAN.md, "S3").
- **S4 — Combate C1 v2** (fora da versão `portugal`; decisão 2026-12-05):
  - a linha falha se a chama ao lado passar 3.4 m (ou houver projeções);
  - não se fecha a cabeça enquanto estiver acima do limiar;
  - depois recalibrar.
  - Até lá, "Com combate" fica marcado como experimental.
- **S5 — Depois:** barreiras (`SIMULATION_BARRIERS_PLAN.md`) e humidade do
  10 h com inércia (Nelson).

## 3. Funcionalidades pedidas

### F1 — Métricas por período e capacidade de extinção (grelha à hora de chegada)

**FEITO (2026-12-07)** — `grelha_chegada.py`; ver a secção F1 do
CLAUDE.md. Diferenças em relação ao plano abaixo:
- a ROS por célula é a velocidade **normal** da frente, não a do vértice
  (essa é a da cabeça);
- as isócronas são a camada "Chegada" (cor contínua por t_h), não linhas;
- não há polígonos dissolvidos por classe: as células levam a classe e o
  MapLibre colore-as; mais de 20 000 células → blocos k×k.

Decidido (2026-12-05): grelha à hora de chegada, com as classes de
capacidade de extinção de `LIMIARES_EXTINCAO.md` (esquema de Alexander por
omissão; Andrews & Rothermel como alternativa).

**Cálculo (simulation.py)**
1. **Tempo de chegada.** Em cada passo do `_propagate`, a área nova
   (polígono t − polígono t−dt) é rasterizada na grelha da simulação.
   - Cada célula queimada pela primeira vez guarda `t_chegada` e a ROS e a
     FLI do vértice mais próximo da frente nesse passo.
   - A chama sai de Byram (L = 0.0775·I^0.46).
   - A célula fica assim com o comportamento da parte da frente que lá
     passou. Cabeça, flanco e cauda ficam distintos sem tratamento
     especial, como pede o cuidado 2 dos limiares.
2. **Classes por célula:**
   - classe de Alexander: [500, 2000, 4000, 10000) kW/m → 1..5;
   - classe de Andrews & Rothermel: [346, 1730, 3460) → 1..4.
   - A função `classe_extincao` vai para um módulo novo `extincao.py`, com
     os testes de sanidade do documento.
3. **Aviso de copas:** FLI > I₀ de Van Wagner na célula. É só sinal; não
   muda a classe nem a ROS (decisão 0).
4. **Resumo por período** (os mesmos períodos do seletor de perímetros):
   - área queimada em cada classe;
   - área com aviso de copas;
   - ROS máxima e p90;
   - FLI e chama máximas e p90;
   - frente no fim do período: % do perímetro em cada classe, a classe
     da cabeça e a dos flancos;
   - crescimento do perímetro (m/h) e da área (ha/h), para o cuidado 1
     (velocidade vs capacidade dos meios);
   - texto de capacidade de extinção da classe da cabeça e da classe
     dominante nos flancos, p. ex. "Cabeça: classe 4 — estratégia
     indireta; flancos: classe 2 — água e máquinas".
5. **Substitui a grelha atual da hora 0,** que tem a meteo da hora 0 e
   está recortada ao perímetro final. Calcula-se só onde arde: acaba o
   desperdício de ~98% medido no plano horário.

**Payload**
- Células como GeoJSON com `t_chegada`, `ros`, `fli`, `chama`, `classe`
  e `copas`, só as queimadas.
- Para a camada de classes, polígonos dissolvidos por (período, classe):
  poucas features.
- Isócronas de chegada (linhas de t constante): saem da mesma grelha sem
  custo.

**Interface (SimulacaoView e SimuladorLivreView)**
- **Seletor de hora:** mostra as células que arderam até essa hora, à cor
  da variável escolhida (ROS / FLI / chama / classe de extinção).
- **Legenda das classes** com o texto de capacidade de extinção.
- **Tabela por período:**
  - colunas: área, ha/h, classe da cabeça e dos flancos, % em cada
    classe, aviso de copas;
  - linha expansível com o texto de capacidade de extinção.
- **Opção para mudar de esquema** (Alexander / Andrews & Rothermel).

**Triagem (decidido 2026-12-05):**
- passa também a mostrar a classe de Alexander (1–5) e o texto de
  capacidade de extinção, por cenário (vento geral / rajadas), com o mesmo
  `extincao.py`;
- mantém as categorias de Andrews & Rothermel e a prioridade de Tedim;
- implica um campo novo no resultado da triagem (BD, `schemas.py` da API,
  Lista/Detalhe/mapa no frontend). A BD é nova e vazia, por isso basta
  acrescentá-lo à migração.

### F2 — Simular a partir da ocorrência da triagem, com local editável

Hoje a "Simulação" usa a coordenada fixa da ocorrência. O "Simulador Livre"
tem ignição editável, mas não sabe nada da ocorrência (sem histórico, sem
paragem, sem meios).

Proposta: o ponto de ignição na `SimulacaoView` passa a ser editável.
- **API:** `SimulationRequest` ganha `ignition_lat` e `ignition_lon`
  opcionais.
  - Sem eles: coordenada atual da ocorrência (a última que a fogos.pt deu,
    não a 1.ª).
  - Validação: dentro do landscape; aviso se ficar a mais de 5 km da
    ocorrência.
- **BD:** migração para `simulation_jobs` guardar a coordenada usada (e a
  original). Correr `test_e2e_postgres.py`.
- **Frontend:**
  - marcador arrastável, ou clique no mapa para mover, e botão "repor
    local da ocorrência";
  - mostra a distância ao ponto original e o modelo de combustível sob o
    marcador (já existe o endpoint de tiles);
  - avisa se o ponto cair em não combustível (FM98).
- **Ligação a partir da triagem:** botão "Simular" na Lista e no Detalhe,
  que abre a Simulação dessa ocorrência. Confirmar o que já existe.
- O resto mantém-se ligado à ocorrência:
  - início = alerta, ou a hora escolhida;
  - paragem em "Em Resolução";
  - meios da fogos.pt para o combate.
- Extra possível: ignição em linha ou polígono (já suportada no simulador
  livre, `ignition_polygon`), para fogos já com perímetro conhecido.

## 4. Branch `portugal` e environment Railway

### Código
1. Trabalhar na branch `portugal`, que parte da `alto_minho`. Commits
   temáticos, por esta ordem:
   1. LFMC climatologia;
   2. copas e projeções;
   3. solar e Simard;
   4. paragem em "Em Resolução" (o combate C1 NÃO entra: fica fora da
      branch ou desligado, sem opção na interface);
   5. scripts de validação (só os scripts e os `.md` de resultados).
2. Fora do git: dados grandes e saídas (`AA2026/`, `fuel_models_ANEPC/`,
   `data/*.xlsx`, `validacao_out/`, ficheiros `.txt` soltos). Rever o
   `.gitignore`.
3. Corrigir os testes que apontam para `/home/claude/...`
   (`test_api_integration.py`, `test_pipeline.py`) para os testes ficarem
   verdes antes do deploy.
4. Depois: S1, F2, F1 (nível 1 e 2), T1. Cada um em commit próprio.
5. A `alto_minho` fica parada como está (produção atual) até a `portugal`
   estar validada.

### Railway — novo environment `portugal`
1. Duplicar o env `alto_minho` (serviços API, worker, Frontend, Postgres,
   redis) e ligar os serviços à branch `portugal`.
2. **Postgres novo:** migrações de raiz.
   - Copiar ou não o histórico da `alto_minho` é uma decisão em aberto
     (ver secção 5).
   - O histórico de estados e meios (`occurrence_history`) só começa a
     contar a partir do arranque.
3. **Landscape:** o mesmo da `alto_minho`, `Landscape_COS_2025_cog.tif`
   (R2 `landscape_pt/`, volume `/data/landscape`). Decidido a 2026-12-04.
4. **Variáveis:**
   - chave da fogos.pt (X-API-Key);
   - `DEV_MODE=false`;
   - URL da API no Frontend;
   - domínios novos.
5. **Riscos:**
   - Open-Meteo a dar 429 por IP partilhado (resolve-se com redeploy).
     Considerar retry com backoff na API.
   - Dois workers (alto_minho e portugal) a fazer polling à fogos.pt com a
     mesma chave: confirmar o limite. Em alternativa, desligar o worker
     da `alto_minho` quando a `portugal` entrar.
6. **Verificação:**
   - smoke test dos 9 endpoints;
   - uma triagem real;
   - uma simulação real com local editado e com paragem;
   - logs do worker durante um dia.
   - Só depois apontar os utilizadores para o novo domínio.

## 4b. Landscape (decidido 2026-12-04)

Landscape único: o de produção, `Landscape_COS_2025_cog.tif`. Vale para a
versão `portugal` e para todos os testes PT-FireSprd.

Consequências:
- Refazer as validações que usaram o v2026 ou o ICNF:
  - PT-FireSprd, fases 1–3 (ROS, perímetros, variante "melhor");
  - calibração do combate.
- Antes disso, corrigir o copado deste landscape:
  - o CBD é constante por modelo;
  - há atributos de copa em píxeis com TCD=0;
  - o CBH é muito baixo.

  Ver a análise de 2026-12-04 (resumo em baixo).

Píxeis com SH/CBH/CBD mas TreeCoverDensity = 0: 12.7% do território
combustível amostrado, só em povoamentos (211–227).

| Modelo | % com TCD = 0 | SH > 0 nesses | CBD > 0 nesses | SH mediana (TCD=0 / TCD>0) |
|---|---|---|---|---|
| 227 Pinheiro-bravo c/ sub-coberto | 44% | 93% | 100% | 1.1 / 5.6 m |
| 222 Esclerófilas c/ sub-coberto | 37% | 91% | 100% | 0.7 / 2.3 m |
| 223 Eucalipto c/ sub-coberto | 23% | 95% | 100% | 2.1 / 5.4 m |
| 226 Povoamentos c/ herbáceas | 26% | 73% | 100% | 0.7 / 2.2 m |
| 221 Caducifólias c/ sub-coberto | 32% | 96% | 100% | 1.9 / 6.3 m |
| 213 Pinheiro-bravo s/ sub-coberto | 34% | 92% | 100% | 0.7 / 2.3 m |

## 5. Decisões (respostas de 2026-12-05)

0. Copas na triagem: **só aviso**.
1. Entra o que está por commitar, **exceto o combate**.
2. BD do env `portugal`: **vazia**.
3. F1: **grelha à hora de chegada** + capacidade de extinção por período
   (ver F1).
4. Coordenada (T1): **entra já** na 1.ª versão da `portugal`.
5. `alto_minho`: **fica em paralelo** por agora.

### Texto original das decisões
0. Copas na triagem: só aviso (recomendado) ou desligadas, até o copado
   ser corrigido?
1. Entra tudo o que está por commitar, ou só o validado? Proposta: entra
   tudo, com o combate marcado como experimental e as copas como em 0.
2. BD do env `portugal`: vazia, ou cópia da `alto_minho`?
3. F1: níveis 1 + 2 (recomendado), ou também a grelha à hora de chegada?
4. Ordem: funcionalidades F1/F2 primeiro e deploy logo, ou também a T1
   (coordenada) antes do 1.º deploy?
5. O env `alto_minho` fica a correr em paralelo, ou é desligado depois da
   migração?
