# Comparação de combustíveis ICNF vs ANEPC no simulador — grandes incêndios de 2026 (plano)

Estado: **plano, não implementado** (2026-12-02).

Objetivo: correr o simulador nos 11 incêndios de 2026 com mais de 1000 ha,
uma vez com a landscape atual do ICNF e outra com o mapa de combustíveis da
ANEPC, e perceber (a) quanto muda o resultado e (b) qual dos dois se aproxima
mais do que ardeu.

## Dados de partida (verificados)

| | ICNF (atual) | ANEPC |
|---|---|---|
| Ficheiro | `data/landscape_pt/Landscape_COS_2025_cog.tif` (o de produção) | `fuel_models_ANEPC/fuelmap.tif` |
| Conteúdo | 8 bandas: elevação, declive, exposição, combustível, cobertura, altura, CBH, CBD | **só o modelo de combustível** |
| Resolução / CRS | 10 m, EPSG:3763 | 50 m, EPSG:32629 (UTM 29N) |
| Base | COS 2025 + regras (geologia, LiDAR, NDVI, ardidos 2022–25) | COS 2023 + CLC 2018 (regadio) + tempo desde o último fogo + coberto arbóreo Copernicus 2018 (Benali, ISA) |
| Classes | 211–237 (Fernandes), 91/93/98/99 | 221, 223, 227, 231–237, 98, e **4 (NFFL4)**: regeneração densa de pinhal e árvores tombadas pela tempestade Kristin |

- A concordância entre os dois mapas é baixa (matriz em `analise_FuelModels_ANEPC_ICNF_v1.pdf`). O caso maior é o regadio ICNF (93): a ANEPC só o põe como não combustível em 26% dos casos; ~40% são herbáceas e 16% são matriz herbáceo-arbustiva. O 222 do ICNF passa a 232/236 na ANEPC.
- **O modelo 4 não existe em `data/fuel_models_pt.csv`.** É preciso acrescentá-lo (NFFL4 / Anderson 1982: 1h 11,2 t/ha, 10h 9,0, 100h 4,5, lenhoso vivo 11,2; SAV ≈ 6560 m⁻¹; profundidade 183 cm; humidade de extinção 20%; 18 600 kJ/kg), só para esta comparação.
- `AA2026/AA_2026_1000ha.xlsx` tem 11 incêndios (Vouzela 12 745 ha … Proença-a-Nova 1 017 ha). Inclui a hora do alerta, a extinção, as áreas de povoamento, mato e agrícola, e o ponto de início. As colunas `x`/`y` são PT-TM06 com +200 000 / +300 000 (confirmado em Valpaços, < 5 m de erro).
- Os KML têm o **perímetro final** de cada incêndio (ICNF, "em análise"). O de Vouzela tem 127 polígonos, que se juntam num só. **Não há progressões**: ao contrário do PT-FireSprd, só se pode comparar com a área final.

## Desenho da experiência

### 1. Landscape ANEPC (`scripts/comparacao_anepc/landscape.py`)

Copiar a landscape ICNF e substituir só a banda do combustível pelo mapa ANEPC, reprojetado para a grelha de 10 m em EPSG:3763 por vizinho mais próximo. Relevo e copas ficam iguais, para que a única diferença seja o combustível.

O problema são as copas. A ANEPC não traz camadas de copa, e as do ICNF entram no cálculo do vento junto às chamas (WAF) e no fogo de copas. Há três opções:

- **A. Copas do ICNF tal como estão.** É o mais simples. Mas um píxel que a ANEPC classifica como mato, onde o ICNF tem pinhal, fica com vento reduzido pelo copado: uma mistura incoerente.
- **B. Copas do ICNF só onde a ANEPC tem floresta (221, 223, 227, 4)**, e zero no resto. Fica coerente com a classificação da ANEPC. **Recomendo esta.**
- C. Fazer A e B. Custa o dobro das corridas, mas mede o efeito das copas à parte.

Sensibilidade opcional: o mapa ICNF agregado a 50 m (moda). Serve para separar o efeito da resolução (50 m contra 10 m) do efeito da classificação.

### 2. Ignição, meteorologia e duração (`scripts/comparacao_anepc/simula.py`)

- **Ignição:** ponto de início do SGIF (x/y corrigidos). Não usar a primeira coordenada da fogos.pt, que erra 625 m em mediana (validação SGIF).
- **Meteorologia:** ERA5 horário do Open-Meteo, com a mesma função `era5_fogo` da validação PT-FireSprd, guardado em cache. Humidade dos vivos por climatologia, com o herbáceo `borda_chuva`.
- **Duração:** **24 h a partir do alerta**, ou até à extinção se for antes (Vinhais apagou em 5 h, Fornos de Algodres em 2,5 h). Os incêndios grandes duraram 2 a 5 dias, por isso 24 h não chegam ao perímetro final (ver métricas). Instantâneos às 1, 3, 6, 12 e 24 h.
- **Configuração do simulador** (igual nas duas landscapes):
  - principal: a melhor variante validada no PT-FireSprd, com rajadas, `modelo_lb="alexander_10m"` e sem copas;
  - sensibilidade: a de produção, com vento sustentado, Anderson de meia-chama e sem copas.

  São 11 incêndios × 2 landscapes × 2 configurações = 44 corridas, mais 22 se se escolher a opção C. Estimo 3 a 6 horas. O script grava por corrida e retoma, como o `perimetros.py`.

### 3. Comparações

**a) Combustível dentro do perímetro final** (sem simular, rápido). Área por classe em cada mapa e por grupo: povoamento, mato, agrícola/herbáceo, não combustível. Compara-se com a divisão do SGIF (`Área Pov.`, `Área Mato`, `Área Agrícola`), que é independente dos dois mapas. Isto mostra qual dos mapas descreve melhor o que ardeu, por exemplo quanto "não combustível" cada um põe dentro de uma área que ardeu.

**b) ICNF vs ANEPC, simulação contra simulação.**
- Área às 1, 3, 6, 12 e 24 h e razão ANEPC/ICNF.
- Sørensen entre os dois perímetros simulados.
- Distribuição da velocidade, intensidade e chama dentro do perímetro.
- Categorias de potencial 1 a 7.
- Direção e alongamento.

**c) Simulações contra o perímetro final.** Sem progressões, o Sørensen às 24 h com a área final é injusto: um incêndio de 5 dias não cabe em 24 h. Por isso, as métricas principais são:
- **Precisão:** fração da área simulada que fica dentro do perímetro final. Área simulada fora do perímetro é área que nunca ardeu, ou seja, um erro do modelo. É a métrica mais limpa sem progressões.
- **Recall:** fração do perímetro final coberta às 24 h, lida como "quanto do incêndio se previa no primeiro dia".
- Direção: centróide simulado contra centróide observado, a partir da ignição.
- Para os incêndios que acabaram em menos de 24 h (Vinhais, Fornos de Algodres e talvez Portel), Sørensen completo na hora da extinção.

**d) Triagem no ponto de ignição** (opcional, segundos): a categoria que a triagem daria com cada mapa, com as regras de 50 m e 300 m.

### 4. Saídas

- `validacao_out/anepc_*.csv` com as métricas por incêndio, landscape e configuração.
- Um mapa por incêndio: perímetro final, simulação ICNF e simulação ANEPC, cada uma com combustível de fundo. Será uma página de mapas como a dos perímetros PT-FireSprd, ou figuras para a apresentação.
- Uma secção de resultados neste ficheiro.

## Riscos e limites

- **Sem progressões, nem combate, nem meteorologia observada no local.** O ERA5 tem malha de 9 a 31 km e a validação PT-FireSprd mostrou que a direção falha em ~1/3 dos períodos. Por isso as diferenças entre mapas valem mais do que o acerto absoluto de cada um.
- Os perímetros finais estão "em análise" e incluem reacendimentos e várias frentes. O ponto de início é o do alerta.
- **A ANEPC tem 50 m e o ICNF 10 m.** Parte da diferença será só resolução: estradas, linhas de água e manchas pequenas de não combustível desaparecem a 50 m. É para isso que serve a variante opcional de 50 m.
- O modelo 4 (NFFL4) é americano. O seu comportamento pesa nas zonas afetadas pela tempestade Kristin, se algum destes incêndios lá passar (a verificar no passo 3a).
- 11 incêndios é pouco para conclusões estatísticas. O resultado será sobretudo descritivo, caso a caso.

## Decisões do utilizador (2026-12-02)

1. Copas: as do ICNF, tal como estão (só a banda FuelModel é trocada).
2. Duração: alerta → extinção da tabela `AA2026/AA_2026_1000ha.xlsx`
   (snapshots 1, 3, 6, 12, 24, 48… h e a hora da extinção).
3. Extras incluídos: landscape `icnf50` (ICNF agregado a 50 m pela moda,
   só com a configuração "melhor") e triagem no ponto de ignição a 50/300 m.

## Resultados (2026-12-02)

55 simulações (11 incêndios × {icnf, anepc} × {melhor, producao} + icnf50 ×
melhor), sem falhas. Saídas em `validacao_out/anepc/`: `relatorio.txt`,
`metricas.csv`, `entre_landscapes.csv`, `mapas/<codigo>.png`,
`combustivel_perimetro*.csv`, `triagem_ignicao.csv`.

### Composição do combustível (soma dos 11 perímetros finais, % da área)

| Classe | ICNF | ANEPC |
|---|---|---|
| FM233 (mato alto) | 10.8 | **32.5** |
| FM234 | 18.4 | 4.1 |
| FM227 / FM223 / FM221 | 20.0 / 20.1 / 8.4 | 16.5 / 20.0 / 7.3 |
| FM222, 224, 226, 214 | 7.3 | 0 (a ANEPC não as usa) |
| FM235–237 | 0.3 | 6.8 |
| NFFL4 | — | 2.4 |
| não combustível (91/93/98/99) | 4.5 | 2.4 |

A ANEPC troca sobretudo FM234 por FM233, que propaga mais depressa.
Discordância com a divisão pov./mato/agrícola do SGIF praticamente igual
(mediana 0.06 ICNF, 0.05 ANEPC). Mas a divisão do SGIF deve vir da COS e,
por isso, não é independente de nenhum dos dois mapas.

### Triagem no ponto de ignição

A ANEPC dá FM233 com mais frequência. A 50 m, a categoria sobe em 6 dos 11
incêndios, desce em 1 e fica igual em 4 (em Chaves passa de 1 para 5).

### Simulação — perímetro no fim (medianas, 11 incêndios)

| Config. | Landscape | Área sim./obs. | Precisão | Recall | Sørensen | Recall 24 h | Erro dir. 24 h |
|---|---|---|---|---|---|---|---|
| melhor | icnf | 3.9 | 0.20 | 0.78 | **0.20** | 0.50 | 17° |
| melhor | icnf50 | 8.1 | 0.12 | 1.00 | 0.15 | 0.66 | 15° |
| melhor | anepc | 16.9 | 0.06 | 1.00 | 0.11 | 0.84 | 16° |
| producao | icnf | 4.5 | 0.15 | 0.60 | 0.16 | 0.23 | 34° |
| producao | anepc | 17.9 | 0.06 | 1.00 | 0.10 | 0.50 | 17° |

- Nas duas configurações, o ICNF fica mais perto do perímetro final: o
  Sørensen é melhor em 8 dos 11 incêndios na "melhor" e em 7 dos 11 na
  "producao" (1 empate). A ANEPC ganha sobretudo onde o simulador fica
  *aquém* do observado: Vouzela (0.57 vs 0.39), Fornos de Algodres e
  Vinhais. Os dois últimos têm durações suspeitas (2.5 h e 4.8 h para
  > 1000 ha). Na "producao", ganha também em Valpaços (0.24 vs 0.22).
- Comparando as simulações entre si: a ANEPC queima 1.3× a área do ICNF
  nas primeiras 3 h e ~2× a partir das 6–12 h. O Sørensen ANEPC↔ICNF é
  0.73 nas primeiras 3 h e 0.6–0.65 depois disso. O ICNF a 50 m fica a
  0.91–0.94 do ICNF até às 24 h. A diferença vem da classificação, não da
  resolução.
- Na 1.ª hora, dentro do perímetro, a ANEPC dá ROS mediano de 19 m/min
  (ICNF 15) e FLI de 4.8 MW/m (ICNF 4.1). A fração da área em categoria
  5 (FLI 10–30 MW/m) é 35% com a ANEPC e 14% com o ICNF.
- Em fogos de vários dias, todas as variantes ficam ×4–×18 acima do
  observado (o simulador não modela combate nem a quebra noturna da
  atividade). O recall perto de 1 da ANEPC é, por isso, sobretudo um efeito
  do excesso de área. A métrica mais justa é a das 24 h: aí a ANEPC tem
  mais recall (0.84 vs 0.50) e menos precisão (0.28 vs 0.35).
- Em Boticas, a simulação ANEPC chegou à borda do recorte (25 km): a área
  ANEPC desse incêndio está subestimada.

### Conclusão

Com o simulador atual, que não tem supressão, o mapa ANEPC torna o fogo
mais rápido e mais intenso (sobretudo pelo FM233) e piora o ajuste ao
perímetro final. Isto não prova que o mapa ANEPC esteja errado: num
simulador com combate, mais velocidade pode ser realista nas primeiras
horas. Mas, para usar no FireTriage, não há ganho que justifique trocar.
A resolução de 50 m, por si só, quase não muda nada.
