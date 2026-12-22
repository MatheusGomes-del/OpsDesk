type BrandProps = { compact?: boolean }

export function Brand({ compact = false }: BrandProps) {
  return (
    <div className={`brand${compact ? ' brand--compact' : ''}`}>
      <span className="brand-mark" aria-hidden="true">
        <span />
        <span />
        <span />
        <span />
      </span>
      {!compact && (
        <span className="brand-name">
          Ops<span>Desk</span>
        </span>
      )}
    </div>
  )
}
