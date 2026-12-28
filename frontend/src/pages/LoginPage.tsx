import { useState, type FormEvent } from 'react'
import { Navigate, useNavigate } from 'react-router-dom'
import { Brand } from '../components/Brand'
import { Icon } from '../components/Icon'
import { useAuth } from '../app/auth'

export function LoginPage() {
  const [showPassword, setShowPassword] = useState(false)
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const { user, signIn } = useAuth()
  const navigate = useNavigate()

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setNotice('')
    try {
      await signIn(String(form.get('email')), String(form.get('password')))
      navigate('/workspace', { replace: true })
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Não foi possível entrar. Tente novamente.')
    } finally {
      setBusy(false)
    }
  }

  if (user) return <Navigate to="/workspace" replace />

  return (
    <main className="login-page">
      <section className="login-story" aria-label="Sobre o OpsDesk">
        <div className="story-top"><Brand /><span className="story-version">PLATAFORMA DE OPERAÇÕES</span></div>
        <div className="story-content">
          <div className="eyebrow"><span /> OPERAÇÕES DE TI, COM CLAREZA</div>
          <h1>Seu trabalho de<br />operação, <em>em foco.</em></h1>
          <p>Um espaço organizado para acompanhar o que mantém sua tecnologia funcionando.</p>
          <div className="story-rule" />
          <div className="story-points">
            <div><span className="point-icon"><Icon name="grid" /></span><span><strong>Contexto em um só lugar</strong><small>Uma base para as rotinas de suporte e operação.</small></span></div>
            <div><span className="point-icon"><Icon name="check" /></span><span><strong>Feito para o dia a dia</strong><small>Informação clara, sem ruído desnecessário.</small></span></div>
          </div>
        </div>
        <div className="story-footer"><span>OpsDesk</span><span>Fundação visual · acesso ainda indisponível</span></div>
        <div className="story-orbit story-orbit--one" aria-hidden="true" />
        <div className="story-orbit story-orbit--two" aria-hidden="true" />
      </section>

      <section className="login-panel">
        <div className="mobile-brand"><Brand /></div>
        <div className="login-card">
          <div className="login-heading">
            <span className="login-icon"><Icon name="lock" /></span>
            <div className="eyebrow eyebrow--muted">BEM-VINDO AO OPSDESK</div>
            <h2>Acesse sua conta</h2>
            <p>Entre com suas credenciais para continuar.</p>
          </div>
          <form onSubmit={handleSubmit}>
            <label htmlFor="email">E-mail</label>
            <input id="email" type="email" name="email" placeholder="nome@empresa.com" autoComplete="username" required />
            <div className="password-label"><label htmlFor="password">Senha</label></div>
            <div className="password-field">
              <input id="password" type={showPassword ? 'text' : 'password'} name="password" placeholder="Digite sua senha" autoComplete="current-password" required />
              <button type="button" className="password-toggle" onClick={() => setShowPassword((visible) => !visible)} aria-label={showPassword ? 'Ocultar senha' : 'Mostrar senha'}><Icon name={showPassword ? 'eyeOff' : 'eye'} /></button>
            </div>
            {notice && <p className="form-notice" role="status">{notice}</p>}
            <button type="submit" className="primary-button" disabled={busy}>{busy ? 'Entrando…' : 'Entrar'} <Icon name="chevron" /></button>
          </form>
          <p className="login-footnote">A sessão termina ao fechar ou atualizar esta página. Se o token expirar, entre novamente.</p>
        </div>
        <div className="login-panel-footer"><span>© OpsDesk · Laboratório de operações de TI</span></div>
      </section>
    </main>
  )
}
