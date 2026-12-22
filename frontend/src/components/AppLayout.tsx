import { NavLink, Outlet } from 'react-router-dom'
import { Brand } from './Brand'
import { Icon } from './Icon'

export function AppLayout() {
  return (
    <div className="app-frame">
      <aside className="sidebar">
        <div className="sidebar-brand"><Brand /></div>
        <div className="workspace-label">ESPAÇO DE TRABALHO</div>
        <nav aria-label="Navegação principal" className="main-nav">
          <NavLink end to="/workspace" className={({ isActive }) => `nav-item${isActive ? ' is-active' : ''}`}>
            <Icon name="grid" /> <span>Visão geral</span>
          </NavLink>
          <span className="nav-item nav-item--disabled" aria-disabled="true" title="Disponível quando a API de incidentes for implementada">
            <Icon name="alert" /> <span>Incidentes</span><small>Em breve</small>
          </span>
          <span className="nav-item nav-item--disabled" aria-disabled="true" title="Disponível quando a API de usuários for implementada">
            <Icon name="users" /> <span>Usuários</span><small>Em breve</small>
          </span>
        </nav>
        <div className="sidebar-bottom">
          <div className="environment-card">
            <span className="environment-indicator" />
            <div><strong>Ambiente local</strong><small>Interface em construção</small></div>
          </div>
          <div className="sidebar-profile">
            <div className="avatar avatar--sidebar">OD</div>
            <div className="profile-copy"><strong>Prévia do produto</strong><small>Autenticação pendente</small></div>
            <Icon name="chevron" className="profile-chevron" />
          </div>
        </div>
      </aside>
      <div className="main-column">
        <header className="topbar">
          <div className="breadcrumb"><span>OpsDesk</span><Icon name="chevron" /><strong>Visão geral</strong></div>
          <div className="topbar-right"><span className="preview-pill"><span /> Prévia visual</span><button className="avatar avatar--top" aria-label="Menu de perfil">OD</button></div>
        </header>
        <main className="page-content"><Outlet /></main>
      </div>
    </div>
  )
}
