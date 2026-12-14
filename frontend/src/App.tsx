import { Loader2 } from 'lucide-react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth'
import { Layout } from './components/Layout'
import { Alerts } from './pages/Alerts'
import { Analytics } from './pages/Analytics'
import { MapPage } from './pages/Map'
import { Network } from './pages/Network'
import { DeviceDetail } from './pages/DeviceDetail'
import { Devices } from './pages/Devices'
import { IncidentDetail } from './pages/IncidentDetail'
import { Incidents } from './pages/Incidents'
import { Ips } from './pages/Ips'
import { ChangePassword, Login } from './pages/Login'
import { Overview } from './pages/Overview'
import { Quality } from './pages/Quality'
import { SiteDetail } from './pages/SiteDetail'
import { Sites } from './pages/Sites'
import { Users } from './pages/Users'
import { Wtp } from './pages/Wtp'

export default function App() {
  return (
    <AuthProvider>
      <Gate />
    </AuthProvider>
  )
}

function Gate() {
  const { user, loading, can } = useAuth()
  if (loading) {
    return <div className="flex min-h-screen items-center justify-center bg-navy text-water-200"><Loader2 className="animate-spin" /></div>
  }
  if (!user) return <Login />
  if (user.must_change_password) return <ChangePassword forced />
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Overview />} />
          <Route path="wtp" element={<Wtp />} />
          <Route path="ips" element={<Ips />} />
          <Route path="network" element={<Network />} />
          <Route path="ips/:device" element={<Ips />} />
          <Route path="sites" element={<Sites />} />
          <Route path="sites/:code" element={<SiteDetail />} />
          <Route path="devices" element={<Devices />} />
          <Route path="devices/:code" element={<DeviceDetail />} />
          <Route path="alerts" element={<Alerts />} />
          <Route path="map" element={<MapPage />} />
          <Route path="analytics" element={<Analytics />} />
          <Route path="quality" element={<Quality />} />
          <Route path="incidents" element={<Incidents />} />
          <Route path="incidents/:ref" element={<IncidentDetail />} />
          {can('users.manage') && <Route path="users" element={<Users />} />}
          <Route path="*" element={<p className="text-slate-500">Page not found.</p>} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
