# Simulador: hora/data de início da simulação + overlay de modelos de combustível (tiles)

**Nota: plano apenas — não implementado ainda.**

## Contexto

Dois pedidos independentes:

1. Escolher a data/hora de início da simulação — incluindo passado
   arbitrário (não só a janela de previsão Open-Meteo actual).
2. Ver os modelos de combustível do landscape file como um overlay no
   mapa — servido como **tiles raster reais** (não a grelha GeoJSON já
   usada para ROS/FLI/Chama), disponível tanto no Mapa nacional como no
   Simulador.

---

## Parte A — Data/hora de início

### Como encaixa na arquitectura actual

`fetch_open_meteo()` (`src/fogos_triage/weather.py:41-116`) hoje só
sabe pedir "a partir de agora" (`now = datetime.now()`, filtra
`if t < now: continue`). Confirmado via documentação Open-Meteo:

- **API de previsão** (`api.open-meteo.com/v1/forecast`, já usada):
  `forecast_days` até 16, e aceita também `past_days` até 92 — cobre
  "no futuro" e "há poucos meses" sem mudar de serviço.
- **API histórica** (`archive-api.open-meteo.com/v1/archive`,
  ERA5, dados desde 1940): parâmetros `start_date`/`end_date`
  (yyyy-mm-dd) em vez de `forecast_days`/`past_days`, mas as mesmas
  variáveis horárias (`temperature_2m`, `wind_speed_10m`,
  `wind_gusts_10m`, `wind_direction_10m`, `relative_humidity_2m`,
  `precipitation`, `cloud_cover`) — sem chave, tier gratuito.
  **Aviso a incluir na UI**: dados de ERA5 são reanálise, não previsão
  operacional — resolução espacial mais grosseira (grelha ERA5 ~9-31km)
  do que o modelo de previsão usado para datas recentes/futuras; vento
  histórico é menos preciso localmente do que o vento de poucos dias.

### Desenho

**`src/fogos_triage/weather.py`**:
- `fetch_open_meteo()` ganha `start_time: Optional[datetime] = None`
  (default `None` = comportamento actual, "agora"). Quando dado: usa
  `start_time` em vez de `now` no filtro; se `start_time` for no
  passado, calcula `past_days` a partir da diferença
  (`(datetime.now() - start_time).days + 1`, capado a 92) e acrescenta
  aos `params`.
- Nova `fetch_open_meteo_archive(latitude, longitude, start_time,
  hours_ahead)` — mesma forma de devolução (`list[WeatherConditions]`),
  pede ao endpoint `/v1/archive` com `start_date`/`end_date` a cobrir
  a janela necessária, mesmo filtro/corte de `hours_ahead` linhas a
  partir de `start_time`.
- Nova `fetch_weather_for_start_time(lat, lon, start_time, hours_ahead)`
  — dispatcher único: `start_time is None` ou dentro de 92 dias do
  presente → `fetch_open_meteo` (previsão); mais antigo →
  `fetch_open_meteo_archive`. Os três chamadores (worker, routes_meta,
  routes_freesim) passam a usar este dispatcher em vez de
  `fetch_open_meteo` directamente, só quando `start_time` é dado —
  comportamento por omissão (`start_time=None`) idêntico ao actual.

**`services/api/schemas.py`**: `SimulationRequest`/
`FreeSimulationRequest` ganham `start_time: Optional[datetime] = None`.

**`routes_meta.py`/`routes_freesim.py`**: se `start_time` dado, usar
`fetch_weather_for_start_time` em vez de `fetch_open_meteo`; se
`weather_stream_text` TAMBÉM estiver presente, `start_time` é ignorado
com aviso em log (mesmo padrão já usado para `use_gusts` +
`weather_stream_text` — o ficheiro já tem a sua própria linha do
tempo). `result["meta"]["start_time"]` ecoa o valor efectivamente
usado (ou `null` = "agora"), mesmo padrão de transparência de
`weather_source`/`fuel_moisture_source`.

**Frontend** (`SimulacaoView.jsx`, `SimuladorLivreView.jsx`): novo
`<input type="datetime-local">` junto a `DurationSelect` ("INÍCIO DA
SIMULAÇÃO", vazio = agora), desactivado quando há Weather Stream
carregado (mesmo padrão de `useGusts`). `api.js`: `postSimulate`/
`postFreeSimulate` passam `start_time` (ISO ou `null`). Rodapé mostra
`result.meta.start_time` quando não for "agora".

---

## Parte B — Overlay de modelos de combustível (tiles)

### Situação actual do ficheiro

Confirmado directamente (`rasterio`, ficheiro nacional
`data/landscape_pt/Landscape_PT_2026_cog.tif`, 3.57 GB, EPSG:3763,
57648×28131 px, banda "Fuel Model" já identificada por
`BAND_NAME_MAP`): é internamente tiled (blocos 256×256) mas **não tem
overviews construídas** (`ds.overviews(1) == []`). Sem overviews, ler
tiles de zoom baixo (vista nacional) funciona mas é mais lento — GDAL
consegue fazer leitura decimada sem overviews, só não é óptimo.
Recomendação a incluir no plano de operação (fora do código): correr
`gdaladdo -r nearest Landscape_PT_2026_cog.tif 2 4 8 16 32 64` antes de
pôr o overlay em produção — o código funciona sem isto, só mais devagar
em zoom baixo.

### Novo endpoint de tiles

**`GET /tiles/fuel-model/{z}/{x}/{y}.png`** — novo router
`services/api/routes_tiles.py`:

1. Matemática XYZ→bbox Web Mercator padrão (fórmula directa, sem
   dependência nova).
2. `LandscapeReader` já existente lê a banda `fuel_model` (reusa
   `read_window`, mas com reprojecção: `rasterio.warp.reproject` do
   CRS nativo do landscape file (EPSG:3763) para EPSG:3857 no grid
   256×256 do tile). **Crítico**: `resampling=Resampling.nearest`
   obrigatório — é dado categórico (número de modelo), qualquer
   interpolação (bilinear/cubic, o default em muitas libs) geraria
   números de modelo inventados/sem sentido nas fronteiras.
3. `fuel_model_num → RGBA` via nova tabela `src/fogos_triage/
   fuel_model_colors.py` (mesmo padrão "fonte única de verdade" de
   `severity.py`/`fuel_moisture_scenarios.py`) — paleta categórica
   para os ~19 modelos PT (`fuel_models_pt.csv`: FM211-FM237 + FM255,
   FM98=não combustível/nodata → transparente). Cores a validar com a
   skill `dataviz` (mesmo processo já usado para `SEVERITY_COLOR`).
4. Codificar PNG **via `rasterio.io.MemoryFile`** (driver PNG do GDAL,
   já é dependência existente) — evita acrescentar Pillow como
   dependência nova só para isto.
5. Cache em disco (`{landscape_dir}/tile_cache/fuel-model/{z}/{x}/{y}.png`,
   mesmo volume persistente já montado para o landscape file) —
   serve directamente em cache hit, sem reprocessar. Mais simples e
   mais robusto a reinícios do que cache em memória; Redis (já
   provisionado mas "ainda não usado" per CLAUDE.md) fica como opção
   futura se o disco não chegar, não necessário agora.
6. `min_zoom`/`max_zoom` (ex. 8-16) — fora deste intervalo devolve 404
   ou tile transparente, evita pedidos de leitura de janelas gigantes
   a zoom muito baixo.

**`GET /fuel-models`** (já existe) continua a servir o catálogo
code/nome — reusado tal e qual para a legenda, sem endpoint novo.

### Frontend — 3 sítios

Novo helper partilhado (`frontend/src/basemaps.js` ou
`SimulationMapLayers.js`): `FUEL_MODEL_TILE_SOURCE` — `{type:
'raster', tiles: ['{API_BASE}/tiles/fuel-model/{z}/{x}/{y}.png'],
tileSize: 256}` — mesma forma de `SATELLITE_STYLE`/`TOPO_STYLE`.

- **`MapView.jsx`**: novo toggle "Modelos de Combustível" junto ao
  painel `map-basemap-btns` — overlay independente do basemap
  escolhido (soma-se por cima, não substitui OSM/SAT/Topo), com
  opacidade e nova legenda (~19 entradas, painel maior/scrollable —
  componente novo `FuelModelLegend`, distinto do `<Legend>` compacto
  de 4 stops já usado para ROS/FLI/Chama).
- **`SimulacaoView.jsx`/`SimuladorLivreView.jsx`**: mesmo toggle,
  independente de `result` (não precisa de simulação corrida — é dado
  do terreno, não da simulação) — pode coexistir com a grelha ROS/FLI/
  Chama por cima (esta última mantém-se por cima na ordem de camadas).
- Lifecycle da source/layer: **adicionar uma vez, alternar
  visibilidade** (`setLayoutProperty`), mesmo padrão já estabelecido em
  `initSimulationLayers`/`updateSimulationLayerStyle` — não misturar
  com o padrão antigo de destruir/reconstruir.

## Ficheiros principais

**Parte A**: `src/fogos_triage/weather.py` (`fetch_open_meteo`
+start_time, `fetch_open_meteo_archive`, `fetch_weather_for_start_time`
novos); `services/api/schemas.py`, `routes_meta.py`, `routes_freesim.py`;
`frontend/src/views/SimulacaoView.jsx`, `SimuladorLivreView.jsx`,
`frontend/src/api.js`.

**Parte B**: novo `src/fogos_triage/fuel_model_colors.py`; novo
`services/api/routes_tiles.py` (registar no app principal); novo
helper em `frontend/src/basemaps.js`; `frontend/src/views/MapView.jsx`,
`SimulacaoView.jsx`, `SimuladorLivreView.jsx`; novo componente
`FuelModelLegend`.

## Verificação

**Parte A**:
1. `start_time` no futuro (dentro de 16 dias) — confirmar
   `fetch_open_meteo` com `start_time` dá a janela horária certa.
2. `start_time` há 30 dias — confirmar `past_days` calculado e
   incluído, dados devolvidos cobrem a data pedida.
3. `start_time` há 2 anos — confirmar dispatcher escolhe
   `fetch_open_meteo_archive`, chamada real a `archive-api.open-meteo.com`
   devolve dados, conversão para `WeatherConditions` idêntica ao
   caminho de previsão.
4. `start_time` + `weather_stream_text` em simultâneo — confirmar
   `start_time` é ignorado (log), stream usado normalmente.
5. Sem `start_time` (omitido) — confirmar output idêntico ao actual
   (regressão).

**Parte B**:
1. Gerar um tile real (zoom médio, ex. 12) sobre a área do Alto Minho
   — confirmar PNG válido, cores correspondem à tabela, nodata
   transparente.
2. Confirmar `resampling=nearest` — comparar um tile com bilinear vs
   nearest, valores de fuel_model_num nunca "inventados" (só os
   presentes no catálogo).
3. Tile fora da cobertura do landscape file — transparente, sem erro.
4. Cache em disco — segundo pedido do mesmo tile não volta a ler o
   raster (medir tempo).
5. Playwright: activar o toggle nas 3 vistas, confirmar tiles carregam
   (pedidos de rede `200`), legenda mostra as cores/nomes certos,
   toggle liga/desliga sem reconstruir outras camadas (mesmo tipo de
   verificação já feito para `initSimulationLayers`/
   `updateSimulationLayerStyle`).
6. `npm run build` + `test_api_integration.py` — sem regressões.

## Fora de âmbito (não implementar agora)

- Construir as overviews do COG (`gdaladdo`) — passo de operação/dados,
  não de código; o endpoint funciona sem isto, só mais lento a zoom
  baixo.
- Cache de tiles em Redis — disco chega para já; Redis fica como
  optimização futura se necessário.
- Editar o `start_time` depois de a simulação começar a correr (job já
  criado) — o valor é fixado no pedido inicial, como `duration_h` hoje.
