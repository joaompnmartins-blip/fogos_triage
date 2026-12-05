# Plano — combate e abrandamento noturno no simulador

Estado: **planeado, não implementado** (2026-12-02).

Motivação: na comparação ICNF vs ANEPC (`COMPARACAO_ANEPC_PLAN.md`), as
simulações de vários dias ficam 4 a 18 vezes acima da área ardida real.
Há duas causas possíveis. O simulador não tem combate. E pode estar a
deixar o fogo correr de noite quase como de dia. Como as duas reduzem o
crescimento, é preciso separá-las *antes* de calibrar, senão uma esconde
a outra.

## O que o simulador já faz (verificado no código)

- Meteorologia horária (ERA5) com vento, temperatura, HR e nebulosidade,
  sincronizada com as humidades pelo mesmo `hour_idx` (`_propagate`).
  Uma parte do efeito noturno já lá está: de noite a HR sobe e o vento
  baixa.
- Humidade dos mortos: Simard 1968 instantâneo (`weather.py`
  `estimate_fine_dead_moisture_pct`). O 1 h é o equilíbrio (EMC) da hora.
  O 10 h e o 100 h são múltiplos fixos do 1 h (×1.28 e por aí fora).
  **Não há inércia (timelag).** O 10 h e o 100 h sobem e descem à hora,
  como o 1 h. E não há radiação solar nem efeito de exposição nas
  humidades.
- Paragem de vértices: um vértice em não combustível (FM98 / NB) fica
  com ROS 0. É o mesmo mecanismo que o `SIMULATION_BARRIERS_PLAN.md`
  quer usar para linhas de combate.
- Não há nada de combate.

## Fase 0 — diagnóstico (sem mexer no simulador)

O objetivo é saber quanto do excesso vem da noite e quanto vem do combate.

1. **Crescimento por hora do dia, observado vs simulado.** As progressões
   do PT-FireSprd têm `t_ini`/`t_fim` por período. Calcular:
   - a área por hora (ou a ROS da frente) observada, agrupada em
     dia (10–20 h), transição e noite (22–07 h);
   - o mesmo nos perímetros já simulados (`perimetros_*.gpkg` da Fase 2).

   Se a razão noite/dia do simulador for muito maior do que a observada,
   o problema noturno é real e mede-se a sua dimensão.
2. **Curva de crescimento dos AA2026.** A área simulada nas horas 1–120 já
   está gravada (`sim_corridas.parte*.csv`). Juntar a área observada ao
   longo do tempo a partir de focos VIIRS (375 m, passagens ~01:30 e
   ~13:30) ou MODIS (FIRMS). Dá 2–4 pontos por dia de área ardida
   observada.
3. **Meios no terreno.** A tabela `occurrence_history` regista
   `operatives`, `vehicles`, `aerial`, `heli_fight` e `plane_fight` a cada
   alteração. Verificar, em **só-leitura** na BD de produção (alto_minho,
   `railway ssh`), quantos dos 11 AA2026 e dos fogos do PT-FireSprd de 2026
   têm histórico de meios, e com que resolução temporal.
4. **Humidades simuladas ao longo do dia.** Fazer o gráfico do 1 h/10 h
   ERA5+Simard num fogo de vários dias (por exemplo, Vouzela) para ver a
   amplitude dia/noite. Comparar com o modelo de Nelson 2000 calculado à
   parte.

Saída: um relatório curto com a razão noite/dia (observada vs simulada) e
a cobertura dos dados de meios. Daqui sai a decisão sobre as fases
seguintes.

## Resultados da Fase 0 (2026-12-02)

Scripts em `scripts/combate_noite/`: `fase0_noite.py` e `fase0_meios.py`.
Saídas em `validacao_out/combate_noite/`: `relatorio_noite.txt`,
`relatorio_meios.txt`, `intervalos_*.csv`, `periodos_ativos.csv`,
`meios_por_fogo.csv` e `historico_fogospt_100ha.csv`. Este último foi
extraído em só-leitura da BD alto_minho.

### 1. Noite — o simulador não corre a mais de noite

Base: corridas por período da Fase 2 do PT-FireSprd. Cada período começa no
perímetro observado. São 526 intervalos entre isócronas, em 53 fogos,
classificados pela posição do sol. As horas do L2 são locais, como o ERA5.

| | Obs. ha/h | Sim. ha/h | Sim./obs. |
|---|---|---|---|
| Dia (todos) | 256 | 168 | 0.66 |
| Noite (todos) | 518 | 168 | **0.32** |
| Dia, sem 2017 | 145 | 165 | 1.14 |
| Noite, sem 2017 | 176 | 224 | 1.27 |
| Misto (intervalos longos que atravessam o pôr/nascer do sol), sem 2017 | 134 | 244 | **1.82** |

(variante `sust`; a variante `rajadas+borda_chuva+alexander_10m` dá o mesmo
padrão)

- **Com todos os fogos**, o simulador fica *aquém* do observado de noite
  (0.32), sobretudo em noites secas (HR < 50 %: 0.21). Mas 70 % dos
  intervalos noturnos são de 2017: o 15 de outubro (Lousã, Arganil, Sertã,
  Alcobaça) e Pedrógão.
- **Sem 2017**, a noite observada também não é mais lenta do que o dia
  (176 vs 145 ha/h). O simulador acerta-lhe razoavelmente (×1.27 com
  vento sustentado, ×0.98 com rajadas).
- **Onde sobra área é nos intervalos mistos**, longos (~7 h) e a atravessar
  o pôr ou o nascer do sol. Aí o simulador põe ×1.8 (mediana ×2.3). É
  aqui que deve estar o “fogo que se deita” e/ou o combate nos flancos.
- **Viés de seleção:** o PT-FireSprd só mapeia propagação ativa. 75 % do
  tempo de cada fogo está dentro de um período e as pausas entre períodos
  não são mais noturnas (45 %) do que as horas ativas (42 %). Ou seja,
  esta base vê as noites em que o fogo correu, não as noites em que
  parou.
- **Humidade do morto:** o Simard instantâneo e uma resposta com inércia
  (τ = 1 h) quase não diferem no 1 h (9.7 vs 9.3 % de noite). No 10 h, o
  simulador (1.28 × 1 h) dá 12.4 % de noite contra 7.4 % com inércia de
  10 h. Ou seja, o simulador põe o 10 h *mais húmido* à noite do que
  devia, o que *trava* o fogo noturno em vez de o acelerar.
  O N2 (Nelson) aceleraria as noites, não as abrandaria.
- **Defeito encontrado (não corrigido):** em
  `estimate_fine_dead_moisture_pct`, o ajuste “ao sol” (−2 pontos com céu
  limpo) aplica-se também de noite, porque só olha para a nebulosidade.
  Num céu limpo noturno, o 1 h sai até 2 pontos mais seco.

### 2. Estados e meios da fogos.pt (BD de produção, só leitura)

- Dos 84 fogos ≥ 100 ha do SGIF 2026, 47 têm histórico de estados e meios
  desde o alerta (o worker só corre desde 15 de julho). Dos 11 AA2026, 9
  têm: faltam Vouzela (2 de julho) e Fornos de Algodres.
- Horas desde o alerta (medianas dos 47):
  - 1.ª passagem a “Em Resolução”: 14.5 h;
  - última saída de “Em Curso”: 17.1 h;
  - extinção SGIF: 28.4 h.
  O fogo está “Em Curso” em cerca de 2/3 do tempo alerta→extinção. 6 fogos
  têm reativação (Em Resolução → Em Curso).
- Meios (operacionais, medianas): 47 à 1 h, 123 às 3 h, 154 às 6 h, pico
  de 225 às ~11.5 h. Meios aéreos: máximo 7. Spearman com a área final:
  0.7 com o pico de operacionais (os meios seguem o fogo, não o
  explicam), 0.3 com os operacionais à 1 h.
- Vinhais: o SGIF dá extinção às 4.8 h, mas a fogos.pt tem o fogo “Em
  Curso” até às 26.9 h. A duração do SGIF está errada, como se
  suspeitava.

### 3. Quanto do excesso dos AA2026 é só a duração?

Área simulada interpolada (log) na hora de “Em Resolução” em vez da
extinção (9 fogos com histórico). Valores: área simulada / área
observada, mediana.

| | até à extinção | até à última saída de “Em Curso” | até “Em Resolução” |
|---|---|---|---|
| ICNF, melhor | 8.1 | 2.7 | **2.35** |
| ICNF, produção | 6.9 | 2.5 | **1.8** |
| ANEPC, melhor | 17.0 | 10.1 | 6.4 |
| ANEPC, produção | 18.4 | 5.9 | 3.3 |

**A maior parte do excesso vem de simular o rescaldo.** O SGIF fecha o fogo
muito depois de dominado. Com o fogo parado em “Em Resolução”, o ICNF
fica a ×1.8–2.4 do observado. Esse resto é o que o combate (flancos) e o
abrandamento nas transições têm de explicar. A vantagem do ICNF sobre a
ANEPC mantém-se.

### 4. Não feito

- **Crescimento observado por satélite** (VIIRS) para os AA2026: o FIRMS
  exige uma chave (MAP_KEY, registo gratuito). Fica à espera do
  utilizador.

### Consequências para o plano

1. **Antes de mexer no motor:** em simulações operacionais e de
   validação, parar a propagação no estado “Em Resolução”, que a
   fogos.pt dá em tempo real. Nos AA2026, isso remove ~70 % do excesso.
   No simulador da app, a duração deve ser o horizonte pedido pelo
   utilizador e não a “extinção”.
2. **Noite:** N1 (período de queima) está contraindicado. Pela evidência,
   as noites observadas em PT não são mais lentas, e o simulador até
   fica aquém nas noites secas. N2 (inércia) aceleraria as noites e só
   faz sentido como correção física, não para reduzir área. Fica adiado.
   O excesso está nas transições: um limiar de propagação (N3) ou o
   combate.
3. **Combate (C1):** continua a ser o candidato para o resto (×2). Há
   dados de meios para 47 fogos ≥ 100 ha (calibração) e 9 AA2026 (teste).
4. **Corrigir o ajuste solar noturno** do Simard: é pequeno, mas é um
   erro. Precisa de decisão, porque muda as triagens.

## Fase 1 — abrandamento noturno

Três opções, da mais simples à mais física. Todas ficam opcionais
(parâmetro do `run_simulation_sync`) e o valor por omissão não muda até
haver validação.

| | Opção | Como | Prós | Contras |
|---|---|---|---|---|
| N1 | **Período de queima** (burn period, como no FARSITE/FSPro) | fora de uma janela (ex. 10–21 h locais) a propagação para ou é multiplicada por um fator f_noite | trivial; é prática corrente nos EUA; 1–2 parâmetros calibráveis | empírico; não responde a noites secas (vento de leste, HR baixa) — exatamente as noites em que os grandes fogos de PT correm |
| N2 | **Humidade dos mortos com inércia** (Nelson 2000, como no FARSITE/FlamMap; ou Van Wagner/FFMC horário de Lawson) | estado por classe 1 h/10 h/100 h que evolui hora a hora com T, HR, radiação (ERA5 `shortwave_radiation`) e chuva | físico; noites secas continuam a arder; resolve também o 10 h/100 h “colados” ao 1 h | mais código; o estado é uniforme no domínio (ou por exposição/sombra, se quisermos ir mais longe) |
| N3 | N2 + **limiar de propagação** | vértices com ROS < limiar (ex. 0,5 m/min) ou chama < 0,3 m ficam parados nessa hora | reproduz o “fogo que se deita” à noite em mato/folhosas | limiar a calibrar |

**Recomendação:** N2 primeiro, porque corrige um defeito físico real (o
10 h/100 h sem inércia) e mantém as noites secas a arder. Depois, se a
Fase 0 mostrar que ainda sobra excesso noturno, juntar N3. O N1 fica só
como linha de base na comparação, não como solução.

Onde mexer:
- `weather.py`: nova função `nelson_dead_moisture(serie_horaria, estado0)`
  que devolve 1 h/10 h/100 h por hora, com aquecimento (spin-up) de 3 dias
  antes do alerta (o ERA5 em cache já traz o dia anterior; alargar para 3).
- `perimetros.py` e `simula.py`: `meteo_horaria(..., mortos="simard"|"nelson")`.
- `simulation.py`: só N3 (limiar no `_propagate`); N1 seria um fator no
  passo temporal.

## Fase 2 — combate

O ponto de partida é simples: uma linha de combate é uma barreira que vai
crescendo e que só se constrói onde a chama o permite. As categorias
tácticas do projeto (< 1,2 m manual; 1,2–2,4 m difícil; 2,4–3,4 m
máquinas; > 3,4 m indireto) já dizem onde cada meio pode atuar.

| | Opção | Como | Dados | Comentário |
|---|---|---|---|---|
| C1 | **Contenção por chama** (proposta) | a cada passo, os vértices com chama abaixo do limiar do meio disponível podem ser “contidos” (passam a parados, como FM98). A contenção avança ao longo do perímetro, a partir da cauda (âncora), a uma taxa de construção de linha (m/h) proporcional aos meios no terreno | meios por hora (`occurrence_history`) ou cenário (ex. N operacionais a partir de t+1 h); taxas de produção por tipo de meio (tabelas NWCG/Fried & Fried 1996, a rever com literatura PT) | é o “ataque direto” do FARSITE, simplificado; usa o perímetro por vértices que já existe; flancos e cauda contêm-se primeiro e a cabeça só quando abranda (noite!) — liga naturalmente à Fase 1 |
| C2 | Meios aéreos | descarga = troço de perímetro com ROS reduzida (fator) durante X min; ou contenção temporária à frente | `heli_fight`/`plane_fight` por hora | só depois do C1; efeito curto e difícil de validar |
| C3 | Estatístico | probabilidade de contenção/hora em função da chama, da hora e dos meios, ajustada a dados históricos (estilo FSPro/Finney 2009) | muitos fogos com progressão horária — não temos | fica para quando houver dados |

**Recomendação:** C1 com um único parâmetro livre (a taxa de construção de
linha por operacional) e os meios lidos do histórico da fogos.pt quando
existirem. Quando não existirem, usar um cenário padrão (ataque inicial
com N meios em t+30 min, reforço a t+3 h). Na interface do simulador,
apresentar sempre **dois cenários lado a lado: “sem combate” (pior caso,
como hoje) e “com combate”**. O pior caso continua a ser útil para
decidir.

Onde mexer:
- `simulation.py` `_propagate`: um estado por vértice `contido: bool` que
  é herdado na rediscretização (`_rediscretize`/`_reassign_ros_fi`, do
  mesmo modo que hoje se herda ROS/FI) e um “orçamento” de metros de linha
  por passo. Os vértices contidos não avançam. Partilha código com o
  plano das barreiras, por isso convém fazer os dois juntos.
- Parâmetro `combate: Optional[CenarioCombate]` (dataclass em
  `schemas.py`: série horária de meios + taxas + limiares de chama).
- Snapshots: exportar a fração do perímetro contida, para validar.

## Fase 3 — calibração e validação

- **Separar noite de combate:** calibrar a Fase 1 primeiro nos períodos
  noturnos do PT-FireSprd e nos fogos com poucos meios. Só depois
  calibrar o C1, com a Fase 1 fixa.
- **Treino/teste:** PT-FireSprd 2015–2024 para calibrar; AA2026 (11 fogos)
  e os fogos de 2026 do SGIF só para teste.
- **Métricas:**
  - Sørensen e razão de áreas às 24 h e no fim;
  - curva área(t) contra a curva VIIRS;
  - razão noite/dia;
  - nos AA2026, área final com combate vs observada.
  Repetir o ICNF vs ANEPC com o combate ligado, para ver se a conclusão
  se mantém.
- **Viés de seleção:** fogos ≥ 1000 ha são, por definição, aqueles em que
  o combate falhou durante muito tempo. Calibrar só neles subestima a
  eficácia do combate. Incluir fogos médios (100–1000 ha) do SGIF.

## Riscos

- **Identificabilidade:** com poucos fogos, noite e combate compensam-se
  um ao outro. É por isso que a Fase 0 e a ordem da Fase 3 importam.
- **Dados de meios:** a fogos.pt dá contagens, não posições nem tarefas.
  E só há histórico desde que o worker corre em alto_minho. O C1 vai
  assumir que os meios atuam no perímetro todo a partir da cauda.
- **Taxas de produção:** as tabelas norte-americanas podem não servir
  para mato PT. É o parâmetro a calibrar, com intervalo de plausibilidade
  da literatura.
- **Uso operacional:** um cenário “com combate” pode dar falsa segurança.
  O pior caso tem de continuar visível.

## Decisões pedidas ao utilizador

1. Avançar com a Fase 0 (diagnóstico) antes de decidir N/C?
   (recomendado)
2. Noite: N2 (Nelson, recomendado), N1 (período de queima) ou ambos como
   variantes?
3. Combate: C1 com meios da fogos.pt + cenário padrão, apresentado ao
   lado do “sem combate”?
4. Há acesso a dados de meios mais finos da ANEPC (por exemplo, registos
   de despacho do SADO ou ataque ampliado com horas) para algum dos
   AA2026?

## Resultados da Fase 3 (2026-12-03)

Feito: paragem em "Em Resolução" (API e validações), correção do sol de
Simard à noite (`solar.py`, `weather.py`), combate C1 (`combate.py`,
`simulation.py`, opção "Com combate" na API e na Simulação), focos VIIRS
dos AA2026 (`scripts/combate_noite/viirs.py`). Corridas:
`simula_combate.py` (configuração "melhor", landscape ICNF, 200 m), do
alerta à 1.ª passagem a estado dominado. Relatório:
`validacao_out/combate_noite/relatorio_combate.txt`, figura
`crescimento_teste.png`.

### Calibração — 38 fogos ≥ 100 ha (não AA2026), razão área sim / SGIF

| taxa (m/h/op) | média geom. | mediana | dentro de ×2 | 100–500 ha | ≥ 500 ha | Spearman |
|---|---|---|---|---|---|---|
| 0 (sem combate) | 1.52 | 1.64 | 45% | 1.86 | 0.55 | 0.35 |
| 10 | 0.77 | 0.78 | 45% | 0.83 | 0.12 | 0.51 |
| 20 | 0.45 | 0.43 | 29% | 0.47 | 0.09 | 0.40 |
| 40 | 0.38 | 0.40 | 24% | 0.42 | 0.09 | 0.35 |
| 80 | 0.29 | 0.30 | 21% | 0.31 | 0.09 | 0.36 |

A média geométrica passa por 1 entre 0 e 10 m/h, por volta de **6 m/h por
operacional** (interpolação de log da razão). O script dá NaN porque só
interpola entre taxas > 0.

### Teste — 9 AA2026 contra o perímetro final do ICNF (medianas)

| taxa | razão | precisão | recall | Sørensen |
|---|---|---|---|---|
| 0 | 2.22 | 0.30 | 0.77 | **0.37** |
| 10 | 0.38 | 0.52 | 0.20 | 0.33 |
| 20 | 0.14 | 0.47 | 0.12 | 0.20 |
| 40–80 | 0.10 | 0.68 | 0.08 | 0.15 |

O combate ajuda nos fogos sobreestimados (Arouca, Boticas, Chaves,
Proença: Sørensen sobe) e destrói os maiores (Valpaços, Guarda, Portel,
Moncorvo). No conjunto, o Sørensen não melhora.

### Diagnóstico

- **O C1 tem um viés estrutural pelo tamanho.** Nos fogos < 500 ha, uns 6
  m/h acertam a média. Nos ≥ 500 ha, que já ficam por baixo sem combate
  (0.55), qualquer taxa os esmaga para ~0.1. A média geométrica certa
  esconde erros opostos.
- **O fogo simulado fica cercado de vez.** A fração contida no fim é
  0.93–0.97 a partir dos 20 m/h. Nas curvas, o "com combate" fica plano
  depois das 6–10 h. Os fogos reais (VIIRS) crescem aos saltos à tarde,
  dias seguidos: escapam à linha. No C1 a contenção é permanente e não
  há fuga. Basta a cabeça baixar dos 2.4 m uma vez (à noite) para ser
  fechada.
- Sem combate, nas primeiras horas o simulador segue de perto a curva
  VIIRS em vários fogos (Guarda, Chaves, Boticas, Arouca). O excesso vem
  de crescer sempre ao ritmo da tarde.
- Casos à parte: Vinhais (Em Resolução às 3.5 h, mas o fogo ardeu 2100
  ha; o histórico da fogos.pt é enganador aqui). Em Moncorvo os focos VIIRS
  só aparecem depois de "Em Resolução": há uma reativação, que o
  simulador não retoma.

### Consequências

- **Não se adotou nenhuma taxa calibrada.** `TAXA_OMISSAO_M_H` continua a
  20, como marcador de posição. Os 6 m/h acertam a média mas pioram os
  fogos grandes. O "Com combate" continua opcional e aparece sempre ao lado
  do "sem combate".
- Antes de recalibrar, é preciso mudar a estrutura do C1:
  1. **Falha da linha:** um troço contido falha se a chama ao lado passar
     um limiar (p. ex. > 3.4 m), ou por projeções. Isto deixa os fogos
     grandes escaparem à tarde.
  2. **Linha só nos flancos e na cauda**, enquanto a cabeça estiver acima
     do limiar. Não se fecha a frente.
  3. Só uma fração dos operacionais constrói linha (o resto faz
     rescaldo/proteção). Equivale a baixar a taxa e não resolve o viés.
- A paragem em "Em Resolução" é o que mais melhora sozinho: com ela, o "sem
  combate" fica em ×1.5 de média geométrica na calibração.
