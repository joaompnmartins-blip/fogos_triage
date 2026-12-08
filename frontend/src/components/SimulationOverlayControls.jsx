import { useEffect, useRef, useState } from 'react'
import { BASEMAP_LABEL, FUEL_MODEL_MIN_ZOOM } from '../basemaps'
import {
  COLOR_LABELS, COLOR_STOPS, ARRIVAL_LABELS, ESQUEMA_LABELS,
  perimStyle, arrowsHour, hasArrivalGrid, classStops, arrivalStops, periodoAtual,
} from './SimulationMapLayers'
import { CollapsibleLegend, LegendRows, FuelModelLegendRows } from './SimulationPanels'

// Coluna de controlos sobre o mapa, partilhada por SimulacaoView e
// SimuladorLivreView — antes estava duplicada nas duas vistas, com nove
// caixas `map-overlay-panel` empilhadas.
//
// Três problemas que esta versão resolve (ver SIMULATION_UI_PLAN.md):
//
// 1. A coluna não tinha limite de altura: com resultado + overlay de
//    combustível ligado, a pilha passava 223px para fora do mapa, por
//    cima da tabela de resultados, e tapava os botões de zoom do
//    MapLibre. Agora a coluna é `maxHeight: 100%` + `overflowY: auto`,
//    o que torna o transbordo estruturalmente impossível.
// 2. Nove caixas separadas gastavam ~135px só em padding, bordas e gaps.
//    Agora é UMA caixa com secções separadas por linhas finas.
// 3. As legendas ocupavam espaço permanente — a de combustível sozinha
//    tinha 260px, 63% da altura do mapa. Agora são colapsáveis, e a de
//    combustível nasce fechada: é uma tabela de referência (22 entradas),
//    consulta-se, não se olha para ela em permanência.

const SECTION_BORDER = '1px solid var(--border)'

function Section({ children, first }) {
  return (
    <div style={{
      padding: '6px 8px',
      borderTop: first ? 'none' : SECTION_BORDER,
    }}>
      {children}
    </div>
  )
}

function OpacityRow({ label, value, onChange }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 5 }}>
      {/* Rótulo específico: havia dois sliders com o mesmo "TRANSP" a
          controlar coisas diferentes (overlay de combustível vs. grelha
          da simulação), lado a lado e indistinguíveis. */}
      <span style={{
        fontSize: 9, color: 'var(--muted)', fontFamily: 'var(--font-mono)',
        flexShrink: 0,
      }}>
        {label}
      </span>
      <input type="range" min={0} max={1} step={0.05}
        value={value} onChange={e => onChange(parseFloat(e.target.value))}
        style={{ width: 72, cursor: 'pointer' }} />
    </div>
  )
}

function fmtHora(v) {
  return String(Math.round(v * 100) / 100).replace('.', ',')
}

export function SimulationOverlayControls({
  basemap, setBasemap,
  showFuelModel, setShowFuelModel, fuelModelOpacity, setFuelModelOpacity, mapZoom,
  result, layer, setLayer, opacity, setOpacity,
  showArrows, setShowArrows,
  visiblePerimeters, togglePerimeter,
  esquema, setEsquema, hora, setHora,
  periodo = false, setPeriodo = () => {},
}) {
  // Combustível fechada por omissão (tabela de referência de 22 linhas);
  // a de outputs aberta, porque são só 5 classes e sem ela não se lê o
  // mapa que se está a ver.
  const [fuelLegendOpen, setFuelLegendOpen] = useState(false)
  const [outputLegendOpen, setOutputLegendOpen] = useState(true)

  const arrowsT = result ? arrowsHour(result, visiblePerimeters, { hora, periodo }) : null
  // Grelha à hora de chegada (resultados desde 2026-12): camadas de classe
  // e de chegada e seletor de hora. Resultados antigos só têm ROS/FLI/Chama.
  const arrival = hasArrivalGrid(result)
  const layerLabels = arrival ? { ...COLOR_LABELS, ...ARRIVAL_LABELS } : COLOR_LABELS
  const durationH = result?.meta?.duration_h || 0

  // Animação ("vídeo" da propagação): avança o seletor em ciclo. Acumulado:
  // ~48 fotogramas por volta, 250 ms cada; por período: 1 período/s. No fim
  // fica ~1 s parado antes de recomeçar. Mexer no seletor pára.
  const [playing, setPlaying] = useState(false)
  const horaRef = useRef(hora)
  horaRef.current = hora
  useEffect(() => { setPlaying(false) }, [result])
  useEffect(() => {
    if (!playing || !arrival || !durationH) return
    let espera = 0
    const passo = durationH / 48
    const id = setInterval(() => {
      const h = horaRef.current
      if (periodo) {
        const per = result.periodos
        const i = per.indexOf(periodoAtual(result, h))
        const k = i >= per.length - 1 ? 0 : i + 1          // depois do último, volta ao 1.º
        setHora(k >= per.length - 1 ? null : per[k].t1_h)
      } else if (h == null) {
        if (espera++ < 4) return
        espera = 0
        setHora(0)
      } else {
        const v = h + passo
        setHora(v >= durationH - 1e-9 ? null : Math.round(v * 1000) / 1000)
      }
    }, periodo ? 1000 : 250)
    return () => clearInterval(id)
  }, [playing, periodo, durationH, result, arrival]) // eslint-disable-line
  const playBtn = (
    <button className={`btn btn-ghost${playing ? ' active' : ''}`}
      style={{ fontSize: 9, padding: '1px 6px', marginLeft: 4 }}
      title={playing ? 'Parar a animação' : 'Animar a propagação (em ciclo)'}
      onClick={() => {
        if (!playing && !periodo && hora == null) setHora(0)
        setPlaying(p => !p)
      }}>
      {playing ? '❚❚' : '▶'}
    </button>
  )
  const legendTitle = layer === 'classe'
    ? `CAPACIDADE DE EXTINÇÃO · ${ESQUEMA_LABELS[esquema].toUpperCase()}`
    : layer === 'chegada' ? 'HORA DE CHEGADA' : (COLOR_LABELS[layer] || '').toUpperCase()
  const legendStops = layer === 'classe'
    ? classStops(esquema, result?.extincao)
    : layer === 'chegada' ? arrivalStops(durationH) : COLOR_STOPS[layer]

  return (
    <div style={{
      position: 'absolute', top: 10, right: 10, zIndex: 10,
      // O par que impede o transbordo: limitar pelo fundo em vez de só
      // maxHeight faz o limite acompanhar o mapa quando este muda de
      // altura (o painel inferior é redimensionável).
      //
      // Não é `bottom: 10`: os controlos de zoom e a atribuição do
      // MapLibre ficam no canto inferior direito, por baixo desta coluna.
      // Com o painel a chegar ao fundo, voltavam a ficar tapados — foi
      // exactamente o que a medição apanhou. Reserva-se-lhes a faixa.
      bottom: 96,
      display: 'flex', flexDirection: 'column', alignItems: 'flex-end',
      pointerEvents: 'none',
    }}>
      <div className="map-overlay-panel" style={{
        borderRadius: 4, width: 212,
        maxHeight: '100%', overflowY: 'auto',
        pointerEvents: 'auto',
      }}>
        <Section first>
          <div style={{ display: 'flex', gap: 4 }}>
            {['osm', 'satellite', 'topo'].map(b => (
              <button key={b} className={`btn btn-ghost${basemap === b ? ' active' : ''}`}
                style={{ fontSize: 10, padding: '3px 8px', flex: 1 }}
                onClick={() => setBasemap(b)}>
                {BASEMAP_LABEL[b]}
              </button>
            ))}
          </div>
        </Section>

        <Section>
          <label className="filter-check" style={{ fontSize: 9, fontFamily: 'var(--font-mono)' }}>
            <input type="checkbox" checked={showFuelModel}
              onChange={e => setShowFuelModel(e.target.checked)} />
            MODELOS DE COMBUSTÍVEL
          </label>
          {showFuelModel && mapZoom < FUEL_MODEL_MIN_ZOOM && (
            <div style={{
              marginTop: 5, fontSize: 9, fontFamily: 'var(--font-mono)',
              color: 'var(--warn)', lineHeight: 1.35,
            }}>
              Aproxime o mapa para ver os modelos de combustível
            </div>
          )}
          {showFuelModel && mapZoom >= FUEL_MODEL_MIN_ZOOM && (
            <>
              <OpacityRow label="TRANSP. COMBUSTÍVEL" value={fuelModelOpacity}
                onChange={setFuelModelOpacity} />
              <div style={{ marginTop: 5 }}>
                <CollapsibleLegend title="LEGENDA DOS MODELOS"
                  open={fuelLegendOpen} onToggle={() => setFuelLegendOpen(o => !o)}>
                  <FuelModelLegendRows />
                </CollapsibleLegend>
              </div>
            </>
          )}
        </Section>

        {result && (
          <>
            <Section>
              <div style={{ display: 'flex', gap: 3, flexWrap: 'wrap' }}>
                {Object.entries(layerLabels).map(([k, label]) => (
                  <button key={k} className={`btn btn-ghost${layer === k ? ' active' : ''}`}
                    style={{ fontSize: 9, padding: '3px 5px', flex: 1 }}
                    onClick={() => setLayer(k)}>
                    {label.split(' ')[0]}
                  </button>
                ))}
              </div>
              {layer === 'classe' && (
                <div style={{ display: 'flex', gap: 3, marginTop: 4 }}>
                  {Object.entries(ESQUEMA_LABELS).map(([k, label]) => (
                    <button key={k} className={`btn btn-ghost${esquema === k ? ' active' : ''}`}
                      style={{ fontSize: 8, padding: '2px 4px', flex: 1 }}
                      title={k === 'alexander'
                        ? 'Alexander & Lanoville (1989): 5 classes'
                        : 'Andrews & Rothermel (1982), BehavePlus: 4 classes'}
                      onClick={() => setEsquema(k)}>
                      {label}
                    </button>
                  ))}
                </div>
              )}
              <OpacityRow label="TRANSP. GRELHA" value={opacity} onChange={setOpacity} />
              <div style={{ marginTop: 5 }}>
                <CollapsibleLegend title={legendTitle}
                  open={outputLegendOpen} onToggle={() => setOutputLegendOpen(o => !o)}>
                  <LegendRows stops={legendStops} />
                  {arrival && layer !== 'chegada' && (
                    <div style={{ color: 'var(--dim)', marginTop: 3, lineHeight: 1.35 }}>
                      Valores da frente que passou em cada célula (cabeça, flanco ou cauda).
                      Cinzento: perímetro inicial.
                    </div>
                  )}
                </CollapsibleLegend>
              </div>
            </Section>

            {arrival && (
              <Section>
                {/* Acumulado: tudo o que ardeu até t. Por período: só as
                    células que arderam nesse intervalo entre perímetros,
                    com os valores à hora de chegada (as anteriores a
                    cinzento-escuro); as setas e perímetros seguem-no. */}
                <div style={{ display: 'flex', gap: 3, marginBottom: 5 }}>
                  {[[false, 'ACUMULADO'], [true, 'POR PERÍODO']].map(([v, label]) => (
                    <button key={label} className={`btn btn-ghost${periodo === v ? ' active' : ''}`}
                      style={{ fontSize: 8, padding: '2px 4px', flex: 1 }}
                      onClick={() => { setPeriodo(v); setHora(null) }}>
                      {label}
                    </button>
                  ))}
                </div>
                {periodo ? (() => {
                  const per = result.periodos
                  const p = periodoAtual(result, hora)
                  const i = Math.max(0, per.indexOf(p))
                  return (
                    <>
                      <div style={{
                        display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                        fontSize: 9, color: 'var(--muted)', fontFamily: 'var(--font-mono)',
                      }}>
                        <span>PERÍODO {fmtHora(p.t0_h)}–{fmtHora(p.t1_h)} h</span>
                        <span>{i + 1}/{per.length}{playBtn}</span>
                      </div>
                      <input type="range" min={0} max={per.length - 1} step={1} value={i}
                        onChange={e => {
                          setPlaying(false)
                          const k = parseInt(e.target.value, 10)
                          setHora(k >= per.length - 1 ? null : per[k].t1_h)
                        }}
                        style={{ width: '100%', cursor: 'pointer', marginTop: 4 }} />
                    </>
                  )
                })() : (
                  <>
                    <div style={{
                      display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                      fontSize: 9, color: 'var(--muted)', fontFamily: 'var(--font-mono)',
                    }}>
                      <span>ARDIDO ATÉ {hora == null ? 'AO FIM' : `t=${fmtHora(hora)}h`}</span>
                      <span>
                        {hora != null && !playing && (
                          <button className="btn btn-ghost" style={{ fontSize: 8, padding: '1px 5px' }}
                            onClick={() => setHora(null)}>
                            fim
                          </button>
                        )}
                        {playBtn}
                      </span>
                    </div>
                    <input type="range" min={0} max={durationH} step={durationH > 6 ? 0.5 : 0.25}
                      value={hora == null ? durationH : hora}
                      onChange={e => {
                        setPlaying(false)
                        const v = parseFloat(e.target.value)
                        setHora(v >= durationH ? null : v)
                      }}
                      style={{ width: '100%', cursor: 'pointer', marginTop: 4 }} />
                  </>
                )}
              </Section>
            )}

            <Section>
              {/* A hora vai no rótulo: as setas são o campo de propagação
                  de UM instante (a meteo dessa hora), não da simulação
                  toda — sem isto ficava por dizer qual. */}
              <label className="filter-check" style={{ fontSize: 9, fontFamily: 'var(--font-mono)' }}>
                <input type="checkbox" checked={showArrows}
                  onChange={e => setShowArrows(e.target.checked)} />
                SETAS DE PROPAGAÇÃO{arrowsT != null && ` (t=${arrowsT}h)`}
              </label>
            </Section>

            <Section>
              <div style={{
                fontSize: 9, color: 'var(--muted)',
                fontFamily: 'var(--font-mono)', marginBottom: 4,
              }}>
                PERÍMETROS
              </div>
              <div style={{ display: 'flex', gap: 3, flexWrap: 'wrap' }}>
                {result.perimeters.map((p, i) => {
                  const { color } = perimStyle(i, result.perimeters.length)
                  const on = visiblePerimeters.has(p.t_h)
                  return (
                    <button key={p.t_h}
                      onClick={() => togglePerimeter(p.t_h)}
                      title={`${p.t_h}h — ${on ? 'esconder' : 'mostrar'}`}
                      style={{
                        fontSize: 9, padding: '2px 5px', borderRadius: 3,
                        fontFamily: 'var(--font-mono)', cursor: 'pointer',
                        border: `1px solid ${color}`,
                        background: on ? color : 'transparent',
                        color: on ? '#0d1410' : color,
                        opacity: on ? 1 : 0.6,
                      }}>
                      {p.t_h}h
                    </button>
                  )
                })}
              </div>
            </Section>
          </>
        )}
      </div>
    </div>
  )
}
