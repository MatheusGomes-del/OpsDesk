import { Link } from 'react-router-dom'
import { Icon } from '../components/Icon'

type UnavailablePageProps = { area: string }

export function UnavailablePage({ area }: UnavailablePageProps) {
  return (
    <section className="unavailable-page">
      <span className="unavailable-icon"><Icon name="settings" /></span>
      <div className="eyebrow eyebrow--muted">MÓDULO PLANEJADO</div>
      <h1>{area}</h1>
      <p>Esta área ficará disponível quando o backend oferecer os endpoints necessários. Nenhuma informação de exemplo é exibida.</p>
      <Link to="/workspace" className="back-link"><Icon name="chevron" /> Voltar à visão geral</Link>
    </section>
  )
}
