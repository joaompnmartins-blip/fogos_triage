import { SEVERITY_COLOR, SEVERITY_LABEL, FIRE_TYPE_COLOR, FIRE_TYPE_LABEL, EXTINCTION_COLOR } from '../constants'

export function SeverityBadge({ category, size = 'sm' }) {
  const cat = Number(category)
  const color = SEVERITY_COLOR[cat] || '#4d6650'
  const label = SEVERITY_LABEL[cat] || '—'
  const isLarge = size === 'lg'

  return (
    <span
      className="badge"
      style={{
        background: `${color}20`,
        color,
        border: `1px solid ${color}40`,
        fontSize: isLarge ? 13 : 11,
        padding: isLarge ? '4px 10px' : '2px 7px',
      }}
    >
      <span style={{ opacity: 0.7 }}>{Number.isFinite(cat) ? cat : category || '—'}</span>
      <span style={{ fontSize: isLarge ? 11 : 9, opacity: 0.9 }}>{label}</span>
    </span>
  )
}

export function FireTypeBadge({ type }) {
  const color = FIRE_TYPE_COLOR[type] || '#4d6650'
  const label = FIRE_TYPE_LABEL[type] || type || '—'

  return (
    <span
      className="badge"
      style={{
        background: `${color}18`,
        color,
        border: `1px solid ${color}35`,
        fontSize: 10,
        letterSpacing: '0.08em',
      }}
    >
      {label}
    </span>
  )
}

// Triagem na 1.ª coordenada da fogos.pt, ainda não corrigida (muitas vezes o
// centro da localidade, a ~600 m do fogo). Ver migração 007.
export function ProvisionalBadge({ provisional }) {
  if (provisional !== true) return null
  return (
    <span
      className="badge"
      title="Triagem na 1.ª coordenada da fogos.pt, ainda não corrigida — muitas vezes o centro da localidade (mediana ~600 m do fogo). Refaz-se quando a localização for corrigida."
      style={{ background: 'transparent', color: 'var(--warn)', border: '1px dashed var(--warn)', fontSize: 9 }}
    >
      PROVISÓRIA
    </span>
  )
}

// Classe de capacidade de extinção (Alexander, 1–5) pela intensidade.
export function ExtinctionBadge({ cls, label, text }) {
  if (cls == null) return null
  const color = EXTINCTION_COLOR[cls] || 'var(--muted)'
  return (
    <span
      className="badge"
      title={text || ''}
      style={{ background: 'transparent', color, border: `1px solid ${color}60`, fontSize: 9 }}
    >
      EXT {cls} {label || ''}
    </span>
  )
}
