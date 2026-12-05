# Plano — correção do copado (landscape de produção COS 2025)

Estado: **plano, nada implementado** (2026-12-04).

Âmbito:
- landscape: `Landscape_COS_2025_cog.tif`, o de produção. Decisão do
  utilizador: é o único, na versão `portugal` e em todos os testes
  PT-FireSprd;
- bandas: TreeCoverDensity (TCD, %), StandHeight (SH, dm),
  CanopyBaseHeight (CBH, dm) e CanopyBulkDensity (CBD, kg/m³ × 100).

## 1. Diagnóstico (amostra de 5.6 M píxeis, 2026-12-04)

| Problema | Medida |
|---|---|
| CBD não é um dado por píxel | É uma constante por modelo: 211/223/224 → 0.22; 213/227 → 0.19; 222/226 → 0.08; 214 → 0.05; 221 → 0.01. Spearman com a TCD 0.14. |
| Copa sem árvores | 12.7% dos píxeis combustíveis (22–44% dos povoamentos) têm TCD = 0. Desses, 73–98% têm SH > 0 e 100% têm CBD. É sobretudo nos modelos 227, 222, 223 e 226. |
| SH baixa | Mediana de 2.4 m em 213/222/226 mesmo com TCD ≥ 20%; com TCD = 0, 0.7–2.1 m. Parece um modelo de altura do coberto que apanha sub-coberto e mato. |
| CBH não é independente | CBH = 0.28–0.40 × SH (Spearman 0.99). Mediana 0.9 m; 25% ≤ 0.3 m. |
| Iniciação trivial | Com FMC 100%, I₀ de Van Wagner < 500 kW/m em 73% dos píxeis com copa (mediana 168 kW/m). |
| Incoerência no código | Cada uso do copado tem o seu limiar de TCD: WAF > 0%, sombra no Simard > 10%, projeções < 50% = aberto, fogo de copas sem nenhum (só CBH e CBD > 0). |

Efeito: um povoamento sem cobertura leva o vento sem abrigo e a humidade
sem sombra (o pior caso à superfície). Mesmo assim, a copa arde à primeira.

Máscaras candidatas: % dos píxeis de povoamento que continuam a ter copado.

| | SH > 0 | ≥ 2 m | ≥ 3 m | ≥ 4 m | ≥ 5 m |
|---|---|---|---|---|---|
| TCD > 0 (≡ ≥ 10%) | 66% | 46% | 39% | 32% | 27% |
| TCD ≥ 20% | 64% | 46% | 38% | 32% | 27% |
| TCD ≥ 30% | 58% | 44% | 37% | 31% | 26% |

A altura pesa muito mais do que a cobertura. A TCD não tem valores entre
1 e 9%.

## 2. Princípios

1. **Uma só definição de copado**, usada nos quatro sítios: WAF, sombra
   no Simard, altura das projeções e fogo de copas.
2. **A correção é feita no código, ao ler.** O ficheiro de produção não se
   altera (é o landscape decidido).
   - Mais tarde pode gravar-se um COG corrigido para poupar cálculo, mas
     tem de dar exatamente o mesmo resultado.
3. **Sem copado**, o povoamento comporta-se como o seu modelo de
   superfície (o 22x já inclui o sub-coberto), sem fogo de copas.
4. **Parâmetros por espécie numa tabela de dados** (CSV com fontes), como
   os modelos de combustível. Não ficam no código.

## 3. Passos

### C0 — Origem das bandas e verificação externa (antes de escolher limiares)
- Saber quem produziu SH, CBH e CBD do COS 2025 e com que método. **Pergunta
  ao utilizador.** Se a SH for um modelo de altura do coberto, ela própria
  é aproveitável com um limiar. Se for outra coisa, tem de ser revista.
- Comparar a SH com uma referência independente numa amostra de píxeis:
  - alturas de árvore do IFN6 por espécie;
  - um modelo de altura do coberto: LiDAR da DGT onde existir, ou um CHM
    global a 10 m (p. ex. Lang et al. 2023).
- Confirmar que a TCD é o HRL Tree Cover Density do Copernicus (ano de
  referência, que pode ser anterior a fogos e cortes recentes).

### C1 — Definição única: `copado.py` (novo, biblioteca pura)
- `estado_copado(fm, tcd, sh, cbh, cbd) -> Copado(presente, cobertura, sh,
  cbh, cbd)`, mais a versão vetorizada para as janelas do simulador.
- `presente` = modelo de povoamento (211–227) **e** TCD ≥ T **e**
  SH ≥ H_min(espécie).
  - T e H_min saem da validação (C5). Pontos de partida: T = 20%,
    H_min = 4 m (5 m é a definição de árvore da FAO).
- Sem copado: cobertura = 0, CBH = CBD = 0, SH = 0.
- Os quatro usos passam a ler daqui:

  | Uso | Ficheiros |
  |---|---|
  | WAF | `weather.derive_fire_weather`, `simulation._midflame_no_ponto` |
  | Sombra no Simard | `triage.py`: `has_overstory = copado.presente` |
  | Projeções | `spotting._altura_coberto`: o limiar de 50% para "aberto" mantém-se, mas só com copado presente |
  | Fogo de copas | `triage._check_crown`, simulação (`simulation.py:307`) |

### C2 — CBH
- A CBH do raster é a SH vezes uma razão. Com a máscara, os casos de
  0.1–0.9 m (SH < 2–3 m) desaparecem.
- Mínimo por espécie como salvaguarda. Proposta: CBH ≥ 1–2 m conforme a
  espécie, a confirmar na literatura.
- Teste de sensibilidade: CBH do raster vs SH × razão de copa por espécie
  (IFN).

### C3 — CBD por espécie e por cobertura
- **Espécie a partir do modelo:**

  | Espécie | Modelos |
  |---|---|
  | eucalipto | 211, 223, 224 |
  | pinheiro-bravo | 213, 227 |
  | resinosas de agulha curta | 214 |
  | folhosas caducifólias | 212, 221 |
  | esclerófilas (sobreiro/azinheira) | 222 |

  Os 225 e 226 não têm espécie. Herdam-na da COS, se houver uma COS
  recente com nível de espécie; senão ficam com um valor genérico de
  "povoamento misto" (ver as decisões).
- **Fórmula:** CBD = CBD_ref(espécie) × min(TCD / TCD_ref(espécie), 1.2),
  dentro de [0, CBD_max(espécie)]. A densidade de copa escala com a
  densidade do povoamento, e a TCD é o único indicador dela que temos.
  - Alternativa: CFL_ref(espécie) × TCD/100 / (SH − CBH). É mais física,
    mas explode quando a copa é curta. Fica como variante de teste.
- **Tabela de referência** `data/copado_especies_pt.csv`, com colunas
  CBD_ref, CBD_max, TCD_ref, H_min, CBH_min, razão de copa e fonte.
  - Valores retirados da literatura ibérica:
    - pinheiro-bravo: Fernandes et al.; Ruiz-González & Álvarez-González
      (Galiza);
    - pinheiros mediterrânicos: Mitsopoulos & Dimitrakopoulos;
    - equações de Cruz et al. 2003 como referência;
    - eucalipto: procurar fontes portuguesas e australianas;
    - folhosas: valores baixos.
  - **Nenhum número entra sem fonte.** Este passo é de pesquisa e a tabela
    é revista pelo utilizador antes de se usar.

### C4 — FMC (humidade foliar), opcional e fora do núcleo
- Hoje a FMC é fixa em 100%. A iniciação depende muito dela (I₀ ∝
  (460 + 25.9·FMC)^1.5).
- Deixar a FMC como parâmetro por espécie na tabela. Uma FMC sazonal é um
  plano à parte, que pode reutilizar a abordagem da LFMC climatologia.

### C5 — Validação, toda com o COS 2025
1. **Base:** refazer com o COS 2025 *sem* correção a Fase 1 (ROS) e a
   Fase 3 do PT-FireSprd, para ter a referência do landscape de produção.
   Os números anteriores eram com v2026/ICNF.
2. **Variantes:**
   - (a) atual;
   - (b) só a máscara C1, com uma grelha de T ∈ {10, 20, 30} e
     H_min ∈ {2, 3, 4, 5} m;
   - (c) máscara + CBH mínima;
   - (d) máscara + CBH + CBD por espécie.
3. **Métricas:**
   - ROS dentro de ×2;
   - viés por classe de velocidade;
   - % de períodos com fogo de copas por modelo, comparada com o que o
     PT-FireSprd regista (se tiver tipo de fogo ou ROS > ~30 m/min);
   - Sørensen dos perímetros (rajadas + borda_chuva + alexander_10m, com e
     sem copas no simulador).
4. **Triagem:** AUC/recall contra o SGIF 2026, com o script de avaliação
   fixo (T3 do `PORTUGAL_PLAN.md`).
5. **Critério:** escolher a variante e os limiares que melhoram a ROS e
   não pioram os perímetros. Decidir depois se o fogo de copas volta a ficar
   ligado por omissão no simulador.

### C6 — Testes e documentação
- `tests/test_copado.py`:
  - máscara;
  - os quatro usos concordam no mesmo píxel;
  - CBD monótona na TCD;
  - sem copado não há fogo de copas;
  - regressão com píxeis reais do COS 2025.
- Atualizar o CLAUDE.md: a nota do "teto de 0.45" é do v2026; descrever o
  copado novo.
- `test_api_integration.py` e `test_copas_projecoes.py` verdes.

## 4. Ordem e custo
1. C0, C1 e a base de C5 (refazer PT-FireSprd com o COS 2025) podem andar
   em paralelo. A base de C5 são horas de CPU: Fase 2 ~2–3.5 h por
   variante.
2. C1 + C2 com a máscara → C5 variantes (b, c).
3. C3: pesquisa da tabela → revisão pelo utilizador → C5 variante (d).
4. Entra na branch `portugal` a variante escolhida, com os limiares na
   tabela.

## 5. Decisões pedidas ao utilizador
1. Quem gerou as bandas SH, CBH e CBD do COS 2025, e há documentação
   (fonte da altura; razão CBH/SH; tabela de CBD)?
2. Para os 225/226 (sem espécie): usar uma COS com espécie (qual está
   disponível?) ou um valor genérico?
3. Aceitas que a máscara seja escolhida pela validação dentro da grelha T
   × H_min, ou preferes fixar já uma definição (p. ex. a da FAO: 10% e
   5 m)?
4. C4 (FMC por espécie) entra agora, ou fica para depois?
