import { Link } from 'react-router-dom'
import { Icon } from '../components/Icon'

export function DashboardPage() {
  return (
    <div className="dashboard-page">
      <div className="page-heading">
        <div><div className="eyebrow eyebrow--muted">ESPAÇO DE TRABALHO</div><h1>Visão geral</h1><p>Um ponto de partida para as operações de TI.</p></div>
        <span className="preview-badge"><span /> Prévia da interface</span>
      </div>

      <section className="welcome-card">
        <div className="welcome-copy"><span className="welcome-kicker">OPS DESK / HOME</span><h2>Bom ter você por aqui.</h2><p>Esta base visual está pronta. Assim que as APIs de operação estiverem disponíveis, as informações reais aparecerão neste espaço.</p><Link to="/login" className="welcome-link">Voltar ao acesso <Icon name="arrow" /></Link></div>
        <div className="welcome-graphic" aria-hidden="true"><div className="graphic-ring graphic-ring--outer" /><div className="graphic-ring graphic-ring--inner" /><div className="graphic-center"><Icon name="grid" /></div><i className="graphic-dot graphic-dot--a" /><i className="graphic-dot graphic-dot--b" /><i className="graphic-dot graphic-dot--c" /></div>
      </section>

      <div className="section-heading"><div><h2>Áreas da plataforma</h2><p>Os módulos serão conectados conforme as APIs forem implementadas.</p></div><span className="section-count">02 MÓDULOS PLANEJADOS</span></div>
      <div className="module-grid">
        <article className="module-card">
          <div className="module-card-top"><span className="module-icon module-icon--blue"><Icon name="alert" /></span><span className="status-tag">Planejado</span></div>
          <h3>Incidentes</h3><p>Registro, acompanhamento e histórico de incidentes de TI.</p><div className="module-card-bottom"><span>API ainda não disponível</span><Icon name="chevron" /></div>
        </article>
        <article className="module-card">
          <div className="module-card-top"><span className="module-icon module-icon--violet"><Icon name="users" /></span><span className="status-tag">Planejado</span></div>
          <h3>Usuários</h3><p>Consulta e administração de acesso às operações.</p><div className="module-card-bottom"><span>API ainda não disponível</span><Icon name="chevron" /></div>
        </article>
      </div>
      <div className="dashboard-note"><span className="note-mark">i</span><p><strong>Sem dados de demonstração.</strong> O dashboard não exibe métricas ou registros fictícios. Os cards acima representam somente áreas planejadas.</p></div>
    </div>
  )
}
