import { useState, useEffect, useRef } from 'react'
import { useParams, Link } from 'react-router-dom'
import maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { fetchFireDetail, postSimulate, getSimulationJob, fetchFuelModelAt } from '../api'
import { fmt, fmtDateTime, isoParaLisboaLocal, FUEL_MOISTURE_SCENARIO_LABEL } from '../constants'
import {
  msToKmh,
  initSimulationLayers, updateSimulationLayerStyle, hasArrivalGrid, fitToResult,
  downloadGeoJSON, perimetersToFeatureCollection,
} from '../components/SimulationMapLayers'
import { ResultsTable, PeriodsTable, WeakWindWarning, DurationSelect, FuelMoistureScenarioSelect, FileTextInput } from '../components/SimulationPanels'
import { SimulationOverlayControls } from '../components/SimulationOverlayControls'
import { useResizableBottomPanel, ResizeHandle } from '../components/useResizableBottomPanel'
import {
  basemapStyle, addFuelModelLayer, setFuelModelLayerVisible, setFuelModelLayerOpacity,
  FUEL_MODELS,
} from '../basemaps'

// Distância de grande círculo (m) entre dois [lat, lon].
function distanciaM([lat1, lon1], [lat2, lon2]) {
  const r = 6371008.8, rad = Math.PI / 180
  const dp = (lat2 - lat1) * rad, dl = (lon2 - lon1) * rad
  const a = Math.sin(dp / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dl / 2) ** 2
  return 2 * r * Math.asin(Math.min(1, Math.sqrt(a)))
}

function fmtDistancia(m) {
  return m < 1000 ? `${fmt(m, 0)} m` : `${fmt(m / 1000, 1)} km`
}

// Acima disto avisa-se: provavelmente não é o mesmo fogo (PORTUGAL_PLAN F2).
const AVISO_DESVIO_IGNICAO_M = 5000

export default function SimulacaoView({ apiKey, theme }) {
  const { fireId } = useParams()
  const mapRef = useRef(null)
  const containerRef = useRef(null)
  const setupLayersFnRef = useRef(null)  // reposição pós-style.load, ver abaixo

  const [fire, setFire] = useState(null)
  const [basemap, setBasemap] = useState('osm')
  const [layer, setLayer] = useState('ros')
  // Esquema das classes de extinção e hora do seletor (null = fim).
  const [esquema, setEsquema] = useState('alexander')
  const [hora, setHora] = useState(null)
  // Seletor por período (true) ou acumulado (false); ver SimulationOverlayControls.
  const [periodo, setPeriodo] = useState(true)
  const [opacity, setOpacity] = useState(0.75)
  const [durationH, setDurationH] = useState(3)
  const [startTime, setStartTime] = useState('')
  const [useGusts, setUseGusts] = useState(true) // omissão desde 2026-12-07 (validação PT-FireSprd)
  const [useWindninja, setUseWindninja] = useState(false)
  const [fuelMoistureScenario, setFuelMoistureScenario] = useState(null)
  const [weatherStreamText, setWeatherStreamText] = useState(null)
  const [weatherStreamFilename, setWeatherStreamFilename] = useState(null)
  const [fuelMoistureTableText, setFuelMoistureTableText] = useState(null)
  const [fuelMoistureTableFilename, setFuelMoistureTableFilename] = useState(null)
  const [jobStatus, setJobStatus] = useState(null)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [visiblePerimeters, setVisiblePerimeters] = useState(new Set())
  // Ignição editada no mapa ([lat, lon]); null = coordenada da ocorrência.
  const [ignition, setIgnition] = useState(null)
  // Modelo de combustível sob o marcador (GET /tiles/fuel-model/point).
  const [ignitionFuel, setIgnitionFuel] = useState(null)
  const ignitionMarkerRef = useRef(null)
  const occurrenceMarkerRef = useRef(null)
  const isRunningRef = useRef(false)
  const [showArrows, setShowArrows] = useState(true)
  const [showFuelModel, setShowFuelModel] = useState(false)
  const [fuelModelOpacity, setFuelModelOpacity] = useState(0.7)
  // Zoom actual do mapa — só para saber se o overlay de combustível
  // tem tiles a este nível (ver FUEL_MODEL_MIN_ZOOM em basemaps.js).
  const [mapZoom, setMapZoom] = useState(0)
  const showFuelModelRef = useRef(false)
  const fuelModelOpacityRef = useRef(0.7)
  const pollRef = useRef(null)
  // `containerRef` já é o div do mapa nesta vista — o do hook (que mede a
  // altura total disponível) fica como rootRef.
  const { containerRef: rootRef, panelStyle, onPointerDown, reset } =
    useResizableBottomPanel('ft_simulacao_bottom_h')

  useEffect(() => {
    fetchFireDetail(apiKey, fireId)
      .then(f => {
        setFire(f)
        // Por omissão, a simulação começa à hora de início da fogos.pt.
        setStartTime(isoParaLisboaLocal(f.started_at))
      })
      .catch(e => setError(e.message))
  }, [apiKey, fireId])

  // Repõe o que um estilo novo destrói (overlay de combustível + camadas da
  // simulação). Guardado numa ref e reatribuído em cada render, para o
  // handler de 'style.load' — registado uma única vez — ver sempre o
  // `result`/`layer`/`opacity` actuais. Mesmo padrão do MapView.
  // (O marcador da ocorrência é um maplibregl.Marker, elemento DOM, não uma
  // camada de estilo — sobrevive ao setStyle sozinho.)
  setupLayersFnRef.current = () => {
    const map = mapRef.current
    if (!map) return
    addFuelModelLayer(map, { visible: showFuelModelRef.current, opacity: fuelModelOpacityRef.current })
    if (result) initSimulationLayers(map, result, { layer, opacity, visiblePerimeters, showArrows, esquema, hora, periodo })
  }

  useEffect(() => {
    if (!containerRef.current || mapRef.current || !fire) return
    const map = new maplibregl.Map({
      container: containerRef.current,
      style: basemapStyle(basemap, theme),
      center: [fire.longitude, fire.latitude],
      zoom: 12,
      attributionControl: false,
    })
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right')
    map.addControl(new maplibregl.AttributionControl({ compact: true }), 'bottom-right')
    // Zoom vive fora do React; espelha-se em estado só para a UI poder
    // avisar quando o overlay de combustível não tem tiles a este nível.
    setMapZoom(map.getZoom())
    map.on('zoomend', () => setMapZoom(map.getZoom()))
    // Ignição: marcador arrastável (ou clique no mapa). O da ocorrência
    // (cinzento) só aparece quando a ignição sai do sítio dela.
    const ignitionMarker = new maplibregl.Marker({ color: '#ef4444', draggable: true })
      .setLngLat([fire.longitude, fire.latitude])
      .addTo(map)
    ignitionMarker.on('dragend', () => {
      const { lat, lng } = ignitionMarker.getLngLat()
      setIgnition([lat, lng])
    })
    ignitionMarkerRef.current = ignitionMarker
    occurrenceMarkerRef.current = new maplibregl.Marker({ color: '#94a3b8', scale: 0.75 })
      .setLngLat([fire.longitude, fire.latitude])
    map.on('click', e => {
      if (isRunningRef.current) return
      setIgnition([e.lngLat.lat, e.lngLat.lng])
    })
    // Registado UMA vez: dispara no carregamento inicial e em cada
    // setStyle({ diff: false }) do efeito de basemap (ver lá porquê).
    map.on('style.load', () => setupLayersFnRef.current?.())
    mapRef.current = map
    return () => { map.remove(); mapRef.current = null }
  }, [fire])

  // Ignição mudou (ou repôs-se): move o marcador, mostra/esconde o da
  // ocorrência e pergunta o combustível sob o ponto.
  useEffect(() => {
    const map = mapRef.current
    if (!map || !fire) return
    const pt = ignition || [fire.latitude, fire.longitude]
    ignitionMarkerRef.current?.setLngLat([pt[1], pt[0]])
    if (ignition) occurrenceMarkerRef.current?.addTo(map)
    else occurrenceMarkerRef.current?.remove()
    let cancelado = false
    setIgnitionFuel(null)
    fetchFuelModelAt(pt[0], pt[1])
      .then(info => { if (!cancelado) setIgnitionFuel(info) })
      .catch(() => { if (!cancelado) setIgnitionFuel({ error: true }) })
    return () => { cancelado = true }
  }, [ignition, fire])

  useEffect(() => {
    const map = mapRef.current
    if (!map) return
    // `{ diff: false }` é ESSENCIAL, não uma optimização: com o valor por
    // omissão (diff: true) o MapLibre tenta transformar o estilo actual no
    // novo e **nunca volta a disparar 'style.load'** — o overlay de
    // combustível e as camadas da simulação eram destruídos e nada os
    // repunha. Medido directamente:
    //     setStyle(estilo)                -> style.load NÃO dispara, camadas perdidas
    //     setStyle(estilo, {diff:false})  -> style.load dispara, camadas repostas
    // (Antes usava-se `once('styledata')` como remendo, mas esse dispara a
    // meio do carregamento de estilos vector como o OSM/liberty, que ainda
    // substitui sources depois disso — as camadas repostas voltavam a
    // desaparecer sem aviso.)
    map.setStyle(basemapStyle(basemap, theme), { diff: false })
  }, [basemap, theme])

  // Overlay do modelo de combustível — independente de result, actualizado
  // sem reconstruir nada; ref mantida em sincronia para addFuelModelLayer
  // acima saber o valor certo mesmo depois de uma troca de basemap.
  useEffect(() => {
    showFuelModelRef.current = showFuelModel
    const map = mapRef.current
    if (map) setFuelModelLayerVisible(map, showFuelModel)
  }, [showFuelModel])

  useEffect(() => {
    fuelModelOpacityRef.current = fuelModelOpacity
    const map = mapRef.current
    if (map) setFuelModelLayerOpacity(map, fuelModelOpacity)
  }, [fuelModelOpacity])

  // Novo resultado — todos os perímetros começam visíveis
  useEffect(() => {
    if (result) setVisiblePerimeters(new Set(result.perimeters.map(p => p.t_h)))
    // Seletor de hora volta ao fim; resultados antigos (grelha da hora 0)
    // não têm as camadas de classe e de chegada.
    setHora(null)
    if (result && !hasArrivalGrid(result)) setLayer(l => (l === 'classe' || l === 'chegada') ? 'ros' : l)
  }, [result])

  // Novo result (ou mapa ainda a carregar o estilo) — construção completa
  useEffect(() => {
    const map = mapRef.current
    if (!map || !result) return
    const onReady = () => initSimulationLayers(map, result, { layer, opacity, visiblePerimeters, showArrows, esquema, hora, periodo })
    if (map.isStyleLoaded()) onReady()
    else map.once('styledata', onReady)
    // Só aqui (resultado novo), não no 'style.load': trocar de basemap não
    // deve mexer no enquadramento que o utilizador escolheu.
    fitToResult(map, result)
  }, [result]) // eslint-disable-line

  // Mudanças de camada/transparência/visibilidade sobre o MESMO result —
  // actualização leve, nunca reconstrói sources (ver updateSimulationLayerStyle)
  useEffect(() => {
    const map = mapRef.current
    if (!map || !result || !map.isStyleLoaded()) return
    updateSimulationLayerStyle(map, result, { layer, opacity, visiblePerimeters, showArrows, esquema, hora, periodo })
  }, [layer, opacity, visiblePerimeters, showArrows, esquema, hora, periodo]) // eslint-disable-line

  function togglePerimeter(t_h) {
    setVisiblePerimeters(prev => {
      const next = new Set(prev)
      if (next.has(t_h)) next.delete(t_h); else next.add(t_h)
      return next
    })
  }

  function startPolling(jobId) {
    pollRef.current = setInterval(async () => {
      try {
        const job = await getSimulationJob(apiKey, jobId)
        setJobStatus(job.status)
        if (job.status === 'done') {
          clearInterval(pollRef.current)
          setResult(job.result)
        } else if (job.status === 'failed') {
          clearInterval(pollRef.current)
          setError(job.error_message || 'Simulação falhou')
        }
      } catch (e) {
        clearInterval(pollRef.current)
        setError(e.message)
      }
    }, 2000)
  }

  useEffect(() => () => clearInterval(pollRef.current), [])

  function handleWeatherStreamChange(text, filename) {
    setWeatherStreamText(text)
    setWeatherStreamFilename(filename)
    if (text) setUseGusts(false) // Weather Stream não tem coluna de rajada
  }

  function handleFuelMoistureTableChange(text, filename) {
    setFuelMoistureTableText(text)
    setFuelMoistureTableFilename(filename)
    if (text) setFuelMoistureScenario(null) // mutuamente exclusivo
  }

  function handleFuelMoistureScenarioChange(value) {
    setFuelMoistureScenario(value)
    if (value) { setFuelMoistureTableText(null); setFuelMoistureTableFilename(null) }
  }

  async function handleSimulate() {
    setJobStatus('pending')
    setResult(null)
    setError(null)
    try {
      const job = await postSimulate(apiKey, fireId, {
        duration_h: durationH,
        useGusts,
        useWindninja,
        fuelMoistureScenario,
        weatherStreamText,
        fuelMoistureTableText,
        startTime,
        ignition,
      })
      setJobStatus(job.status)
      startPolling(job.job_id)
    } catch (e) {
      setJobStatus(null)
      setError(e.message)
    }
  }

  if (!fire) return <div className="state-center" style={{ height: '100%' }}>A carregar…</div>

  const triage = fire.triage
  const isRunning = jobStatus === 'pending' || jobStatus === 'running'
  isRunningRef.current = isRunning
  const occurrencePoint = [fire.latitude, fire.longitude]
  const ignitionOffsetM = ignition ? distanciaM(ignition, occurrencePoint) : 0
  const ignitionOutside = ignitionFuel && ignitionFuel.inside === false

  return (
    <div ref={rootRef} style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>

      <div className="breadcrumb" style={{ flexShrink: 0 }}>
        <Link to="/lista">Ocorrências</Link>
        <span className="sep">›</span>
        <Link to={`/fogo/${fireId}`}>{[fire.municipality, fire.district].filter(Boolean).join(', ')}</Link>
        <span className="sep">›</span>
        <span>Simulação</span>
      </div>

      {/* Mapa */}
      <div style={{ flex: 1, minHeight: 0, position: 'relative' }}>
        <div ref={containerRef} style={{ width: '100%', height: '100%' }} />

        <SimulationOverlayControls
          basemap={basemap} setBasemap={setBasemap}
          showFuelModel={showFuelModel} setShowFuelModel={setShowFuelModel}
          fuelModelOpacity={fuelModelOpacity} setFuelModelOpacity={setFuelModelOpacity}
          mapZoom={mapZoom}
          result={result} layer={layer} setLayer={setLayer}
          opacity={opacity} setOpacity={setOpacity}
          showArrows={showArrows} setShowArrows={setShowArrows}
          visiblePerimeters={visiblePerimeters} togglePerimeter={togglePerimeter}
          esquema={esquema} setEsquema={setEsquema} hora={hora} setHora={setHora}
          periodo={periodo} setPeriodo={setPeriodo}
        />
      </div>

      <ResizeHandle onPointerDown={onPointerDown} onDoubleClick={reset}
        title="Arraste para redimensionar; duplo clique repõe" />

      {/* Painel inferior */}
      <div style={{
        ...panelStyle,
        padding: '12px 16px', display: 'flex', flexDirection: 'column', gap: 12,
      }}>

        <div style={{ display: 'flex', alignItems: 'flex-end', gap: 12, flexWrap: 'wrap' }}>
          <div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 9, color: 'var(--muted)', marginBottom: 4 }}>
              DURAÇÃO
            </div>
            <DurationSelect value={durationH} onChange={setDurationH} />
          </div>

          <div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 9, color: 'var(--muted)', marginBottom: 4 }}>
              INÍCIO DA SIMULAÇÃO
            </div>
            <div style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
              <input
                type="datetime-local"
                className="form-input"
                style={{ fontSize: 12, padding: '5px 8px' }}
                value={startTime}
                disabled={isRunning || !!weatherStreamFilename}
                title={weatherStreamFilename ? 'Weather Stream já tem a sua própria linha do tempo' : 'Vazio = agora'}
                onChange={e => setStartTime(e.target.value)}
              />
              {fire.started_at && startTime !== isoParaLisboaLocal(fire.started_at) && (
                <button className="btn btn-ghost" style={{ fontSize: 9, padding: '4px 6px', whiteSpace: 'nowrap' }}
                  disabled={isRunning || !!weatherStreamFilename}
                  title={`Repor a hora de início da ocorrência (fogos.pt): ${fmtDateTime(fire.started_at)}`}
                  onClick={() => setStartTime(isoParaLisboaLocal(fire.started_at))}>
                  ↺ Início da ocorrência
                </button>
              )}
            </div>
          </div>

          <div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 9, color: 'var(--muted)', marginBottom: 4 }}>
              HUMIDADE COMBUSTÍVEL
            </div>
            <FuelMoistureScenarioSelect
              value={fuelMoistureScenario}
              onChange={handleFuelMoistureScenarioChange}
              disabled={isRunning || !!fuelMoistureTableFilename}
            />
          </div>

          <FileTextInput
            label="HUMIDADES INICIAIS (.FMS)"
            accept=".txt,.fms"
            filename={fuelMoistureTableFilename}
            onChange={handleFuelMoistureTableChange}
            disabled={isRunning || !!fuelMoistureScenario}
          />

          <FileTextInput
            label="WEATHER STREAM (.WXS)"
            accept=".txt,.wxs"
            filename={weatherStreamFilename}
            onChange={handleWeatherStreamChange}
            disabled={isRunning}
          />

          <label className="filter-check" style={{ alignSelf: 'flex-end', marginBottom: 6 }}
            title={weatherStreamFilename ? 'Weather Stream não tem coluna de rajada' : undefined}>
            <input
              type="checkbox"
              checked={useGusts}
              disabled={isRunning || !!weatherStreamFilename}
              onChange={e => setUseGusts(e.target.checked)}
            />
            Usar rajadas (Open-Meteo)
          </label>

          {/* Vento de terreno. O aviso de tempo usa os números medidos
              (ver WINDNINJA_PLAN.md): ~6,5 s por hora simulada, o que dá
              +26 s numa simulação de 3h. */}
          <label className="filter-check" style={{ alignSelf: 'flex-end', marginBottom: 6 }}
            title="Ajusta o vento ao relevo (WindNinja): aceleração em cumeadas, abrigo em vales. Acrescenta ~6 s por hora simulada.">
            <input
              type="checkbox"
              checked={useWindninja}
              disabled={isRunning}
              onChange={e => setUseWindninja(e.target.checked)}
            />
            Vento de terreno (WindNinja)
          </label>

          <div style={{ minWidth: 220 }}>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 9, color: 'var(--muted)', marginBottom: 4 }}>
              IGNIÇÃO
            </div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11 }}
              title="Arraste o marcador vermelho ou clique no mapa para mudar o ponto de ignição">
              {ignition
                ? <>Editada · {fmtDistancia(ignitionOffsetM)} da ocorrência</>
                : <>Local da ocorrência</>}
              {ignitionFuel && ignitionFuel.fuel_model != null && (
                <span style={{ color: 'var(--muted)' }}>
                  {` · FM${ignitionFuel.fuel_model_raw}`}
                  {FUEL_MODELS[ignitionFuel.fuel_model_raw] ? ` ${FUEL_MODELS[ignitionFuel.fuel_model_raw].label}` : ''}
                </span>
              )}
            </div>
            {ignition ? (
              <button className="btn btn-ghost" disabled={isRunning}
                style={{ fontSize: 10, padding: '2px 8px', marginTop: 3 }}
                onClick={() => setIgnition(null)}>
                ↺ Repor local da ocorrência
              </button>
            ) : (
              <div style={{ fontFamily: 'var(--font-mono)', fontSize: 9, color: 'var(--dim)', marginTop: 3 }}>
                Arraste o marcador ou clique no mapa para mudar
              </div>
            )}
          </div>

          <button
            className="btn btn-primary"
            disabled={isRunning || !triage || ignitionOutside}
            onClick={handleSimulate}
            style={{ padding: '6px 18px', alignSelf: 'flex-end' }}
          >
            {isRunning
              ? <><span className="dot" style={{ marginRight: 6 }} />A calcular…</>
              : '▶ Simular'}
          </button>

          {!triage && (
            <span style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--warn)' }}>
              Sem triagem — simulação não disponível
            </span>
          )}
        </div>

        {!ignition && triage?.coord_provisional && (
          <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--warn)' }}>
            Coordenada provisória da fogos.pt (muitas vezes o centro da localidade). Se souber
            onde está o fogo, arraste o marcador para lá.
          </div>
        )}
        {ignitionOutside && (
          <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--danger)' }}>
            ✗ A ignição está fora da área coberta pelo landscape (Portugal continental).
          </div>
        )}
        {ignitionFuel && ignitionFuel.inside && !ignitionFuel.burnable && (
          <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--warn)' }}>
            A ignição cai em não combustível
            ({FUEL_MODELS[ignitionFuel.fuel_model_raw]?.label || `FM${ignitionFuel.fuel_model_raw}`}): o fogo
            pode não se propagar. Mova o marcador para a vegetação mais próxima.
          </div>
        )}
        {ignitionOffsetM > AVISO_DESVIO_IGNICAO_M && (
          <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--warn)' }}>
            A ignição está a {fmtDistancia(ignitionOffsetM)} da ocorrência — confirme que é o mesmo fogo.
          </div>
        )}

        {error && (
          <div style={{ color: 'var(--danger)', fontFamily: 'var(--font-mono)', fontSize: 11 }}>
            ✗ {error}
          </div>
        )}

        {result && result.meta.stopped && (
          <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--warn)' }}>
            Propagação parada às {fmtDateTime(result.meta.stopped.at)}: a ocorrência passou a
            Em Resolução ({fmt(result.meta.duration_h, 1)} h de {fmt(result.meta.stopped.duration_requested_h, 0)} h pedidas).
          </div>
        )}

        {result && <WeakWindWarning meta={result.meta} />}

        {result && <ResultsTable perimeters={result.perimeters} weatherHourly={result.weather_hourly} />}

        {result && <PeriodsTable periodos={result.periodos} extincao={result.extincao} esquema={esquema} />}

        {result && (
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn btn-ghost" style={{ fontSize: 11, padding: '5px 12px' }}
              onClick={() => downloadGeoJSON(result.pixel_grid, `grelha_${fireId}_${Date.now()}.geojson`)}>
              ⬇ Exportar grelha
            </button>
            <button className="btn btn-ghost" style={{ fontSize: 11, padding: '5px 12px' }}
              onClick={() => downloadGeoJSON(perimetersToFeatureCollection(result.perimeters), `perimetros_${fireId}_${Date.now()}.geojson`)}>
              ⬇ Exportar perímetros
            </button>
          </div>
        )}

        {result && (
          <div style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--dim)', marginTop: 4 }}>
            {`Meteo: ${result.meta.weather_source === 'weather_stream' ? 'Weather Stream' : 'Open-Meteo'} · vento `}
            {result.meta.use_gusts ? 'rajada ' : ''}
            {fmt(msToKmh(result.meta.use_gusts ? result.meta.wind_gust_ms : result.meta.wind_speed_ms), 0)} km/h {fmt(result.meta.wind_dir_deg, 0)}°
            {result.meta.fuel_moisture_source === 'table'
              ? ' · Humidade: tabela FARSITE (.FMS)'
              : result.meta.fuel_moisture_scenario
                ? ` · Humidade: cenário ${result.meta.fuel_moisture_scenario} (${FUEL_MOISTURE_SCENARIO_LABEL[result.meta.fuel_moisture_scenario]})`
                : ' · Humidade: calculada'}
            {triage && ` · Triagem: ${fmtDateTime(triage.computed_at)}`}
            {result.meta.start_time && ` · Início: ${fmtDateTime(result.meta.start_time)}`}
            {result.meta.ignition_offset_m > 1 && ` · Ignição editada (${fmtDistancia(result.meta.ignition_offset_m)} da ocorrência)`}
            {` · Resolução: ${result.meta.resolution_m}m`}
            {result.meta.wind_field_source === 'windninja'
              ? ` · Vento: terreno (${result.meta.wind_field_runs} corridas)`
              : result.meta.use_windninja
                ? ''
                : ' · Vento: uniforme'}
          </div>
        )}
        {/* Pedido e não cumprido: sem isto o utilizador marcava a caixa,
            o sidecar falhava, e a simulação corria com vento uniforme sem
            que nada o dissesse fora do meta. Falhar aberto não pode ser
            falhar em silêncio. */}
        {result && result.meta.use_windninja
          && result.meta.wind_field_source !== 'windninja' && (
          <div style={{
            fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--warn)',
            marginTop: 4,
          }}>
            Vento de terreno pedido mas indisponível — simulação corrida com
            vento uniforme.
          </div>
        )}

      </div>
    </div>
  )
}
