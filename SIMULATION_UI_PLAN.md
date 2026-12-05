# Plano: layout das vistas de simulação (Simulador Livre + Simulação)

**Nota: plano apenas — nada implementado até ser pedido explicitamente.**

Motivado por dois problemas reportados: a legenda dos modelos de
combustível "desmorona por cima de tudo" e a tabela de resultados em
baixo "rouba muito espaço".

Aplica-se às duas vistas, que partilham a mesma estrutura duplicada:
`frontend/src/views/SimuladorLivreView.jsx` e `SimulacaoView.jsx`.

---

## Diagnóstico (medido, não estimado)

Medições a **1366×768** (o tamanho de ecrã do utilizador), no pior caso
realista: simulação com resultado **e** overlay de combustível ligado
acima do zoom 10.

| | valor |
|---|---|
| Altura do mapa | **414 px** (y=116 … 530) |
| Painel inferior (controlos + tabela) | **276 px = 36 % do ecrã** |
| Coluna direita de painéis | **9 painéis**, termina em **y=753** |
| → transbordo para fora do mapa | **223 px**, por cima da tabela |
| Legenda de combustível, sozinha | **260 px = 63 % da altura do mapa** |

Composição da pilha da direita (pior caso):

```
 33px  OSM / SAT / TOPO
 24px  MODELOS DE COMBUSTÍVEL (checkbox)
 26px  TRANSP            <- transparência do overlay de combustível
260px  legenda de combustível (22 entradas)   <- e ainda assim cortada
 32px  ROS / FLI / Chama
 26px  TRANSP            <- transparência da grelha da simulação (!)
 24px  SETAS DE PROPAGAÇÃO
109px  legenda ROS/FLI/Chama
 46px  PERÍMETROS
```

Cerca de **135 px** desse total são só "chrome" — padding, bordas e os
`gap: 6` entre nove painéis separados — não conteúdo.

**Efeitos colaterais confirmados**, além do aspecto:
- A pilha **tapa os botões de zoom do mapa** (o Playwright não conseguiu
  clicar neles: `map-overlay-panel intercepts pointer events`).
- A coluna "Chama máx" da tabela de resultados fica escondida por trás
  dos painéis.
- A legenda de combustível fica cortada a meio (nunca se chega a ver o
  grupo *Herbáceas / Matos*).

Causas estruturais no código:
- A coluna direita (`position:absolute; top:10; right:10; flex-column`)
  **não tem limite de altura nem scroll** — cresce indefinidamente para
  fora do mapa.
- O painel inferior é `flex: '0 0 40%'` fixo, independentemente de haver
  ou não resultado para mostrar.

---

## Plano

### 1. Conter a coluna (é o bug — fazer primeiro)
`maxHeight: 100%` + `overflowY: auto` no contentor da coluna direita.
Uma linha; torna o transbordo estruturalmente impossível, seja qual for
o conteúdo. Tudo o resto passa a ser refinamento, não controlo de danos.

### 2. Fundir os 9 painéis num só, com secções
Um único `map-overlay-panel` com separadores finos em vez de nove caixas
com borda própria. Recupera ~100 px sem perder nenhuma funcionalidade.

### 3. Legendas colapsáveis; combustível colapsada por omissão
A lista de 22 modelos é uma **tabela de referência** — consulta-se, não
se olha para ela em permanência. Cabeçalho clicável para abrir/fechar.
Só isto tira 260 px do estado por omissão.

### 4. Desambiguar os dois `TRANSP`
Há dois sliders com rótulo idêntico a controlar coisas diferentes
(overlay de combustível vs. grelha da simulação). Cada um deve ficar
dentro da sua secção, com rótulo próprio.

### 5. Devolver espaço ao mapa (painel inferior)
Recomendado: mapa `flex: 1`, painel inferior `flex: 0 0 auto` com
**pega de redimensionamento** e a altura escolhida guardada em
`localStorage`. Antes de correr, ocupa ~110 px (só os controlos); depois,
fica ao critério do utilizador.

Alternativas, se se preferir menos maquinaria:
- *Mais simples:* manter a altura fixa mas colapsar a tabela atrás de um
  toggle, deixando visível uma linha-resumo (área, ROS/FLI/chama máx).
- *Mínimo:* trocar o 60/40 fixo por altura ajustada ao conteúdo enquanto
  não houver resultado.

### 6. Extrair o layout partilhado
`SimulacaoView` e `SimuladorLivreView` têm esta estrutura duplicada
(mesmo 60/40, mesma coluna). Extrair a coluna de painéis para um
componente comum, para estas correcções valerem nas duas vistas e não
voltarem a divergir.

**Ordem sugerida: 1 → 3 → 5** dá ~90 % do benefício (sem transbordo,
mapa bastante mais alto no estado por omissão). 2, 4 e 6 são arrumação.

---

## Decisão em aberto

No ponto 5: **pega de redimensionamento** (mais útil, mais código e
estado a persistir) *vs.* **tabela colapsável** (mais simples, menos
flexível). A escolher antes de implementar.

---

## Verificação

Repetir a medição que produziu o diagnóstico, a 1366×768, no mesmo pior
caso (resultado + overlay ligado + zoom ≥ 10):
1. Nenhum painel da coluna direita ultrapassa o limite inferior do mapa.
2. Os botões de zoom do mapa são clicáveis (hit-test devolve o botão,
   não um `map-overlay-panel`).
3. A tabela de resultados não fica tapada — coluna "Chama máx" visível.
4. Altura do mapa no estado por omissão (sem resultado) claramente maior
   do que os 414 px actuais.
5. Repetir nas duas vistas, e nos temas claro e escuro.

Os scripts de medição usados estão em `probe_layout.js` /
`probe_layout2.js` (scratchpad da sessão); medem via `getBoundingClientRect`
e `elementFromPoint`, e podem ser refeitos.

---

## Fora de âmbito

- Rever a paleta/limiares dos outputs ou dos modelos de combustível — são
  cartografia oficial, já aplicada (ver `data/limiares_outputs_farsite.txt`
  e `data/modelos_combustivel_PT_cores.csv`).
- Mexer no `MapView` (Mapa nacional): tem outro layout, com o painel de
  informação à esquerda, e não sofre deste problema.
