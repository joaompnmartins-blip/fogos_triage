# Plano: grelha ROS/FLI/Chama por hora

**Nota: plano apenas — nada implementado até ser pedido explicitamente.**

**Substituído (2026-12-07)** pela grelha à hora de chegada (F1,
`grelha_chegada.py`): cada célula tem o comportamento da hora em que ardeu
e calcula-se só onde arde.

Sequência do trabalho das setas de propagação (commit `7fba95f`), que
passaram a ser calculadas por instantâneo com a meteo de cada hora. A
grelha de cor ROS/FLI/Chama ficou por converter e continua a ser o único
sítio onde a meteo da hora 0 é apresentada como se valesse para a
simulação inteira.

---

## O problema

`_build_ros_grid()` é chamada uma só vez, com `wx0 = weather_hourly[0]`
(`simulation.py`, ~linha 1044), e o resultado é recortado ao perímetro
**final**. Os perímetros, esses, são propagados com a meteo horária.

Ou seja, numa simulação de 6h com o vento a rodar, a grelha mostra o
comportamento potencial do fogo **sob as condições da primeira hora**,
pintado sobre toda a área que ardeu até ao fim. Não há nada na interface
a dizer isso — a legenda diz só "ROS M/MIN".

É exactamente a mesma crítica que motivou a alteração das setas.

---

## Medições (motor real, raster nacional, ignição no Alto Minho, 6h)

Simulação com o vento a rodar 45°/hora, `duration_h=6`:

| | valor |
|---|---|
| Instantâneos gerados | 4 (1h, 2h, 3h, 6h) |
| Células calculadas por `_build_ros_grid` | **499 849** |
| Células que sobrevivem ao recorte ao perímetro | **10 974** (2,2 %) |
| Tempo de `_build_ros_grid` (uma hora) | **17,1 s** |
| Tempo total da simulação | 133,3 s |
| `pixel_grid` em JSON | **3,8 MB** |
| `result_json` completo | 4,1 MB |
| Setas (para comparação) | 0,04 MB, 234 feições |

Divisão do peso de cada célula em JSON (313 bytes):

| parte | bytes | % |
|---|---|---|
| geometria (polígono de 5 vértices, floats em precisão total) | 208 | 66 % |
| valores (`ros_m_min`, `fi_kw_m`, `flame_m`) | 56 | 18 % |
| restante (chaves, `"type"`, etc.) | 49 | 16 % |

### Duas conclusões que decidem o desenho

1. **97,8 % do cálculo actual é deitado fora.** A grelha é construída
   sobre o bbox inteiro (500 k células, o tecto `MAX_GRID_CELLS`) e só
   depois recortada ao perímetro (10 974). Calcular apenas dentro do
   perímetro é ~45× menos trabalho — e isso sozinho tornaria a versão
   horária **mais barata do que a versão actual de uma só hora**.

2. **O peso está na geometria, não nos valores.** Repetir a grelha por
   hora à bruta multiplica tudo; partilhar a geometria e repetir só os
   três números por célula multiplica 18 %:

   | instantâneos | ingénuo | geometria partilhada |
   |---|---|---|
   | 4 | 13,8 MB | **5,3 MB** |
   | 8 | 27,7 MB | **7,8 MB** |

   Relevante porque o `result_json` é uma coluna JSONB no Postgres e vai
   inteiro para o browser em cada consulta do job.

---

## Duas leituras possíveis de "por hora"

Vale a pena separá-las antes de escolher, porque respondem a perguntas
diferentes e têm custos muito diferentes.

### A. Grelha de potencial, por instantâneo *(o que foi pedido)*
Um campo por hora: "se o fogo estivesse aqui **nesta hora**, com a meteo
desta hora, qual seria o ROS/FLI/chama". Recortado ao perímetro dessa
hora, alternado com o selector de perímetros — exactamente o modelo já
usado nas setas, com a mesma coerência entre as duas camadas.

### B. Grelha à hora de chegada *(alternativa a considerar)*
Um único campo, em que cada célula usa a meteo **da hora em que a frente
lá chegou**. É o que o FARSITE produz de facto nos seus rasters de saída
(ROS/FLI no instante de chegada), e responde a "o que aconteceu naquele
ponto", não a "o que aconteceria se".

Não multiplica nada: um valor por célula, `result_json` na ordem de
grandeza actual, sem selector novo. Precisa que a propagação registe o
tempo de chegada por célula — informação que o `_propagate` tem enquanto
corre, mas hoje deita fora.

**Não são exclusivas.** B é o produto mais fiel; A é o mais útil para
"e se o vento rodar às 15h". Se ambas forem desejadas, A é o passo maior
e B pode assentar sobre a mesma infra-estrutura de tempos de chegada.

---

## Plano para A (a opção pedida)

### 1. Calcular só dentro do perímetro — pré-requisito, não optimização
Passar `_build_ros_grid` a receber o polígono e a gerar/avaliar apenas as
células que caem lá dentro (teste de contenção antes do Rothermel, ou
gerar a grelha a partir do bounding box do perímetro e filtrar). Sem
isto, cada hora custa 17 s; com isto, ~0,4 s.

Melhora a versão actual de uma só hora **mesmo que nada mais avance.**

### 2. Um campo por instantâneo, com `t_h`
`_build_ros_grid(reader, fuel_models, steps, ...)` com
`steps = [(t_h, meteo dessa hora, perímetro dessa hora)]`, mesmo índice
horário que a propagação usa (`weather_hourly[min(int(t), len-1)]`) —
tal como ficou em `_build_direction_arrows`. O terreno lê-se **uma vez**,
fora do ciclo (não depende do tempo, e é a leitura do raster que domina).

### 3. Separar geometria de valores no payload
Em vez de N FeatureCollections completas:

```jsonc
"pixel_grid": {                  // geometria, uma vez
  "type": "FeatureCollection",
  "features": [ { "geometry": …, "properties": { "i": 0 } }, … ]
},
"pixel_values_by_hour": {        // valores por hora, indexados por "i"
  "1": { "ros_m_min": [...], "fi_kw_m": [...], "flame_m": [...] },
  "3": { … }
}
```

Reduz 13,8 MB → 5,3 MB (4 instantâneos). No frontend, mudar de hora é
reescrever as propriedades da source com `setData`. Fica mais caro do que
o `setFilter` das setas, mas ainda longe de reconstruir camadas.

*Alternativa mais simples:* uma só FeatureCollection com `t_h` por
feição e `setFilter`, igual às setas — mas paga os 13,8 MB.

### 4. Interface
Sem controlo novo: a hora segue o selector de perímetros, como as setas
(`arrowsHour()` em `SimulationMapLayers.js` já faz exactamente isso e
pode ser reutilizada). A legenda passa a dizer a hora — `ROS M/MIN
(t=3h)` — que é o que fecha o problema de fundo.

### 5. Compatibilidade com resultados guardados
Resultados anteriores não têm valores por hora. Mesmo padrão já usado nas
setas: se a estrutura nova não existir, usar a `pixel_grid` como está,
sem filtro. Não requer migração da base de dados.

---

## Verificação

1. Motor real, vento a rodar 45°/hora: confirmar que a classe de cor de
   uma mesma célula muda entre horas de forma coerente com o vento dessa
   hora (o equivalente ao teste de média circular usado nas setas).
2. Confirmar que o nº de células por hora cresce com o perímetro.
3. Medir de novo tempo e `result_json` — o objectivo é ficar **abaixo**
   dos 133 s / 4,1 MB actuais, apesar de N vezes mais informação, graças
   ao ponto 1.
4. Frontend: trocar de hora não reconstrói sources; grelha e setas têm de
   mostrar sempre a **mesma** hora (é o ponto todo do exercício).
5. Resultado guardado antes da alteração continua a desenhar-se.
6. `npm run build` + `test_api_integration.py` sem regressões.

---

## Fora de âmbito

- Alterar limiares ou cores: são a classificação oficial
  (`data/limiares_outputs_farsite.txt`), já aplicada.
- `MAX_GRID_CELLS` e a resolução adaptativa: com o cálculo restrito ao
  perímetro, o tecto deixa de ser o que limita, mas mexer nele é
  discussão à parte.
- Tiles raster para a grelha (como o overlay de combustível): resolveria
  o payload de vez, mas é uma mudança de arquitectura muito maior do que
  o problema justifica neste momento.
