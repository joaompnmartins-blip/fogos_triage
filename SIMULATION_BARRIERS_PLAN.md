# Plano: barreiras (linhas não combustíveis) nas simulações

**Nota: plano apenas — nada implementado até ser pedido explicitamente.**

Objectivo: importar (ou desenhar) linhas não combustíveis antes de correr
uma simulação, para representar acções de combate — faixas de gestão de
combustível, contra-fogos, estradas, linhas de água, aceiros.

---

## O que já existe e pode ser reaproveitado

**1. O mecanismo de paragem já está lá.** `_propagate` já congela
qualquer vértice que caia em combustível nulo
(`src/fogos_triage/simulation.py`):

```python
fm = fuel_models.get(normalize_fuel_model_num(fuel_num))
if fm is None or fm.is_empty:
    new_verts.append((x_cur, y_cur, 0.0, 0.0))   # vértice pára
    continue
```

Uma barreira não precisa de lógica de propagação nova — precisa apenas
que aquelas células passem a ler **FM98**.

**2. Há um único ponto de integração.** `LandscapeReader.read_window()`
é o sítio por onde os três consumidores lêem o combustível:

- a cache de terreno da propagação (`_refresh_terrain_cache`),
- a grelha de cor (`_build_ros_grid`),
- as setas de propagação (`_build_direction_arrows`).

Rasterizar a barreira para a banda de combustível **aí** faz com que
funcione nos três de uma vez — o fogo pára, a grelha mostra não
combustível e as setas desaparecem ao longo da linha — sem código
específico de barreiras em nenhum deles.

**3. As dependências já estão instaladas:** `shapely` (`LineString`,
`Polygon`, `STRtree`, `make_valid`) e `rasterio.features.rasterize`.

**4. Não é preciso migração de base de dados:** tanto `simulation_jobs`
(migração 001) como `free_simulation_jobs` (migração 004) já têm
`parameters_json JSONB`, onde o payload do pedido é guardado inteiro.

---

## A armadilha real: barreiras finas são saltadas

O terreno é amostrado **no ponto actual do vértice**, não ao longo do
seu percurso. Uma barreira mais fina do que o avanço de um passo é
simplesmente transposta, sem que nenhuma amostra caia lá dentro.

Do código do timestep dinâmico:

```python
dt = max(min(distance_resolution_m / max_ros, ...), MIN_TIMESTEP_MIN)   # MIN = 0.5 min
```

| ROS | passo | avanço por passo |
|---|---|---|
| ≤ 20 m/min | limitado por `distance_resolution_m` | **10 m** (resolução nativa) |
| > 20 m/min | limitado pelo piso de 0,5 min | **ROS × 0,5** |

Ou seja, um fogo em FM231 curado a 30 m/min avança **15 m por passo** e
atravessaria um aceiro de 10 m sem nunca lá tocar.

**Largura mínima segura = `max(distance_resolution_m, ros_max × 0,5)`.**

Mitigação (fazer as duas):
- impor uma largura mínima ao construir o buffer;
- avisar quando a largura pedida for inferior à que o ROS simulado exige
  (o ROS máximo só se conhece durante a corrida — o aviso pode sair no
  `meta` do resultado, junto de `weather_source`/`fuel_moisture_source`).

*Alternativa exacta, se algum dia for preciso:* testar a intersecção do
segmento `[posição anterior → nova posição]` contra uma STRtree das
barreiras e travar o vértice no ponto de cruzamento. Não tem fugas seja
qual for a largura, mas custa uma consulta geométrica por vértice e por
passo, e não cobre sozinha a grelha nem as setas. Não vale a pena
enquanto a largura mínima resolver.

---

## Plano

### 1. Contrato da API
`barriers` em `FreeSimulationRequest` e `SimulationRequest`:
geometrias GeoJSON (`LineString`, `MultiLineString`, `Polygon`,
`MultiPolygon`) mais `width_m` por barreira. Guardado em
`parameters_json` — sem migração.

### 2. Validação
Reutilizar as guardas de importação já existentes (commit `9ceeed0`):
membro `crs` diferente de 4326, coordenadas fora do intervalo lon/lat, e
cobertura contra a extensão do raster. Mais duas específicas:
- **ignição dentro de uma barreira** → erro explícito; sem isto a
  simulação não produz perímetros e rebenta com o genérico
  "Simulação não produziu perímetros válidos";
- largura abaixo do mínimo → elevar ao mínimo e registar no `meta`.

### 3. Geometria
Buffer de `width_m / 2`, rasterizado para 98 na banda de combustível
dentro de `read_window()`, na grelha e no transform dessa janela. Custo
desprezável (poucas geometrias por janela).

### 4. Frontend
- Importar ficheiro pelo caminho de importação já existente (a dica de
  requisitos e as guardas de EPSG já lá estão);
- ou desenhar no mapa — o `TerraDrawLineStringMode` já está configurado
  no Simulador Livre;
- camada própria no mapa, visualmente distinta da ignição e dos
  perímetros;
- campo de largura, com o mínimo aplicado.

### 5. Verificação
1. Barreira atravessada à direcção de propagação → o perímetro pára nela.
2. **Barreira com abertura** → o fogo passa pela abertura e contorna.
   É este o teste que prova que a barreira é uma restrição geométrica
   real e não uma paragem global.
3. Barreira estreita + fogo rápido (FM231 curado, ~30 m/min) →
   reproduzir a fuga; depois confirmar que a largura mínima a elimina.
4. Grelha e setas mostram não combustível ao longo da linha (é o efeito
   de integrar em `read_window`, e serve de prova de que integrou).
5. Ignição dentro de uma barreira → mensagem clara.
6. `npm run build` + `test_api_integration.py` sem regressões.

---

## O aviso que mais importa

Este modelo **não tem projecção de faúlhas (spotting) nem modelo de
falha de barreira**. Uma barreira aqui é uma paragem **absoluta**: o
fogo nunca a atravessa. Linhas de contenção reais falham com frequência,
por spotting e por transposição.

Para uma ferramenta que a ANEPC e os bombeiros usam para decidir onde
empenhar meios, um mapa que diz "o fogo pára aqui" é uma afirmação
perigosa de se fazer em silêncio. Seja qual for o nome na interface,
deve ler-se como **linha de contenção ideal / melhor caso**, não como
previsão. Vale a pena decidir essa formulação à partida, e não
acrescentá-la depois.

---

## Fora de âmbito

- Spotting / projecção de faúlhas — é o que tornaria as barreiras
  realistas, e é um modelo à parte, muito maior.
- Eficácia parcial da barreira (probabilidade de transposição em função
  da intensidade da frente) — depende do ponto anterior.
- Barreiras com validade temporal (linha construída à hora *t*) — faz
  sentido depois de as setas e a grelha serem por hora
  (ver [[SIMULATION_HOURLY_GRID_PLAN.md]]), não antes.
