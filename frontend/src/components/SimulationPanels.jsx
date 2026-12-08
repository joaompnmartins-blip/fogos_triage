import { useRef, useState } from 'react'
import { fmt, windDirText, FUEL_MOISTURE_SCENARIO_LABEL } from '../constants'
import { msToKmh, classColors, ESQUEMA_LABELS } from './SimulationMapLayers'
import { FUEL_MODELS, FUEL_MODEL_GROUP_ORDER } from '../basemaps'

// Painéis de apresentação partilhados entre SimulacaoView (ligada a
// ocorrências) e SimuladorLivreView (ignição livre) — mesmo formato de
// resultado (SimulationResultDetail), só a origem do job difere.

// Linhas da legenda dos outputs da simulação (ROS/FLI/Chama), uma por
// classe: os rótulos são intervalos ("0,83 – 2,5") e não valores soltos,
// e a ordem de cima para baixo é a ordem crescente das classes, como no
// ficheiro de limiares.
//
// Só as linhas, sem caixa nem cabeçalho — vivem dentro de uma secção
// colapsável do painel único de controlos (SimulationOverlayControls),
// em vez de cada legenda trazer a sua própria caixa com borda e padding.
// Cabeçalho clicável de legenda. O triângulo indica o estado e o elemento
// é um <button> para continuar acessível por teclado.
//
// Vive aqui, e não em SimulationOverlayControls, porque o Mapa nacional
// também precisa dele: a legenda dos modelos de combustível tem 22
// entradas e ocupa 260px, e quem está a olhar para o mapa quer poder
// fechá-la sem desligar o overlay.
export function CollapsibleLegend({ title, open, onToggle, children, maxHeight = 200 }) {
  return (
    <>
      <button
        onClick={onToggle}
        title={open ? 'Fechar legenda' : 'Abrir legenda'}
        style={{
          display: 'flex', alignItems: 'center', gap: 4, width: '100%',
          background: 'none', border: 'none', padding: 0, cursor: 'pointer',
          fontFamily: 'var(--font-mono)', fontSize: 9, color: 'var(--muted)',
          textAlign: 'left',
        }}>
        <span style={{ width: 8, flexShrink: 0 }}>{open ? '▾' : '▸'}</span>
        {title}
      </button>
      {open && (
        <div style={{
          marginTop: 4, maxHeight, overflowY: 'auto',
          fontFamily: 'var(--font-mono)', fontSize: 9,
        }}>
          {children}
        </div>
      )}
    </>
  )
}

export function LegendRows({ stops }) {
  return stops.map(({ v, c }) => (
    <div key={v} style={{ display: 'flex', alignItems: 'center', gap: 5, marginBottom: 2 }}>
      <div style={{
        width: 12, height: 10, borderRadius: 2, background: c, flexShrink: 0,
        border: '1px solid rgba(128,128,128,.45)',
      }} />
      <span style={{ color: 'var(--dim)', whiteSpace: 'nowrap' }}>{v}</span>
    </div>
  ))
}

// Linhas da legenda do overlay de modelos de combustível — 22 entradas
// agrupadas por família. Cores e designações vêm de FUEL_MODELS
// (basemaps.js), espelho da cartografia oficial.
//
// O código numérico aparece ao lado da designação de propósito: é assim
// que os modelos são referidos nas tabelas de combustível e nos ficheiros
// FARSITE (.FMS), por isso a legenda tem de permitir a ponte entre o que
// se vê no mapa e o que se escreve nesses ficheiros.
//
// A amostra de cor leva sempre borda: várias cores oficiais são muito
// claras (#ffff00, #c9e9ff) e desapareceriam contra o fundo do painel em
// tema claro. A designação em texto ao lado garante que a cor nunca é o
// único canal de informação — necessário porque esta paleta é imposta
// externamente e não passa pelos critérios de separação CVD que se
// aplicariam a uma paleta escolhida por nós.
//
// Sem caixa nem cabeçalho — ver LegendRows acima para o porquê.
export function FuelModelLegendRows() {
  return (
    <>
      {FUEL_MODEL_GROUP_ORDER.map(grupo => (
        <div key={grupo} style={{ marginBottom: 5 }}>
          <div style={{
            color: 'var(--muted)', opacity: 0.75, marginBottom: 3,
            fontSize: 8, letterSpacing: '0.04em', textTransform: 'uppercase',
          }}>
            {grupo}
          </div>
          {Object.entries(FUEL_MODELS)
            .filter(([, m]) => m.grupo === grupo)
            .map(([num, m]) => (
              <div key={num} style={{
                display: 'flex', alignItems: 'flex-start', gap: 5, marginBottom: 2,
              }}>
                <div style={{
                  width: 9, height: 9, borderRadius: 2, flexShrink: 0, marginTop: 1,
                  background: m.hex, border: '1px solid rgba(128,128,128,.55)',
                }} />
                <span style={{ color: 'var(--dim)', flexShrink: 0, width: 20 }}>{num}</span>
                <span style={{ color: 'var(--dim)', lineHeight: 1.3 }}>{m.label}</span>
              </div>
            ))}
        </div>
      ))}
    </>
  )
}

// Versão autónoma (caixa própria, scrollable) — usada pelo MapView, que
// a mostra sozinha ao canto e não tem o painel de controlos das vistas de
// simulação.
export function FuelModelLegend({ defaultOpen = true }) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <div className="map-overlay-panel" style={{
      borderRadius: 4, padding: '6px 8px',
      fontFamily: 'var(--font-mono)', fontSize: 9,
      width: 210, pointerEvents: 'auto',
    }}>
      {/* Aberta por omissão: aqui a legenda só aparece quando o overlay
          está ligado, e nesse momento quem ligou quer ver as cores. Nas
          simulações é o contrário — o painel está sempre visível, por isso
          lá nasce fechada. */}
      <CollapsibleLegend title="MODELOS DE COMBUSTÍVEL"
        open={open} onToggle={() => setOpen(o => !o)} maxHeight={240}>
        <FuelModelLegendRows />
      </CollapsibleLegend>
    </div>
  )
}

// Decompõe uma velocidade (km/h) em elementos de barbela meteorológica —
// convenção padrão: bandeira=50, traço longo=10, traço curto=5 km/h,
// arredondado aos 5 km/h mais próximos (calmo se <5).
function decomposeWindBarb(speedKmh) {
  let s = Math.round(speedKmh / 5) * 5
  const flags = Math.floor(s / 50); s -= flags * 50
  const longs = Math.floor(s / 10); s -= longs * 10
  const shorts = Math.floor(s / 5)
  return { flags, longs, shorts, calm: Math.round(speedKmh / 5) * 5 < 5 }
}

// Barbela de vento — haste aponta para de onde vem o vento (convenção
// meteorológica padrão), traços/bandeiras no lado esquerdo da haste a
// partir da cauda. Calmo (<5 km/h) → círculo aberto, sem haste.
function WindBarb({ dir, speedKmh, color, size = 32 }) {
  if (dir == null || speedKmh == null) return null
  const dec = decomposeWindBarb(speedKmh)
  const cx = size / 2, cy = size / 2

  if (dec.calm) {
    return (
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} style={{ flexShrink: 0 }}>
        <circle cx={cx} cy={cy} r={size * 0.09} fill="none" stroke={color} strokeWidth="1.4" />
      </svg>
    )
  }

  const SHAFT = size * 0.42, BARB = size * 0.17, STEP = size * 0.115
  const rad = (dir * Math.PI) / 180
  const ux = Math.sin(rad), uy = -Math.cos(rad)
  const px = uy, py = -ux // perpendicular (lado esquerdo da haste)
  const at = t => [cx + ux * t, cy + uy * t]
  const [tx, ty] = at(SHAFT)

  const elems = []
  let pos = SHAFT
  for (let f = 0; f < dec.flags; f++) {
    const [bx, by] = at(pos), [ex, ey] = at(pos - STEP * 1.4)
    elems.push(<polygon key={`f${f}`} points={`${bx},${by} ${bx + px * BARB},${by + py * BARB} ${ex},${ey}`} fill={color} />)
    pos -= STEP * 1.6
  }
  for (let l = 0; l < dec.longs; l++) {
    const [bx, by] = at(pos)
    elems.push(<line key={`l${l}`} x1={bx} y1={by} x2={bx + px * BARB} y2={by + py * BARB} stroke={color} strokeWidth="1.3" />)
    pos -= STEP
  }
  if (dec.shorts) {
    if (dec.flags === 0 && dec.longs === 0) pos -= STEP
    const [bx, by] = at(pos)
    elems.push(<line key="s" x1={bx} y1={by} x2={bx + px * BARB * 0.5} y2={by + py * BARB * 0.5} stroke={color} strokeWidth="1.3" />)
  }

  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} style={{ flexShrink: 0 }}>
      <line x1={cx} y1={cy} x2={tx} y2={ty} stroke={color} strokeWidth="1.3" />
      {elems}
    </svg>
  )
}

const RESULTS_HEADERS = ['Hora', 'Temp (°C)', 'HR (%)', 'Vento (km/h)', 'Rajada (km/h)', 'Área (ha)', 'ROS máx', 'FLI máx', 'Chama máx']

function WindCell({ dir, speedKmh, color }) {
  if (speedKmh == null) return '—'
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}
      title={`${windDirText(dir)} (${fmt(dir, 0)}°) · ${fmt(speedKmh, 0)} km/h`}>
      <WindBarb dir={dir} speedKmh={speedKmh} color={color} size={22} />
      <span style={{ color }}>{fmt(speedKmh, 0)}</span>
    </div>
  )
}

export function ResultsTable({ perimeters, weatherHourly = [] }) {
  const wxByHour = new Map(weatherHourly.map(w => [w.t_h, w]))
  return (
    <div>
      <div style={{ fontFamily: 'var(--font-mono)', fontSize: 9, color: 'var(--muted)', marginBottom: 6 }}>
        RESULTADOS DA SIMULAÇÃO
      </div>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontFamily: 'var(--font-mono)', fontSize: 11 }}>
        <thead>
          <tr style={{ borderBottom: '1px solid var(--border)' }}>
            {RESULTS_HEADERS.map(h => (
              <th key={h} style={{ padding: '4px 8px', textAlign: 'left', color: 'var(--muted)', fontWeight: 400, fontSize: 9 }}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {perimeters.map(p => {
            const wx = wxByHour.get(p.t_h)
            const spdKmh = wx ? msToKmh(wx.wind_speed_ms) : null
            const gustKmh = wx?.wind_gust_ms != null ? msToKmh(wx.wind_gust_ms) : null
            return (
              <tr key={p.t_h} style={{ borderBottom: '1px solid rgba(37,52,39,.3)' }}>
                <td style={{ padding: '6px 8px', color: 'var(--accent2)', fontWeight: 700 }}>t={p.t_h}h</td>
                <td style={{ padding: '6px 8px', color: 'var(--danger)' }}>{wx ? fmt(wx.temperature_c, 0) : '—'}</td>
                <td style={{ padding: '6px 8px', color: 'var(--meteo-humidity)' }}>{wx ? fmt(wx.relative_humidity_pct, 0) : '—'}</td>
                <td style={{ padding: '6px 8px' }}>
                  <WindCell dir={wx?.wind_direction_deg} speedKmh={spdKmh} color="var(--p1)" />
                </td>
                <td style={{ padding: '6px 8px' }}>
                  <WindCell dir={wx?.wind_direction_deg} speedKmh={gustKmh} color="var(--meteo-gust)" />
                </td>
                <td style={{ padding: '6px 8px' }}>{fmt(p.area_ha, 0)}</td>
                <td style={{ padding: '6px 8px', color: 'var(--warn)' }}>{fmt(p.ros_max_m_min, 1, 'm/min')}</td>
                <td style={{ padding: '6px 8px', color: 'var(--warn)' }}>{fmt(p.fli_max_kw_m, 0, 'kW/m')}</td>
                <td style={{ padding: '6px 8px', color: 'var(--warn)' }}>{fmt(p.flame_max_m, 1, 'm')}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <div style={{ fontSize: 9, color: 'var(--dim)', marginTop: 4, fontFamily: 'var(--font-mono)' }}>
        * ROS/FLI/Chama máx entre os vértices activos do perímetro nesse instante · barbelas de vento/rajada usam a mesma direção (Open-Meteo não dá direção separada para a rajada)
      </div>
    </div>
  )
}

// Aviso de direção incerta (S3, meta.vento_fraco de simulation.py): com
// vento sustentado médio < 3 m/s a direção prevista quase não informa —
// na validação com incêndios reais o fogo seguiu a mais de 45° do vento em
// 2 de cada 3 casos.
export function WeakWindWarning({ meta }) {
  const vf = meta?.vento_fraco
  if (!vf) return null
  return (
    <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--warn)', lineHeight: 1.45 }}>
      Vento fraco (média {fmt(msToKmh(vf.media_ms), 0)} km/h; abaixo de {fmt(msToKmh(vf.limiar_ms), 0)} km/h
      em {vf.horas_fracas.length} de {vf.horas_total} h): a direção do vento prevista é pouco fiável.
      Com incêndios reais, nestas condições o fogo seguiu a mais de 45° do vento em 2 de cada 3 casos —
      trate a direção e a forma da cabeça como indicativas.
    </div>
  )
}

// Tabela por período da grelha à hora de chegada (result.periodos, ver
// grelha_chegada.resumo_periodos). Um período = intervalo entre dois
// perímetros. A classe da cabeça é a pior da cabeça; a dos flancos é a
// dominante. Clicar numa linha mostra o texto de capacidade de extinção.
const TD = { padding: '5px 8px', whiteSpace: 'nowrap' }
const PERIOD_HEADERS = [
  ['Período', ''], ['Área', 'ha no fim'], ['Cresc.', 'ha/h'], ['Perím.', 'm/h'],
  ['ROS', 'máx · p90'], ['FLI', 'máx · p90'], ['Chama', 'máx · p90'],
  ['Cabeça', 'classe'], ['Flancos', 'classe'], ['Frente', '% por classe'], ['Copas', 'ha'],
]

function fmtHora(v) {
  return fmt(v, v % 1 ? 1 : 0)
}

function ClassBadge({ classe, cores, classes }) {
  if (classe == null) return <span style={{ color: 'var(--dim)' }}>—</span>
  const nome = classes?.[String(classe)]?.nome
  return (
    <span title={nome} style={{
      display: 'inline-block', minWidth: 18, textAlign: 'center', borderRadius: 3,
      padding: '1px 5px', fontWeight: 700, color: '#111',
      background: cores[classe - 1], border: '1px solid rgba(128,128,128,.45)',
    }}>
      {classe}
    </span>
  )
}

// Barra empilhada: % da frente em cada classe e parada (cinzento).
function FrontBar({ pct, parada, cores }) {
  if (!pct) return '—'
  const partes = [...pct.map((v, i) => [v, cores[i], `classe ${i + 1}`]), [parada || 0, '#9ca3af', 'parada']]
  return (
    <div style={{ display: 'flex', width: 110, height: 10, borderRadius: 2, overflow: 'hidden',
      border: '1px solid rgba(128,128,128,.45)' }}
      title={partes.filter(([v]) => v > 0).map(([v, , n]) => `${n}: ${fmt(v, 0)} %`).join(' · ')}>
      {partes.map(([v, c, n]) => v > 0 && <div key={n} style={{ width: `${v}%`, background: c }} />)}
    </div>
  )
}

export function PeriodsTable({ periodos, extincao, esquema }) {
  const [aberto, setAberto] = useState(null)
  if (!periodos?.length) return null
  const cores = classColors(esquema, extincao)
  const classes = extincao?.classes?.[esquema] || {}
  const texto = c => c == null ? null : classes[String(c)]
  return (
    <div>
      <div style={{ fontFamily: 'var(--font-mono)', fontSize: 9, color: 'var(--muted)', marginBottom: 6 }}>
        COMPORTAMENTO E CAPACIDADE DE EXTINÇÃO POR PERÍODO · {ESQUEMA_LABELS[esquema].toUpperCase()}
      </div>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontFamily: 'var(--font-mono)', fontSize: 11 }}>
        <thead>
          <tr style={{ borderBottom: '1px solid var(--border)' }}>
            {PERIOD_HEADERS.map(([h, u]) => (
              <th key={h} style={{ padding: '4px 8px', textAlign: 'left', color: 'var(--muted)', fontWeight: 400, fontSize: 9 }}>
                {h}{u && <div style={{ color: 'var(--dim)', fontSize: 8 }}>{u}</div>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {periodos.map((p, k) => {
            const e = p.extincao?.[esquema] || {}
            const cab = texto(e.cabeca), fla = texto(e.flancos)
            const open = aberto === k
            return [
              <tr key={k} onClick={() => setAberto(open ? null : k)}
                style={{ borderBottom: open ? 'none' : '1px solid rgba(37,52,39,.3)', cursor: 'pointer' }}
                title="Clique para ver a capacidade de extinção">
                <td style={{ ...TD, color: 'var(--accent2)', fontWeight: 700 }}>
                  {open ? '▾' : '▸'} {fmtHora(p.t0_h)}–{fmtHora(p.t1_h)} h
                </td>
                <td style={TD}>{fmt(p.area_ha, 0)}</td>
                <td style={TD}>{fmt(p.ha_h, 1)}</td>
                <td style={TD}>{fmt(p.perimetro_m_h, 0)}</td>
                <td style={{ ...TD, color: 'var(--warn)' }}>{fmt(p.ros_max_m_min, 1)} · {fmt(p.ros_p90_m_min, 1)}</td>
                <td style={{ ...TD, color: 'var(--warn)' }}>{fmt(p.fli_max_kw_m, 0)} · {fmt(p.fli_p90_kw_m, 0)}</td>
                <td style={{ ...TD, color: 'var(--warn)' }}>{fmt(p.chama_max_m, 1)} · {fmt(p.chama_p90_m, 1)}</td>
                <td style={TD}><ClassBadge classe={e.cabeca} cores={cores} classes={classes} /></td>
                <td style={TD}><ClassBadge classe={e.flancos} cores={cores} classes={classes} /></td>
                <td style={TD}><FrontBar pct={e.pct} parada={p.frente_parada_pct} cores={cores} /></td>
                <td style={TD}>{fmt(p.copas_ha, 0)}</td>
              </tr>,
              open && (
                <tr key={`${k}-txt`} style={{ borderBottom: '1px solid rgba(37,52,39,.3)' }}>
                  <td colSpan={PERIOD_HEADERS.length} style={{ padding: '2px 8px 8px 22px', fontSize: 11, lineHeight: 1.45, whiteSpace: 'normal' }}>
                    {cab && <div><b>Cabeça: classe {e.cabeca} — {cab.nome}.</b> {cab.texto}</div>}
                    {fla && <div><b>Flancos: classe {e.flancos} — {fla.nome}.</b> {fla.texto}</div>}
                    {!cab && !fla && <div style={{ color: 'var(--dim)' }}>Frente parada no fim do período.</div>}
                    <div style={{ color: 'var(--dim)', marginTop: 3 }}>
                      Área ardida no período por classe:{' '}
                      {(e.area_ha || []).map((a, i) => `${i + 1}: ${fmt(a, 1)} ha`).join(' · ')}
                      {p.copas_ha > 0 && ` · com aviso de copas: ${fmt(p.copas_ha, 1)} ha`}
                    </div>
                  </td>
                </tr>
              ),
            ]
          })}
        </tbody>
      </table>
      <div style={{ fontSize: 9, color: 'var(--dim)', marginTop: 4, fontFamily: 'var(--font-mono)' }}>
        * ROS/FLI/chama das células que arderam no período (velocidade da frente em cada ponto, não só a da cabeça) ·
        Cabeça/Flancos/Frente: estado da frente no fim do período · Copas: FLI acima do limiar de Van Wagner, só aviso
        (copado do landscape por validar)
      </div>
    </div>
  )
}

// Até 72 h (S2). Acima de 24 h o simulador corre a 30 m por omissão em vez
// de 10 m (simulation.RESOLUCAO_LONGA_M), para o tempo de cálculo não
// passar de alguns minutos; a paragem em "Em Resolução" encurta a maioria.
export function DurationSelect({ value, onChange, options = [1, 2, 3, 6, 12, 24, 36, 48, 72] }) {
  return (
    <select className="form-input" value={value}
      style={{ fontSize: 12, padding: '5px 8px' }}
      title="Acima de 24 h a simulação corre a 30 m (até 24 h, 10 m)"
      onChange={e => onChange(parseInt(e.target.value, 10))}>
      {options.map(h => (
        <option key={h} value={h}>{h}h</option>
      ))}
    </select>
  )
}

export function FuelMoistureScenarioSelect({ value, onChange, disabled }) {
  return (
    <select className="form-input" value={value || ''} disabled={disabled}
      style={{ fontSize: 12, padding: '5px 8px', width: 380 }}
      onChange={e => onChange(e.target.value || null)}>
      <option value="">Calculado (Open-Meteo)</option>
      {Object.entries(FUEL_MOISTURE_SCENARIO_LABEL).map(([key, label]) => (
        <option key={key} value={key}>{key} — {label}</option>
      ))}
    </select>
  )
}

// Picker de ficheiro lido inteiramente no browser (FileReader) — o
// texto viaja no corpo do pedido de simulação já existente
// (weather_stream_text/fuel_moisture_table_text), sem endpoint de
// upload novo. Leitura é por conteúdo, não por extensão — `accept` é
// só filtro cosmético da caixa de diálogo do browser.
export function FileTextInput({ label, accept, filename, onChange, disabled }) {
  const inputRef = useRef(null)

  function handleFile(e) {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => onChange(reader.result, file.name)
    reader.readAsText(file)
  }

  function handleClear() {
    onChange(null, null)
    if (inputRef.current) inputRef.current.value = ''
  }

  return (
    <div>
      <div style={{ fontFamily: 'var(--font-mono)', fontSize: 9, color: 'var(--muted)', marginBottom: 4 }}>
        {label}
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
        <input ref={inputRef} type="file" accept={accept} disabled={disabled}
          onChange={handleFile}
          style={{ fontSize: 10, maxWidth: 170, color: 'var(--text)' }} />
        {filename && (
          <button type="button" className="btn btn-ghost" style={{ fontSize: 9, padding: '2px 6px' }}
            onClick={handleClear} title={`Remover ${filename}`}>
            ✕
          </button>
        )}
      </div>
    </div>
  )
}
