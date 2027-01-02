import { SparePartsPage } from './pages/SpareParts'
import { Loader2 } from 'lucide-react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth'
import { tr, useT } from './i18n'
import { Layout } from './components/Layout'
import { Activity } from './pages/Activity'
import { Alerts } from './pages/Alerts'
import { Analytics } from './pages/Analytics'
import { MapPage } from './pages/Map'
import { Profile } from './pages/Profile'
import { DeviceDetail } from './pages/DeviceDetail'
import { Devices } from './pages/Devices'
import { IncidentDetail } from './pages/IncidentDetail'
import { Incidents } from './pages/Incidents'
import { Ips } from './pages/Ips'
import { ChangePassword, Login, ResetPassword } from './pages/Login'
import { Overview } from './pages/Overview'
import { Quality } from './pages/Quality'
import { Reports } from './pages/Reports'
import { Twin } from './pages/Twin'
import { SiteDetail } from './pages/SiteDetail'
import { Sites } from './pages/Sites'
import { Users } from './pages/Users'
import { Employees } from './pages/Employees'
import { Components } from './pages/Components'
import { Norms } from './pages/Norms'
import { Wtp } from './pages/Wtp'
import { Approvals } from './pages/Approvals'
import { Forms } from './pages/Forms'
import { MasterData } from './pages/MasterData'
import { Evidence } from './pages/Evidence'
import { Documents } from './pages/Documents'
import { ComplaintRegister, ComplaintTrack } from './pages/CitizenPortal'

export default function App() {
  return (
    <AuthProvider>
      <Lang />
    </AuthProvider>
  )
}

/** Remounts the screens when the language changes, so every translated text updates at once. */
function Lang() {
  const [, lang] = useT()
  return <Gate key={lang} />
}

function Gate() {
  const { user, loading, can } = useAuth()
  // the e-mailed reset link works whether or not someone is signed in on this browser
  if (window.location.pathname === '/reset-password') return <ResetPassword />
  // the citizen portal is public: no sign-in, and nothing from the staff app is reachable from it
  if (window.location.pathname === '/complaint/register') return <ComplaintRegister />
  if (window.location.pathname === '/complaint/track') return <ComplaintTrack />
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
          <Route path="twin" element={<Twin />} />
          {can('users.manage') && <Route path="activity" element={<Activity />} />}
          <Route path="profile" element={<Profile />} />
          <Route path="wtp" element={<Wtp />} />
          <Route path="ips" element={<Ips />} />
          <Route path="ips/:device" element={<Ips />} />
          <Route path="sites" element={<Sites />} />
          <Route path="sites/:code" element={<SiteDetail />} />
          <Route path="devices" element={<Devices />} />
          <Route path="devices/:code" element={<DeviceDetail />} />
          <Route path="alerts" element={<Alerts />} />
          <Route path="map" element={<MapPage />} />
          <Route path="analytics" element={<Analytics />} />
          <Route path="reports" element={<Reports />} />
          <Route path="spares" element={<SparePartsPage />} />
          <Route path="quality" element={<Quality />} />
          <Route path="incidents" element={<Incidents />} />
          <Route path="incidents/:ref" element={<IncidentDetail />} />
          {can('users.manage') && <Route path="users" element={<Users />} />}
          {can('hr.view') && <Route path="employees" element={<Employees />} />}
          {can('hr.view') && <Route path="components" element={<Components />} />}
          {can('hr.view') && <Route path="norms" element={<Norms />} />}
          <Route path="approvals" element={<Approvals />} />
          <Route path="forms" element={<Forms />} />
          <Route path="master-data" element={<MasterData />} />
          <Route path="evidence" element={<Evidence />} />
          <Route path="documents" element={<Documents />} />
          <Route path="*" element={<p className="text-slate-500">{tr('Page not found.')}</p>} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
