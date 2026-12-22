import { Navigate, Route, Routes } from 'react-router-dom'
import { AppLayout } from '../components/AppLayout'
import { DashboardPage } from '../pages/DashboardPage'
import { LoginPage } from '../pages/LoginPage'
import { UnavailablePage } from '../pages/UnavailablePage'

export function App() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/login" replace />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/workspace" element={<AppLayout />}>
        <Route index element={<DashboardPage />} />
        <Route path="incidents" element={<UnavailablePage area="Incidentes" />} />
        <Route path="users" element={<UnavailablePage area="Usuários" />} />
      </Route>
      <Route path="*" element={<Navigate to="/login" replace />} />
    </Routes>
  )
}
