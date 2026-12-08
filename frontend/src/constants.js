// Severidade 1-7 (Tedim et al. 2018, Tabela 3) — 7 = mais grave (numeração
// nativa do artigo, inverte a intuição do antigo esquema P0-P4). Categorias
// 5-7 = Extreme Wildfire Event (EWE); ver src/fogos_triage/severity.py.
//
// Cores extraídas directamente da Tabela 3 do artigo (rasterização a
// 150 DPI, ver ewe_cores_tedim2018.md) — fidelidade à fonte, em vez da
// rampa CVD-safe calculada anteriormente. #EFF50B (cat. 2) e #FC311C
// (cat. 4) têm contraste baixo sobre fundo claro; a cor nunca é o único
// sinal — o número da categoria e o rótulo acompanham sempre o badge.
export const SEVERITY_COLOR = {
  1: '#538135',
  2: '#EFF50B',
  3: '#F9A307',
  4: '#FC311C',
  5: '#D21804',
  6: '#A51203',
  7: '#630A01',
}

// Classes de capacidade de extinção de Alexander (1–5) — mesma rampa da
// severidade (verde → vermelho escuro). Ver LIMIARES_EXTINCAO.md.
export const EXTINCTION_COLOR = {
  1: '#538135',
  2: '#EFF50B',
  3: '#F9A307',
  4: '#FC311C',
  5: '#A51203',
}

export const SEVERITY_LABEL = {
  1: 'FÁCIL',
  2: 'MODERADO',
  3: 'DIFÍCIL',
  4: 'MUITO DIFÍCIL',
  5: 'EXTREMO 1',
  6: 'EXTREMO 2',
  7: 'EXTREMO 3',
}

export const SEVERITY_IS_EWE = { 1: false, 2: false, 3: false, 4: false, 5: true, 6: true, 7: true }

// Estado "Em Resolução" (código 7 da fogos.pt, ver StatusCode em
// ingestion/fogos_client.py) — ocorrência já dominada, a caminho da
// conclusão.
//
// Tem cor própria no mapa porque a leitura operacional é outra: já não
// compete por meios com as que estão activas, e a severidade que lhe foi
// atribuída no início deixa de ser o que decide. A cor de severidade não
// se perde — continua no popup, na lista e no detalhe.
//
// #7FC4E8 não foi escolhido por gosto: é o azul claro que mais se separa
// das 7 cores de severidade e do cinzento "sem triagem" — ΔE 18.3 em
// visão normal e 12.8 sob simulação de protanopia, deuteranopia e
// tritanopia (limiares 15 e 8). O #4FA3D1, mais bonito sobre satélite,
// reprovava com 11.9. Como sempre neste mapa, a cor nunca é o único
// sinal: a legenda e o popup nomeiam o estado.
export const STATUS_EM_RESOLUCAO = 7
export const STATUS_EM_RESOLUCAO_COLOR = '#7FC4E8'
export const STATUS_EM_RESOLUCAO_LABEL = 'EM RESOLUÇÃO'

// Capacidade de controlo por categoria (Tedim et al. 2018, Tabela 3) —
// substitui o antigo TACTIC_LABEL (esquema de 4 níveis por comprimento de
// chama, duplicado em 3 sítios independentes antes desta migração).
export const CONTROL_LABEL = {
  1: 'Bastante fácil',
  2: 'Moderadamente difícil',
  3: 'Muito difícil',
  4: 'Extremamente difícil',
  5: 'Virtualmente impossível',
  6: 'Impossível',
  7: 'Impossível',
}

// Cenários-padrão de humidade de combustível BehavePlus/NWCG (D1-D4 ×
// L1-L4) — override opcional no Simulador, ver
// src/fogos_triage/fuel_moisture_scenarios.py.
export const FUEL_MOISTURE_SCENARIO_LABEL = {
  D1L1: 'Morto muito seco, herbáceo curado (3,4,5,30,60)',
  D1L2: 'Morto muito seco, herbáceo 2/3 cura (3,4,5,60,90)',
  D1L3: 'Morto muito seco, herbáceo 1/3 cura (3,4,5,90,120)',
  D1L4: 'Morto muito seco, herbáceo verde (3,4,5,120,150)',
  D2L1: 'Morto seco, herbáceo curado (6,7,8,30,60)',
  D2L2: 'Morto seco, herbáceo 2/3 cura (6,7,8,60,90)',
  D2L3: 'Morto seco, herbáceo 1/3 cura (6,7,8,90,120)',
  D2L4: 'Morto seco, herbáceo verde (6,7,8,120,150)',
  D3L1: 'Morto pouco seco, herbáceo curado (9,10,11,30,60)',
  D3L2: 'Morto pouco seco, herbáceo 2/3 cura (9,10,11,60,90)',
  D3L3: 'Morto pouco seco, herbáceo 1/3 cura (9,10,11,90,120)',
  D3L4: 'Morto pouco seco, herbáceo verde (9,10,11,120,150)',
  D4L1: 'Morto húmido, herbáceo curado (12,13,14,30,60)',
  D4L2: 'Morto húmido, herbáceo 2/3 cura (12,13,14,60,90)',
  D4L3: 'Morto húmido, herbáceo 1/3 cura (12,13,14,90,120)',
  D4L4: 'Morto húmido, herbáceo verde (12,13,14,120,150)',
}

export const FIRE_TYPE_LABEL = {
  surface: 'SUP',
  torching: 'TORCH',
  crowning: 'CROWN',
  no_burn: '—',
}

export const FIRE_TYPE_COLOR = {
  surface: '#429ABD',
  torching: '#c89a2a',
  crowning: '#e05050',
  no_burn: '#4d6650',
}

const WIND_DIRS = ['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSO','SO','OSO','O','ONO','NO','NNO']

export function windDirText(deg) {
  if (deg == null) return '—'
  return WIND_DIRS[Math.round(deg / 22.5) % 16]
}

export function fmt(value, decimals = 1, unit = '') {
  if (value == null || value === undefined) return '—'
  return `${Number(value).toFixed(decimals)}${unit ? ' ' + unit : ''}`
}

export function fmtTime(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  return d.toLocaleTimeString('pt-PT', { hour: '2-digit', minute: '2-digit' })
}

// ISO (UTC) → valor de <input type="datetime-local"> na hora de Lisboa
// ("AAAA-MM-DDTHH:MM"). A API lê um start_time sem fuso como hora de
// Lisboa (lisboa_para_utc), por isso o seletor tem de estar nesse fuso,
// seja qual for o fuso do browser.
export function isoParaLisboaLocal(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  if (isNaN(d)) return ''
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Lisbon', hourCycle: 'h23',
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  }).formatToParts(d).map(x => [x.type, x.value]))
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`
}

export function fmtDateTime(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  return d.toLocaleString('pt-PT', {
    day: '2-digit', month: '2-digit',
    hour: '2-digit', minute: '2-digit',
  })
}

export function fmtDuration(startIso) {
  if (!startIso) return '—'
  const diff = Math.floor((Date.now() - new Date(startIso)) / 60000)
  if (diff < 60) return `${diff}min`
  const h = Math.floor(diff / 60)
  const m = diff % 60
  return m === 0 ? `${h}h` : `${h}h${m}min`
}
