import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { Brand } from './Brand'
import { Icon } from './Icon'
import { useAuth } from '../app/auth'

export function AppLayout() {
  const { user, signOut } = useAuth()
  const navigate = useNavigate()

  async function handleSignOut() {
    try {
      await signOut()
    } catch {
      // The local session is cleared even when the API is unavailable.
    }
    navigate('/login', { replace: true })
  }

  const initials = user?.name.split(/\s+/).slice(0, 2).map((part) => part[0]).join('').toUpperCase() ?? 'OD'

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
            <div className="avatar avatar--sidebar">{initials}</div>
            <div className="profile-copy"><strong>{user?.name}</strong><small>{user?.email}</small></div>
            <button type="button" className="logout-button" onClick={handleSignOut}>Sair</button>
          </div>
        </div>
      </aside>
      <div className="main-column">
        <header className="topbar">
          <div className="breadcrumb"><span>OpsDesk</span><Icon name="chevron" /><strong>Visão geral</strong></div>
          <div className="topbar-right"><span className="preview-pill"><span /> {user?.role === 'admin' ? 'Administrador' : 'Usuário'}</span><span className="avatar avatar--top" aria-label={user?.name}>{initials}</span></div>
        </header>
        <main className="page-content"><Outlet /></main>
      </div>
    </div>
  )
}
