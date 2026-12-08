# Validação contra o PT-FireSprd — plano

*Escrito a 2026-11-20. Não implementado.*

Fonte: Benali et al. (2023), *The Portuguese Large Wildfire Spread database
(PT-FireSprd)*, ESSD 15, 3791–3818, doi:10.5194/essd-15-3791-2023. Dados v0.08
em `PT-FireSprd_v0.08/` (paper em `content (12).pdf`).

## O que o dataset tem (verificado nos ficheiros)

| Nível | Ficheiro | Conteúdo | Uso na validação |
| --- | --- | --- | --- |
| L1 | `L1_FireProgressions/<ano>/<fogo>/*.shp` (80 fogos) | Polígonos de progressão com hora: `type` z (ignição / zona ativa), p (progressão), a (área ardida antes); `zp_link`, `burn_period`, `date_hour` (ou `uncertain`) | Perímetros observados → validar a **simulação** |
| L2 | `L2_FireBehavior/PT-FireSprd_L2_FireBehavior.shp` (2321 polígonos) | Por polígono: `ros_p` (ROS parcial, m/h), `ros_i` (ROS médio desde a ignição), `spdir_p/i` (direção, ° de N), `sdate/edate`, `duration_p`, FGR, FRE, `qc` 1–5 | ROS observado → validar o **motor** (Rothermel) |
| L3 | `L3_Simplied_FireBehavior/...shp` (270 polígonos) | Médias por período de queima | Comparação grosseira por corrida |
| — | 11 NetCDF ECMWF / IPMA em 5 fogos (Monchique 2018 e 2021, Aljezur 2020, Silves 2020, Castro Marim 2021) | Previsão operacional de vento | Teste de sensibilidade à fonte meteo |

- **1197 polígonos `p` com `ros_p > 0`, em 80 fogos.** Por qualidade: qc1 32, qc2 106, qc3 614, qc4 349, qc5 96. Por ano: 2017 tem 27 fogos.
- Duração mediana de cada progressão: 1 h (máximo 15.5 h).
- O ROS observado é o **ROS da cabeça**: a maior das distâncias mínimas entre vértices de dois polígonos consecutivos, medida sobre DEM a 50 m, a dividir pelo tempo. É comparável ao ROS máximo do Rothermel na direção de máxima propagação.
- CRS: EPSG:32629 (UTM 29N). O landscape está em EPSG:3763 → reprojetar.
- Há geometrias inválidas no L2 (anéis com 2 pontos, fids 665, 688, …): o geopandas rebenta ao ler. Ler com `on_invalid="ignore"`/`fix` + `make_valid`.

## Objetivo

Medir o erro do sistema com números, e saber **qual das suas peças** pesa mais
no erro, para ordenar a lista de melhorias.

## Fase 0 — Preparação (sem tocar no motor)

1. Carregar L1/L2, limpar geometrias, reprojetar, construir uma tabela de casos.
2. Filtros (decidido): `qc >= 3`, `type == 'p'`, `ros_p > 0`, `sdate`/`edate` conhecidos, `zp_link > 0`. Dá **1059 polígonos, 53 fogos, 164 períodos de queima** (17 fogos de 2017, 15 de 2020, 11 de 2019). ROS observado: mediana 6 m/min, P90 32 m/min, P99 97 m/min. Há 191 zonas `z` com hora para iniciar simulações.
3. Construir o combustível pré-fogo (secção da cartografia, abaixo).
4. **Cache em disco da meteorologia ERA5** por (fogo, dia). O arquivo Open-Meteo devolve 429 depois de poucos pedidos; 53 fogos × vários dias têm de ser pedidos uma vez só.
5. Gravar P180 (chuva a 180 dias) por fogo, para a humidade viva.

## Fase 1 — ROS ponto a ponto (motor de superfície)

Barata, sem simulação, e a de maior valor.

Para cada polígono L2:
- Ponto de origem = vértice de partida do eixo de propagação (o polígono predecessor); amostrar o terreno **ao longo do eixo** na direção `spdir_p`, não só num ponto (o fogo atravessa vários combustíveis).
- Meteorologia ERA5 média entre `sdate` e `edate` (ou hora a hora, ponderado).
- Correr `predict_surface_fire` com o mesmo `derive_fire_weather` (WAF, Simard, LFMC climatologia) que a triagem usa. Dois cenários: vento sustentado e rajadas.
- Comparar o ROS previsto (m/min) com `ros_p / 60`.

Métricas:
- Viés e erro em escala log (`ln(prev/obs)`), porque o ROS varia em 3 ordens de grandeza;
- MAE, MAPE, % dentro de ±35% e dentro de um fator 2;
- Erro de direção: diferença angular entre `direction_max_spread_deg` e `spdir_p`.

Estratificar por: qc, ano (2017 à parte), dia/noite, modelo de combustível dominante, velocidade do vento, declive, `fire_type` previsto (surface vs torching).

Referência na literatura: Cruz & Alexander (2013) reveem erros de modelos de ROS e usam ±35% como banda de bom ajuste (confirmar os valores exatos no artigo antes de os citar).

**Resultado esperado e útil por si só:** o motor de superfície deve subestimar nas corridas extremas, porque o ROS observado inclui fogo de copas e projeções, que o motor não modela. O tamanho desse viés, separado por `fire_type`, mede quanto custa não ter fogo de copas ativo nem spotting.

## Fase 2 — Perímetros (simulador)

Por período de queima (`burn_period`), com o mesmo filtro `qc >= 3` (164 períodos). **Primeira versão sem máscara de áreas já ardidas** (decidido 2026-11-20):
- **Ignição** = polígono `z` do período (ou o perímetro acumulado no início do período). O simulador aceita pontos ou linha (até 50 pontos), não polígonos: usar a fronteira do polígono amostrada em ≤ 50 pontos, ou acrescentar ignição por polígono à biblioteca.
- **Hora de início** = `date_hour` do `z`; meteorologia ERA5 em cache.
- **Áreas `a` e áreas já ardidas: ignoradas nesta versão.** O fogo simulado pode entrar nelas. Para não penalizar o simulador por isso, a comparação exclui de *ambos* os lados (simulado e observado) a área dos polígonos `a` e dos períodos anteriores do mesmo fogo. A máscara a sério (plano de barreiras, `SIMULATION_BARRIERS_PLAN.md`) fica para uma segunda versão, e a diferença entre as duas mede o seu efeito.
- Assinalar os períodos em que a área ardida antes é contígua à frente (onde a falta da máscara mais pesa), para os poder ler à parte.
- Correr a **biblioteca** (`run_simulation_sync`) diretamente, não a API, para não depender da rede nem do limite de pedidos.
- Para cada polígono `p` com hora de fim *t*: comparar a área simulada até *t* com a união dos polígonos observados até *t* (no mesmo período).

Métricas:
- Coeficiente de Sørensen `2|A∩B| / (|A|+|B|)` e Jaccard;
- razão de áreas simulada/observada;
- distância de avanço da cabeça e erro de direção.

Para dar escala aos números, comparar com dois modelos de referência:
- **nulo**: círculo com a área observada, centrado na ignição;
- **oráculo de ROS**: elipse orientada por `spdir_p`, com o ROS observado.

Assim um Sørensen de 0.5 lê-se como "melhor/pior do que saber só a área", e
separa erro de ROS de erro de forma/direção.

**Limite a declarar:** os perímetros observados incluem o efeito do combate (flancos contidos). Esperar sobrestimação nos flancos; a cabeça é a métrica mais limpa.

## Fase 3 — Sensibilidade (o que reduz mais o erro)

Correr as Fases 1–2 variando uma peça de cada vez:

| Peça | Variantes |
| --- | --- |
| Fonte meteo | ERA5 vs ECMWF/IPMA (5 fogos com NetCDF) |
| Vento | sustentado vs rajada; uniforme vs WindNinja |
| Humidade viva | climatologia vs valores fixos (60/80) |
| Humidade morta | Simard vs cenários BehavePlus |
| WAF | razão de copa 0.3 / 0.5 / 0.7 |

O resultado reordena a tabela de melhorias do resumo técnico com dados.

## Problema principal a resolver antes: a cartografia de combustível

Os landscapes disponíveis (`data/landscape_pt/Landscape_COS_2025*.tif`, `Landscape_PT_2026*_cog.tif`) são posteriores aos fogos de 2015–2021. As áreas ardidas nesses anos aparecem hoje com o combustível regenerado (mato, por exemplo, onde antes havia pinhal adulto). Validar com estes mapas mistura erro do modelo com erro de combustível, sobretudo em 2017. **Referência (decidido): `data/landscape_pt/Landscape_PT_2026_v2_cog.tif`** — bandas `*_10x10_2026`, `FuelModel_10x10_2026_v2`, 10 m, EPSG:3763.

**Decisão (2026-11-20): reconstruir o combustível pré-fogo a partir da COS 2015** (`data/COS2015v2-S1.gpkg`).

O que a COS 2015 é, verificado:
- Vetor, EPSG:3763 (o mesmo CRS do landscape), 648 006 polígonos, 1.4 GB.
- Ocupação do solo em 4 níveis; o nível 4 tem **83 classes** (ex.: 5.1.2.1 Florestas de pinheiro bravo, 5.1.1.5 Florestas de eucalipto, 6.1.1.1 Matos).
- **Não é um mapa de combustível**: não traz modelo de combustível nem copado (altura, cobertura, CBH, CBD).
### Tabela de equivalências `data/Equivalencia_COS2018_ModelosCombustivel.xlsx` (verificada 2026-11-20)

Duas folhas:
- `cos2018_legenda`: 82 classes de nível 4 da COS 2018 → um modelo de combustível.
- `cos2022`: 15 classes simplificadas (100, 211, …, 620) → modelo.

**Serve para a COS 2015 sem adaptação.** Os 82 códigos de nível 4 da COS 2018 coincidem um a um com os da COS 2015, e os rótulos também. Falta só 9.3.4.1 Oceano, que fica trivialmente não combustível.

Problemas encontrados:

| # | Problema | Efeito | Proposta |
| --- | --- | --- | --- |
| 1 | **A tabela usa só 10 modelos combustíveis; o landscape usa 17.** Ficam de fora 211, 213, 214 (sem sub-coberto), 224, 225, 226, 234, 236. | Combustível reconstruído mais grosseiro do que o atual: diferenças de **método**, não de ano, entram na comparação. | Refinar as classes que o landscape desdobra (abaixo). |
| 2 | **Matos → sempre 233 (atlântico alto).** No landscape aparecem 232, 233, 234, 236, 237. | Matos mediterrânicos do Sul (Monchique, Odemira, Castro Marim, Silves, Aljezur) tratados como atlânticos altos → ROS provavelmente sobrestimado. | Escolher o modelo de mato pela distribuição regional do landscape. |
| 3 | **A agricultura diverge entre as folhas.** Em `cos2018_legenda`, culturas temporárias → 231 (herbáceas altas, arde). Em `cos2022`, culturas anuais → 93 (regadio, não arde). No landscape 2026 v2, o 93 ocupa 20% do território. | Mosaicos agrícolas ardem num mapa e não no outro. Pesa na regra de maioria da triagem e na propagação. | Decisão do utilizador. |
| 4 | `cos2022`: **"Superfícies sem vegetação" → 231** (herbáceas altas). | Quase de certeza um erro (devia ser 98/99). Não afeta a COS 2015, mas convém corrigir na tabela. | Assinalar. |
| 5 | Arrozais → **95**, que não existe no catálogo. | Nenhum: `normalize_fuel_model_num` colapsa 91–99 em não combustível. | Nada. |
| 6 | Vinhas, pomares, olivais e vegetação esparsa → 235 (matos jovens). | Discutível mas coerente com o landscape (235 está lá). | Manter. |
| 7 | **A tabela não dá o copado** (altura, cobertura, CBH, CBD). | O pinhal de 2015 precisa de copado para o WAF e para a transição para copas. | Mediana regional por classe COS em povoamentos não ardidos (abaixo). |

Distribuição de área na COS 2015 com a tabela: 231 19%, 227 14%, 233 13%, 235 10%, 223 10%, 232 9%, 222 9%, não combustível 8%, 221 5%, 237 2%.

### Como construir o combustível pré-fogo — tabela + refinamento empírico

1. **Base:** a tabela `cos2018_legenda` aplicada à COS 2015 rasterizada para a grelha de 10 m.
2. **Refinamento** só nas classes que o landscape desdobra e que pesam nos fogos: Matos (6.1.1.1), Pinheiro-bravo (5.1.2.1), Eucalipto (5.1.1.5), e a agricultura conforme a decisão do ponto 3. Para cada uma, usar a distribuição regional do `FuelModel` do landscape fora das áreas ardidas, como se descreve a seguir.
3. **Diagnóstico de concordância antes de usar**: aplicar a tabela à COS 2015 nas áreas que **não** arderam e comparar com o landscape píxel a píxel, por classe. A concordância por classe diz onde a tabela e o landscape são o mesmo método e onde não são. É o número que decide se a comparação entre combustível reconstruído e atual é justa.

Refinamento empírico a partir dos dois mapas:
1. Rasterizar a COS 2015 (nível 4) para a grelha de 10 m do landscape.
2. Fora das áreas ardidas entre 2015 e a data do landscape, cruzar classe COS 2015 × `FuelModel` do landscape. Onde não ardeu, a ocupação mudou pouco e o modelo atual é uma boa estimativa do de 2015.
3. Para cada classe COS, guardar a **distribuição** de modelos de combustível, por região (ex.: NUTS III ou um buffer de 20 km à volta de cada fogo), não um único valor: o mesmo "Matos" é mato alto no Minho e baixo no Alentejo.
4. Dentro dos perímetros PT-FireSprd, substituir o `FuelModel` pelo modelo mais frequente da sua classe COS 2015 nessa região. O mesmo para o copado: mediana regional de `TreeCoverDensity`, `StandHeigth`, `CanopyBaseHeigth`, `CanopyBulkDensity` por classe COS em povoamentos não ardidos.

Áreas ardidas para o passo 2: **`data/AA_2015_2024/`** (verificado 2026-11-20).
- Um shapefile por ano: `AA_2015`…`AA_2022` (campos `Ano`, `area_ha`) e `ardida_2023`, `ardida_2024` (com data/hora, códigos SGIF/ANEPC, concelho).
- Todos em EPSG:3763, o mesmo CRS do landscape e da COS: sem reprojeção.
- Totais coerentes (ha): 2015 59k, 2016 158k, 2017 561k, 2018 40k, 2019 40k, 2020 66k, 2021 27k, 2022 115k, 2023 34k, 2024 139k.
- Geometrias inválidas em quase todos os anos (85 em 2015, 111 em 2016, …): aplicar `make_valid` antes da união.
- **Falta 2025.** Se o landscape 2026 v2 já reflete os fogos de 2025, as áreas ardidas nesse ano entram como "não ardidas" no refinamento. Mitigação: usar a moda por classe (resistente a uma fração pequena) e, se aparecer o shapefile de 2025, acrescentá-lo.

Máscara "não ardido" = landscape menos a união de 2015–2024.

Diagnóstico a fazer primeiro (dá o tamanho do problema antes de investir): dentro dos perímetros PT-FireSprd, que fração dos píxeis que eram floresta na COS 2015 está hoje num modelo de mato ou herbáceo? Se for pequena, o landscape atual chega para a Fase 1.

Correr a Fase 1 com os dois combustíveis (landscape atual e reconstruído) mede diretamente o efeito do mapa.

## Onde fica

- `scripts/validacao_ptfiresprd/` — preparação, ROS, perímetros, relatório. Só usa `src/fogos_triage/` (regra de dependências do projeto mantida).
- Saídas em CSV + GeoPackage com os perímetros simulados e observados, para abrir no QGIS (já há um `analise_progressoes_IR.qgz` na pasta do dataset).
- Fora do repo: os 279 MB do dataset (manter fora do git; acrescentar ao `.gitignore`).

## Dependências de funcionalidades por fazer

| Necessário para | Funcionalidade | Estado |
| --- | --- | --- |
| Fase 2 | Ignição por polígono | Não existe (só pontos/linha) |
| Fase 2 v2 | Máscara de não combustível (áreas `a`) | Plano de barreiras, não implementado (v1 corre sem ela) |
| Fase 2 (opcional) | Tempos de chegada por célula | Plano da grelha horária, não implementado |
| Fase 1–2 | Landscape pré-fogo | Reconstrução a partir da COS 2015 (secção acima) |
| Reconstrução | Áreas ardidas 2015–2024 | `data/AA_2015_2024/` (falta 2025) |

## Decisões tomadas (2026-11-20)

1. Combustível pré-fogo a partir da COS 2015 (`data/COS2015v2-S1.gpkg`), com correspondência deduzida empiricamente.
2. Filtro `qc >= 3`.
3. Fase 2 v1 sem máscara de áreas já ardidas.
4. Tabela `data/Equivalencia_COS2018_ModelosCombustivel.xlsx` (folha `cos2018_legenda`) como base para a COS 2015 (códigos idênticos). Origem desconhecida — citar como "tabela de equivalências interna", sem fonte.
5. Landscape de referência: `Landscape_PT_2026_v2`.
6. Áreas ardidas: `data/AA_2015_2024/`.
7. **Agricultura: 231, exceto regadio.**

### Como aplicar a regra da agricultura

A COS 2015 **não separa sequeiro de regadio**: a classe 2.1.1.1 chama-se "Culturas temporárias de sequeiro *e* regadio". O regadio tem de vir de outra fonte:
- Arrozais (2.1.1.2) → regadio → não combustível (já é 95 → 98 na tabela).
- Píxeis agrícolas na COS 2015 que o landscape 2026 v2 marca como **93** (Agricultura de regadios) → regadio → 93. O regadio muda pouco em 10 anos (depende de infraestrutura), por isso o mapa de 2026 é uma boa aproximação para 2015.
- Restantes píxeis agrícolas → 231.

Isto contraria o landscape atual, que tem 20% do território em 93. Esperar que o combustível reconstruído arda mais em mosaicos agrícolas do que o atual: o diagnóstico de concordância vai mostrá-lo, e a diferença deve ser lida como decisão de mapeamento, não como mudança 2015 → 2026.

## Ainda em aberto

1. Quais classes contam como "agricultura" para a regra? Leitura proposta: as que a tabela já mapeia para 231 (2.1.1.1 culturas temporárias, 2.3.1.x culturas associadas, 3.1.1.1 pastagens melhoradas) passam a 231 salvo regadio. Vinhas, pomares e olivais (→ 235) e mosaicos (→ 237) mantêm o valor da tabela.

---

## Resultados — Fases 0 e 1 (2026-11-21)

Scripts em `scripts/validacao_ptfiresprd/` (ordem: `prepara_casos.py`, `descarrega_meteo.py`, `combustivel_2015.py`, `ros_ponto.py [--combustivel landscape|cos2015]`, `relatorio_ros.py`). Saídas em `validacao_out/` (fora do git); relatório completo em `validacao_out/relatorio_ros.txt`.

### Fase 0

- **Eixos reconstruídos: 1036 de 1059** (falham 10 geometrias vazias, 6 sem polígono anterior, 7 eixos nulos). Contra o publicado: direção com erro mediano 0.7°, distância 5% abaixo (plano vs DEM do paper) → reconstrução fiel.
- **ERA5 em cache** para os 53 fogos (656 KB).
- **Combustível 2015** para os 53 fogos. Nos píxeis reconstruídos (ardidos entre o ano do fogo e 2024): 73% eram floresta em 2015 e, dessa, **55% está hoje em mato/herbáceo** no landscape 2026. O modelo mudou em 70% desses píxeis.
- **Concordância tabela × landscape** em píxeis não ardidos: 29% no modelo exato, 58% na família. Eucalipto 74%, sobreiro 66%, pinheiro-bravo 48%, matos 81% (família) mas 23% (exato), culturas temporárias 32%. → O landscape 2026 **não** foi feito só com esta tabela.

### Fase 1 — ROS previsto / observado

| | Sustentado | Rajadas |
| --- | --- | --- |
| Razão mediana (por caso), landscape | 0.39 | 0.54 |
| Razão mediana (por fogo), landscape | 0.43 | 0.77 |
| Fogos dentro de ×2, landscape | 42% | 72% |
| Razão mediana (por caso), cos2015 | 0.34 | 0.51 |
| Fora de 2017, landscape (razão / Spearman) | 0.52 / 0.60 | 0.85 / 0.56 |
| qc 5, landscape (razão / Spearman) | 0.63 / 0.63 | 0.98 / 0.65 |

Achados:

1. **Subestimação sistemática que cresce com o ROS observado.** Até 2 m/min a razão é 1.1; 20–50 m/min, 0.14; > 50 m/min, 0.02. O motor de superfície não chega às corridas rápidas.
2. **A humidade viva fora da janela de validade é o erro individual maior.** Os 330 casos de 15/10/2017 (Lousã, Arganil, Sertã, Alcobaça, Figueira da Foz, Oliveira de Frades, Águeda) têm o herbáceo no valor verde fixo de 128.9% e razão 0.14, contra 0.51 nos restantes. Num outubro de seca extrema, o herbáceo estava curado.
3. **O vento ERA5 é baixo** (mediana 2.8 m/s a 10 m). O cenário de rajadas aproxima muito melhor o observado (razão por fogo 0.77).
4. **Corrigir o combustível não melhora — piora ligeiramente.** 621 casos mudam de modelo dominante, sobretudo mato/eucalipto → 227 (pinheiro-bravo com sub-coberto). Nos 382 que passam a 227: 83% dos píxeis cumprem a transição para copas, o vento à chama cai de 0.94 para 0.57 m/s (abrigo do copado) e a razão desce de 0.33 para 0.25. **Sem fogo de copas ativo, mais pinhal = menos ROS**, o oposto do real. O limite é a física, não o mapa.
5. **Direção:** erro mediano 20° nos fogos > 20 m/min; acima de 90° nos lentos (< 5 m/min), que são sobretudo flancos e retaguardas.

### Prioridades que saem daqui

1. Fogo de copas ativo (crown ROS, ex.: Cruz et al. 2005) — achado 4.
2. Humidade viva fora da janela: em vez do verde fixo, usar a curva com P180 ou um teto de cura em anos secos — achado 2 (correção barata).
3. Vento: rajadas ou um fator sobre o ERA5 / previsão operacional — achado 3.

### Próximo

- Fase 3 parcial imediata (barata, reutiliza `ros_ponto.py`): humidade viva sem o valor verde fixo, e crown ROS como teste.
- Fase 2 (perímetros) precisa ainda de ignição por polígono.

## Resultados — Fase 3 parcial (2026-11-21)

Variantes em `ros_ponto.py`:
- `--lfmc borda_chuva`: depois de 29/9 (DJ 272), o herbáceo fica no valor da curva em DJ 272 até acumular 50 mm de chuva desde essa data; só então passa ao verde fixo (128.9%).
- `--copas`: ROS de copas de Cruz, Alexander & Wakimoto (2005), `CROS_A = 11.02·U10^0.90·CBD^0.19·e^(−0.17·EFFM)`, ativo/passivo pelo critério `CAC = CROS_A/(3/CBD)`, nos píxeis que cumprem Van Wagner; ROS do píxel = máx(superfície, copas).

Razão mediana previsto/observado (por caso | por fogo | fogos dentro de ×2 | Spearman):

| Variante | Sustentado | Rajadas |
| --- | --- | --- |
| landscape (base) | 0.39 \| 0.43 \| 42% \| 0.30 | 0.54 \| 0.77 \| 72% \| 0.40 |
| + LFMC borda_chuva | 0.43 \| 0.43 \| 42% \| **0.52** | 0.60 \| 0.77 \| 74% \| 0.53 |
| + copas | 0.46 \| 0.51 \| 51% \| 0.28 | 0.69 \| 0.89 \| 74% \| 0.35 |
| + ambas | 0.51 \| 0.53 \| 53% \| 0.51 | **0.77 \| 0.89 \| 83% \| 0.51** |
| cos2015 + ambas | 0.56 \| 0.52 \| 47% \| 0.39 | 0.92 \| 0.95 \| 77% \| 0.41 |

Achados:

1. **LFMC fora da janela**: nos 331 casos depois de 29/9 (todos de 15/10/2017), o herbáceo passa de 128.9% para 22.6% e a razão sobe de 0.14 para 0.27 (sustentado) e de 0.21 para 0.41 (rajadas). O ganho global está sobretudo na **ordenação** (Spearman 0.30 → 0.52). O limiar de 50 mm **não foi testado**: nos 8 fogos afetados não choveu nada entre 29/9 e 15/10.
2. **Fogo de copas**: aplica-se em 65% dos casos; sobe a razão por fogo de 0.43 para 0.51 e os fogos dentro de ×2 de 42% para 51%.
3. **Com fogo de copas, o combustível de 2015 passa a ajudar** no viés (rajadas: 0.77 → 0.92 por caso), como previsto no achado 4 da Fase 1 — mas piora a ordenação (Spearman 0.51 → 0.41) e sobrestima os fogos lentos (×3 abaixo de 2 m/min).
4. **Continua por explicar** a classe > 50 m/min (razão 0.26 na melhor variante): projeções e fogo extremo.
5. A melhor combinação para produção, só com dados que existem em tempo real: **landscape + LFMC borda_chuva + copas + rajadas** — 83% dos fogos dentro de ×2, razão por fogo 0.89.

## Resultados — Fase 2 v1 (2026-11-22)

164 períodos de queima de 53 fogos (qc ≥ 3), 526 instantâneos. Landscape 2026 v2, LFMC climatologia, sem fogo de copas (o simulador não o tem), ignição = polígono anterior como frente estabelecida, métricas só na área nova, sem máscara de ardidos. Script `scripts/validacao_ptfiresprd/perimetros.py`; saídas `validacao_out/perimetros_{sust,rajadas}.{csv,gpkg}`. Geometrias degeneradas do L2: a subtração repete com precisão de 1 cm (nenhum período perdido).

Fim de cada período:

| | Sustentado | Rajadas |
|---|---|---|
| Sørensen mediano (nulo) | 0.29 (0.30) | 0.30 (0.30) |
| Simulador > anel nulo | 49% | 43% |
| Razão de áreas mediana | 0.86 | 1.85 |
| Razão dentro de ×2 | 39% | 34% |
| Por incêndio: S (nulo), razão | 0.30 (0.29), 1.01 | 0.31 (0.29), 2.29 |
| Recall / precisão medianos | 0.34 / 0.40 | 0.60 / 0.29 |

### Achados

1. **No agregado, o simulador não bate o anel nulo** (alargamento uniforme da ignição com a área observada certa). Mas isto mistura dois grupos muito diferentes:
2. **A direção decide tudo.** Erro angular entre os vetores ignição→centróide da área nova (sim vs obs): mediana 33° (sust) / 30° (rajadas); 60–64% abaixo de 45°, **23% acima de 90°** (o fogo simulado vai para o lado errado).
   - erro < 45° (n≈100): S 0.38 vs nulo 0.29, simulador melhor em 71% (sust) / 59% (rajadas);
   - erro 45–90°: S 0.24–0.26 vs 0.33–0.39, melhor em 14–19%;
   - erro > 90°: S 0.12–0.14 vs 0.37, melhor em 13–19%.
3. **O simulado é pouco alongado.** Desvio do centróide da área nova / raio equivalente: observado 1.41, simulado 0.78 (sust) / 1.14 (rajadas). Coerente com o vento ERA5 fraco (mediana 2.8 m/s → LB baixo) e com a subestimação de ROS da cabeça na Fase 1.
4. **Falta de amplitude dinâmica na área** (o mesmo padrão da Fase 1): períodos < 50 ha sobrestimados ×6 (sust) / ×12 (rajadas); 50–300 ha ×1.9 / ×4.3; > 1500 ha ×0.39 / ×0.68. A mediana global perto de 1 (sustentado) é um acerto por compensação.
5. **Evolução no tempo**: a razão sobe com as horas decorridas (sust: 0.44 até 2 h → 1.25 acima de 8 h). O simulador arranca devagar e depois não abranda, porque não tem combate nem paragem noturna eficaz. Períodos que começam de noite: razão 0.72 e pior Sørensen.
6. **2017** (67 períodos, a maioria de 15/10): sustentado 0.54, Sørensen abaixo do nulo — o mesmo efeito do LFMC verde fixo e da falta de copas visto na Fase 1. Rajadas compensam no total (1.05), mas não na forma.

### Prioridades que saem daqui

- **Direção do vento** (23% dos períodos > 90° fora): comparar a direção ERA5 com `spdir_p` do L2 para separar erro do vento de efeito do relevo; é o argumento mais forte para o WindNinja ([WINDNINJA_PLAN.md](WINDNINJA_PLAN.md)).
- **Velocidade do vento / LB**: o alongamento observado é quase o dobro do simulado.
- **Fogo de copas no simulador + LFMC borda_chuva**: os ganhos da Fase 3 ainda não estão no simulador de perímetros.
- **Paragem/abrandamento**: a sobrestimação dos períodos pequenos e longos aponta para combate e barreiras ([SIMULATION_BARRIERS_PLAN.md](SIMULATION_BARRIERS_PLAN.md)) e para a máscara v2.

## Resultados — direção do vento ERA5 vs spdir_p (2026-11-22)

Script `scripts/validacao_ptfiresprd/direcao_vento.py` → `validacao_out/direcao_vento.csv`, `relatorio_direcao.txt`. 1036 casos de cabeça. Vento = média vetorial (pesada pela velocidade) das horas ERA5 do intervalo, como direção para onde sopra. Encosta = subida média ao longo do eixo (aspeto + 180, pesado pela tangente do declive). Referência do acaso: mediana 90°, 25% abaixo de 45°.

| Direção | Erro mediano | < 45° | > 90° | Mediana por fogo |
|---|---|---|---|---|
| Vento ERA5 | 57° | 43% | 33% | 33° |
| Subida da encosta | 95° | 16% | 55% | 99° |
| Motor (vento + declive, Fase 1) | 59° | 42% | 35% | 36° |

### Achados

1. **A direção do vento ERA5 está boa onde o vento manda.** Por ROS observado: < 5 m/min 92° (acaso), 5–20 m/min 46°, 20–50 m/min 19°, > 50 m/min 20°. Por velocidade do vento: < 2 m/s 77°, 2–4 m/s 63°, 4–6 m/s 30°, > 6 m/s 28°.
2. **As cabeças lentas (< 5 m/min, 44% dos casos) não seguem nem o vento nem a encosta** (94° e 96°). São provavelmente frentes limitadas por combate, noite, flancos, ou ventos locais (brisas de vale e encosta) que o ERA5 a 0.25° não representa. O erro mediano global de 57° é dominado por elas.
3. **2017 não é diferente dentro de cada classe de ROS** (15/10/2017: 88° / 51° / 23°; resto: 94° / 42° / 15°). O erro mediano de 2017 (67°) vem de ter mais cabeças lentas.
4. **Não há erro de fase.** Erro mediano por desfasamento de −3 a +3 h: 63, 58, 57, 57, 56, 56, 60°. O "melhor lag por caso" (mediana 26°) é só o efeito de escolher o mínimo de 7.
5. **A subida da encosta média ao longo do eixo não prevê a direção** (equivalente ao acaso, também com declive > 20°). Limite do método: a média ao longo de um eixo de quilómetros apaga o relevo local.
6. **O relevo à volta (desvio-padrão da elevação em 5 km) não piora o erro de forma monotónica** (48° / 65° / 56°): não há sinal claro de que o ERA5 falhe mais em relevo complexo.
7. **Ligação à Fase 2 (perímetros, sustentado)**: ao nível do período, o vento ERA5 aponta a 25° (mediana) da direção de crescimento observada, e o simulado a 33°. Por vento: < 3 m/s → simulado a 84° do observado, simulador bate o nulo em 25%; 3–5 m/s → 27°, 62%; > 5 m/s → 15°, 61%. Dos 37 períodos simulados > 90° fora, 59% tinham também o vento ERA5 > 90° fora; nos outros 41% o vento estava certo e foi o motor (declive/combustível com vento fraco) que desviou.

### Implicações

- **O WindNinja não é a prioridade para a direção em vento moderado/forte**: aí o ERA5 já acerta a 15–30°. Onde falha (< 3 m/s) o que manda são ventos térmicos locais; o WindNinja só ajuda se for usado com o modo diurno (fluxos de encosta), e mesmo assim a validação mostra que a encosta sozinha não explica as cabeças lentas.
- **Em vento fraco, o simulador deve tratar a direção como incerta**: p.ex. perímetro mais próximo de um crescimento uniforme, ou um conjunto de direções. Hoje desenha uma cabeça para um lado que falha em mais de metade dos casos.
- **Mais rendimento a curto prazo**: velocidade do vento / alongamento (Fase 2 achado 3) e fogo de copas + LFMC borda_chuva no simulador.

## Resultados — S3: conjunto de direções com vento fraco (2026-12-08)

`direcoes_incertas.py`, COS 2025, com rajadas, borda_chuva e LB alexander_10m. Testado em 51 períodos com vento sustentado médio < 3 m/s. Nas horas < 3 m/s a direção do vento roda 0, 45, …, 315° (8 membros). Métricas no fim do período, contra a área nova observada. Saída em `validacao_out/cos2025/direcoes_incertas.{csv,log}`.

Medianas do índice de Sørensen (S):

| Variante | S | Área observada apanhada |
|---|---|---|
| Simulação única (hoje) | 0.25 | 0.21 |
| Ardido em ≥ 50% dos membros | 0.19 | – |
| União dos 8 membros | 0.22 | 0.42 |
| Melhor membro (referência: pressupõe saber a direção certa) | 0.29 | – |
| Anel nulo com a área observada | 0.37 | – |

- O mapa de ≥ 50% só ganha à simulação única em 53% dos períodos, o mesmo que ao acaso.
- Mesmo escolhendo a melhor direção, S só sobe para 0.29. O que falta é sobretudo área: a simulação única tem, em mediana, 0.53 da área observada.
- O anel nulo ganha à simulação única em 78% dos períodos.

**Decisão:** sem conjunto de direções. O simulador mostra só um aviso quando o vento sustentado médio nas horas simuladas é < 3 m/s (`simulation.vento_fraco`, `meta.vento_fraco`).

## Resultados — Fase 2 com fogo de copas no simulador (2026-11-22)

`perimetros.py --copas` (e `--rajadas --copas`): `crown_fire.py` aplicado píxel a píxel no simulador (Van Wagner + Cruz 2005, ROS final = max(superfície, copas)), com a elipse de superfície. LFMC climatologia, como na v1. Mesmos 164 períodos. Saídas `validacao_out/perimetros_{sust,rajadas}+copas.{csv,gpkg}`. Tempo: ~3 h (sust) / ~6.5 h (rajadas).

Fim de cada período, medianas:

| Variante | Sørensen (nulo 0.30) | Sim > nulo | Razão de áreas | Dentro de ×2 | S melhorou / piorou |
|---|---|---|---|---|---|
| Sustentado, sem copas | 0.29 | 49% | 0.86 | 39% | — |
| Sustentado, com copas | 0.25 | 41% | 1.48 | 34% | 37 / 83 |
| Rajadas, sem copas | 0.30 | 43% | 1.85 | 34% | — |
| Rajadas, com copas | 0.19 | 35% | 3.59 | 23% | 24 / 109 |

Por tercil de área observada (razão de áreas e Sørensen, sem → com copas):

| | Sustentado | Rajadas |
|---|---|---|
| Pequenos | 1.91 → 3.21; S 0.24 → 0.18 | 4.27 → 9.03; S 0.22 → 0.08 |
| Médios | 1.09 → 2.01; S 0.38 → 0.29 | 2.32 → 4.14; S 0.39 → 0.24 |
| Grandes | 0.35 → 0.55; S 0.26 → 0.25 | 0.65 → 1.19; S 0.31 → 0.26 |

Forma (retângulo mínimo da área nova simulada, comprimento/largura): sustentado 1.49 → 1.42, rajadas 1.77 → 1.58, com a área ×1.43 / ×1.74. **As copas fazem o fogo crescer sem alongar (até fica mais redondo).**

### Leitura

1. **Pior em todas as métricas.** O ganho da Fase 3 (velocidade da cabeça por ponto) não passa para os perímetros: o aumento de ROS espalha-se pelos flancos e pela retaguarda, porque a elipse continua a ser a da superfície (LB pelo vento de meia-chama) e todo o píxel com copado passa a arder à velocidade de copas em qualquer direção.
2. **Os fogos grandes quase não ganham** (S 0.26 → 0.25 mesmo com a área a subir de ×0.35 para ×0.55): o que lhes falta é alongamento e direção, não área.
3. **Dados**: com 22% dos píxeis com CBD no teto (0.45) o fogo de copas fica quase sempre ativo quando inicia — amplifica o efeito.

### Decisão / próximos passos

- `fogo_copas` deve ficar **False por omissão no simulador** até haver forma própria; na triagem (por ponto) mantém-se.
- Para o simulador, aplicar copas só na direção da cabeça: ROS de copas apenas onde o ângulo ao vento é pequeno (ou usar ROS_copas como ROS da cabeça e calcular flancos/retaguarda a partir do LB de copas, p.ex. Rothermel 1991 LB = 1 + 0.125·U20mph, Alexander 1985), e repetir a Fase 2.
- Rever o teto de CBD do landscape.

## Resultados — intensidade vs FRE e crescimento vs FGR (2026-11-27)

Script `scripts/validacao_ptfiresprd/fre_fgr.py` → `validacao_out/relatorio_fre_fgr.txt`, `fre_casos.csv`, `fgr_intervalos.csv`. `ros_ponto.py` passou a gravar também `fli_total_mediana_*`, `hpa_total_mediana_*` e `cfb_medio_*` (superfície + copa ardida por `crown_fire.py`, a cadeia da triagem); corrido com `--lfmc borda_chuva --copas`.

Unidades do L2 (Benali et al. 2023, Tabela A5): `area` ha, `growth_rat` ha/h, `FRE` TJ (MSG-SEVIRI), `FRE_flux` GJ/ha/h. A FRE de cada janela de 30 min é repartida pelas progressões **proporcionalmente à área ardida** (secção 2.4) — a energia por área de uma progressão é por isso em parte um artefacto da repartição.

### Intensidade (490 progressões com FRE, 50 fogos)

Observado: HPA_obs = FRE/área/f_rad (f_rad = 0.15, Wooster et al. 2005); I_obs = HPA_obs · ROS_obs. Mediana HPA_obs 18 800 kJ/m² (consumo ~1.0 kg/m²), I_obs 2 230 kW/m (P10–P90 250–8 300).

| | Spearman | Razão mediana mod/obs | Dentro ×2 |
|---|---|---|---|
| FLI total (sust) vs I_obs | 0.15 | 1.12 | 32% |
| FLI total (rajadas) vs I_obs | 0.16 | 2.86 | 28% |
| FLI só superfície (sust) | 0.24 | 0.89 | — |
| HPA modelo vs HPA_obs | 0.04 | 1.08 | 41% |
| ROS modelo vs ROS obs (mesmos casos) | 0.61 | — | — |

- **Nível absoluto certo, ordenação quase nula.** A razão mediana ~1 depende de f_rad (0.75 com f_rad 0.10, 1.50 com 0.20).
- **A FLI do modelo é dominada pelo HPA do modelo** (Spearman 0.83), que não tem relação nenhuma com a energia por área observada (0.04; 0.14 por fogo). A ROS do modelo tem skill (0.61); o HPA tira-lho. I_obs ≈ HPA_obs × ROS_modelo ordena a 0.68.
- **Por modelo de combustível** (HPA mediano obs → modelo, kJ/m²): FM232 15 300 → 1 700 (×0.11), FM221 49 500 → 21 000, FM235 26 900 → 8 700, FM233 19 900 → 43 000 (×2.2), FM223 17 500 → 28 500 (copa ardida 0.32). O herbáceo consome 9× menos do que o observado nos polígonos onde é dominante — provável mistura de combustíveis/mapa, não só o modelo.
- **Categorias Tedim**: igual em 25%, ±1 em 66%; o modelo comprime: Q1 de I_obs 330 → 2 280 kW/m, Q4 7 600 → 4 200.
- Limites: SEVIRI a ~4 km (perde FRP fraca, satura em frentes rápidas: HPA_obs desce com a ROS, −0.32), repartição da FRE por área, f_rad incerta. É a única medida de intensidade disponível; serve para ordenação grosseira, não para calibrar.

### Crescimento em área (526 intervalos da Fase 2)

| Variante | Spearman | Razão mediana | Dentro ×2 | Q1 obs → sim (ha/h) | Q4 obs → sim | Amplitude P10–P90 obs / sim |
|---|---|---|---|---|---|---|
| Sustentado | 0.19 | 0.74 | 37% | 26 → 106 | 951 → 153 | 1.8 / 1.1 ordens |
| Rajadas | 0.14 | 1.41 | 36% | 26 → 206 | 951 → 262 | 1.8 / 1.1 |
| Sustentado + copas | 0.27 | 1.32 | 34% | 26 → 155 | 951 → 359 | 1.8 / 1.3 |
| Rajadas + copas | 0.22 | 3.42 | 25% | 26 → 411 | 951 → 744 | 1.8 / 1.4 |

- **O simulador comprime o crescimento**: 10× menos amplitude (1.1 vs 1.8 ordens de grandeza); os intervalos lentos saem 4× acima, os rápidos 6× abaixo. As copas alargam um pouco a amplitude mas sobem tudo.
- A ROS da cabeça ordena (0.5–0.6 na Fase 1) mas o FGR não (0.2): o crescimento em área depende da largura da frente (flancos), o que aponta outra vez para a forma da elipse (LB) e para a falta de paragem/abrandamento.

### Implicações

1. A **categoria de triagem** (limiares de FLI) herda um HPA sem skill; a ROS sozinha ordena melhor a intensidade observada do que a FLI do modelo. A rever: rever cargas/consumo por modelo (FM232, FM233), ou classificar com mais peso na ROS.
2. Para o simulador, reforça a prioridade da **forma (LB)** e do **abrandamento** sobre a velocidade da cabeça.

## Resultados — alongamento da elipse (LB) (2026-11-28)

`simulation.py` ganhou `modelo_lb` (`MODELOS_LB`): `anderson_meia_chama` (omissão, o anterior: Anderson 1983 com o vento efetivo de meia-chama), `alexander_10m` (Alexander 1985 com o vento aberto a 10 m) e `anderson_20ft` (Anderson com o vento aberto a 20 pés). Nos dois novos, o vento aberto é o vento efetivo de meia-chama (com encosta) a dividir pelo WAF do píxel. `perimetros.py --lb` (agora retomável: grava por período em `.parcial`); métricas de forma em `forma_perimetros.py` → `relatorio_forma.txt`. Sem copas, LFMC climatologia, 164 períodos.

| Variante | Sørensen (nulo 0.30) | > nulo | Razão de áreas | C/L sim (obs 2.39) | Desvio sim (obs 1.41) | S com direção < 45° | Razão pequenos / grandes |
|---|---|---|---|---|---|---|---|
| sust, Anderson meia-chama | 0.29 | 49% | 0.86 | 1.49 | 0.78 | 0.38 | 1.91 / 0.35 |
| sust, Alexander 10 m | 0.27 | 45% | 0.41 | 1.88 | 1.20 | 0.34 | 1.29 / 0.22 |
| sust, Anderson 20 pés | 0.24 | 40% | 0.32 | 1.99 | 1.30 | 0.29 | 1.12 / 0.17 |
| rajadas, Anderson meia-chama | 0.30 | 43% | 1.85 | 1.77 | 1.14 | 0.35 | 4.27 / 0.65 |
| **rajadas, Alexander 10 m** | 0.29 | 47% | **0.81** | **2.24** | 1.60 | 0.36 | 1.91 / 0.34 |
| rajadas, Anderson 20 pés | 0.25 | 43% | 0.62 | 2.46 | 1.71 | 0.32 | 1.75 / 0.30 |

### Leitura

1. **A forma fica certa com Alexander 10 m + rajadas** (C/L 2.24 vs 2.39 observado; área 0.81). O LB de meia-chama ficava perto de 1 sob copado (WAF 0.1–0.2), mesmo com vento forte.
2. **O Sørensen não sobe** (0.29–0.30 em todas as variantes razoáveis), nem com a direção certa. Com a mesma ROS da cabeça, alongar só tira largura: a área cai para metade e os flancos que compensavam a cabeça lenta desaparecem. Confirma que a ROS da cabeça está ×0.5 (Fase 1) e que esse é agora o limitador, junto com a direção.
3. **Anderson a 20 pés alonga demais** (C/L 2.46, desvio 1.71) e perde em tudo — descartado.
4. Os grandes continuam ×0.2–0.35: falta-lhes velocidade da cabeça, não forma.

### Decisão / próximos passos

- `alexander_10m` é o modelo de forma a adotar, **mas só junto com a correção da ROS da cabeça** (rajadas e/ou LFMC `borda_chuva`); sozinho com vento sustentado encolhe a área para 0.41. A omissão fica `anderson_meia_chama` até lá.
- Próxima corrida: `--rajadas --lfmc borda_chuva --lb alexander_10m` (e o mesmo com `--copas`, agora que a forma deixa de vir da superfície).

### Alexander 10 m + correção da cabeça (2026-11-28)

| Variante (todas rajadas) | Sørensen (nulo 0.30) | > nulo | Razão de áreas | C/L sim | S com direção < 45° | Razão pequenos / médios / grandes |
|---|---|---|---|---|---|---|
| Anderson meia-chama | 0.30 | 43% | 1.85 | 1.77 | 0.35 | 4.27 / 2.32 / 0.65 |
| Alexander | 0.29 | 47% | 0.81 | 2.24 | 0.36 | 1.91 / 1.02 / 0.34 |
| Alexander + borda_chuva | 0.29 | 49% | 0.87 | 2.24 | 0.37 (68% > nulo) | 2.01 / 1.02 / 0.40 |
| copas (Anderson meia-chama) | 0.19 | 35% | 3.59 | 1.58 | 0.22 | 9.03 / 4.14 / 1.19 |
| copas + Alexander + borda_chuva | 0.27 | 41% | 1.22 | 2.24 | 0.31 | 3.78 / 1.60 / 0.70 |

- `borda_chuva` quase não mexe nos perímetros (ganho marginal; só pesa no herbáceo fora do verão).
- Com Alexander, as copas deixam de estragar a forma (S 0.19 → 0.27, área ×3.6 → ×1.2) e os grandes sobem para ×0.70 — mas os pequenos ficam ×3.8 e o Sørensen global continua abaixo da variante sem copas (efeito do teto de CBD 0.45, ver Fase 2 com copas).
- **Teto atual ~0.29–0.30 ≈ anel nulo no agregado; ~0.37 vs 0.28 com a direção certa.** A forma deixou de ser o problema; o que resta é a direção (23–37% dos períodos fora de 45°) e a falta de amplitude dinâmica (pequenos sobrestimados, grandes subestimados) — abrandamento/combate/paragem e, para os grandes, a cabeça.

Recomendação: `alexander_10m` passa a ser o melhor modelo de forma; adotar como omissão no simulador em conjunto com rajadas (ou com o vento que o simulador usa em produção, a confirmar). Copas no simulador só depois de rever o teto de CBD.

## Resultados — perímetros com os modelos de combustível de 2015 (2026-12-07)

Landscape por fogo com o combustível todo da COS 2015 (`scripts/validacao_ptfiresprd/landscape_2015.py`):
- tabela de equivalências, regadio 93 do landscape de produção;
- copado = mediana por classe COS 2015 em píxeis não ardidos;
- relevo do landscape de produção;
- margem de 10 km.

Variante rajadas + borda_chuva + alexander_10m, `perimetros.py --landscape-2015`. Saídas em `validacao_out/landscape_2015/`. Valores com vegetação atual (COS 2025) → combustível 2015:

| Grupo | Sørensen | Razão de área | Área dentro de ×2 | > nulo | 2015 melhor | n |
|---|---|---|---|---|---|---|
| Todos | 0.26 → 0.25 | 0.70 → 0.88 | 35% → 29% | 47% → 47% | 40% | 164 |
| 2017 | 0.22 → 0.19 | 0.41 → 0.33 | 29% → 23% | 37% → 32% | 28% | 65 |
| Outros anos | 0.32 → 0.31 | 1.02 → 1.60 | 38% → 32% | 54% → 57% | 48% | 99 |
| 15/10/2017 | 0.11 → 0.09 | 0.15 → 0.13 | 17% → 13% | 23% → 17% | 30% | 30 |

Razão de área por tercil de área observada:

| Tercil | Atual | 2015 |
|---|---|---|
| Pequenos | 1.95 | 2.81 |
| Médios | 0.88 | 1.22 |
| Grandes | 0.34 | 0.31 |

- Forma e direção quase iguais: C/L 2.36 (obs 2.39); direção < 45° em 63%.
- Com direção certa: S 0.36, 66% acima do nulo.

Leitura:
- O combustível de 2015 não melhora os perímetros. A amplitude piora: os pequenos crescem mais e os grandes continuam pequenos.
- Em 2017 piora: mais pinhal (227) com o copado a abrigar o vento, e sem fogo de copas. É o mesmo achado 4 da Fase 1.
- Fora de 2017, a área sobe (×1.6) e a sobreposição fica igual.
