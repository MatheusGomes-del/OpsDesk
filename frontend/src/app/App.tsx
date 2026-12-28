import { Navigate, Outlet, Route, Routes } from 'react-router-dom'
import { AppLayout } from '../components/AppLayout'
import { DashboardPage } from '../pages/DashboardPage'
import { LoginPage } from '../pages/LoginPage'
import { UnavailablePage } from '../pages/UnavailablePage'
import { useAuth } from './auth'

function ProtectedRoute() {
  const { user } = useAuth()
  return user ? <Outlet /> : <Navigate to="/login" replace />
}

export function App() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/login" replace />} />
      <Route path="/login" element={<LoginPage />} />
      <Route element={<ProtectedRoute />}>
        <Route path="/workspace" element={<AppLayout />}>
          <Route index element={<DashboardPage />} />
          <Route path="incidents" element={<UnavailablePage area="Incidentes" />} />
          <Route path="users" element={<UnavailablePage area="Usuários" />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/login" replace />} />
    </Routes>
  )
}
