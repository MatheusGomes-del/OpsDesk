import { createContext, useContext, useState, type ReactNode } from 'react'

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '/api/v1').replace(/\/$/, '')

export type User = {
  id: string
  name: string
  email: string
  role: 'admin' | 'user'
  is_active: boolean
  created_at: string
}

type AuthContextValue = {
  user: User | null
  signIn: (email: string, password: string) => Promise<void>
  signOut: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)
let accessToken: string | null = null

async function request<T>(path: string, init: RequestInit = {}, token = accessToken): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...init.headers,
      },
    })
  } catch {
    throw new Error('Não foi possível conectar à API. Verifique se o backend está em execução.')
  }

  if (!response.ok) {
    if (response.status === 401) throw new Error('Credenciais inválidas ou sessão expirada. Entre novamente.')
    if (response.status === 422) throw new Error('Confira o e-mail e a senha informados.')
    throw new Error(`A API retornou um erro (${response.status}). Tente novamente.`)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)

  async function signIn(email: string, password: string) {
    const result = await request<{ access_token: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }, null)
    const identity = await request<User>('/auth/me', {}, result.access_token)
    accessToken = result.access_token
    setUser(identity)
  }

  async function signOut() {
    try {
      if (accessToken) await request<void>('/auth/logout', { method: 'POST' })
    } finally {
      accessToken = null
      setUser(null)
    }
  }

  return <AuthContext.Provider value={{ user, signIn, signOut }}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth precisa ser usado dentro de AuthProvider')
  return value
}
