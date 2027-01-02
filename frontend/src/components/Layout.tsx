import { Package } from 'lucide-react'
import { AlertToasts } from './AlertToasts'
import {
  AlertOctagon, AlertTriangle, Factory, Waves, CalendarDays, ChevronDown, ChevronRight, ClipboardList, Clock, Cpu, Database, Home,
  LayoutDashboard, MapPin, Menu, Search, WifiOff,
  UsersRound, LogOut, KeyRound, BarChart3, Bell, Map as MapIcon, Network, FileText,
  CheckSquare, Files, FolderOpen, ListTree, ClipboardPen,
} from 'lucide-react'
import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { alerts as alertApi, api, maintenance, qa } from '../api'
import { useAuth, useMe } from '../auth'
import { ChangePassword } from '../pages/Login'
import { AskWaterGrid } from './AskWaterGrid'
import { ErrorBoundary } from './ErrorBoundary'
import { LanguageMenu } from './LanguageMenu'
import { LocationSync } from './LocationVerification'
import { tr } from '../i18n'
import { formatIST, freshness, setDataNow, useLoad, useLoadingCount } from '../hooks'

type Item = { to: string; label: string; icon: ReactNode; end?: boolean; soon?: boolean; badge?: 'issues' | 'silent' | 'alerts' }

const GROUPS: { title: string; items: Item[] }[] = [
  {
    title: 'Monitoring',
    items: [
      { to: '/', label: 'Overview', icon: <LayoutDashboard size={18} />, end: true },
      { to: '/twin', label: 'Digital twin', icon: <Network size={18} /> },
      { to: '/wtp', label: 'WTP', icon: <Factory size={18} /> },
      { to: '/ips', label: 'IPS', icon: <Waves size={18} /> },
      { to: '/devices', label: 'Devices', icon: <Cpu size={18} />, badge: 'silent' },
      { to: '/map', label: 'Map', icon: <MapIcon size={18} /> },
      { to: '/sites', label: 'Sites', icon: <MapPin size={18} /> },
    ],
  },
  {
    title: 'Analytics',
    items: [
      { to: '/analytics', label: 'Operations', icon: <BarChart3 size={18} /> },
      { to: '/reports', label: 'Reports', icon: <FileText size={18} /> },
    ],
  },
  { title: 'Data', items: [{ to: '/quality', label: 'Data quality', icon: <AlertTriangle size={18} />, badge: 'issues' }, { to: '/master-data', label: 'Villages & places', icon: <ListTree size={18} /> }, { to: '/documents', label: 'Documents', icon: <Files size={18} /> }, { to: '/evidence', label: 'Evidence files', icon: <FolderOpen size={18} /> }] },
  {
    title: 'Operations',
    items: [
      { to: '/alerts', label: 'Alerts', icon: <Bell size={18} />, badge: 'alerts' },
      { to: '/spares', label: 'Spare Parts', icon: <Package size={18} /> },
      { to: '/incidents', label: 'Incidents', icon: <ClipboardList size={18} /> },
      { to: '/approvals', label: 'Approvals', icon: <CheckSquare size={18} /> },
      { to: '/forms', label: 'Field forms', icon: <ClipboardPen size={18} /> },
    ],
  },
  { title: 'Admin', items: [{ to: '/users', label: 'Users & roles', icon: <UsersRound size={18} /> }, { to: '/employees', label: 'Employees', icon: <UsersRound size={18} /> }, { to: '/components', label: 'Components', icon: <UsersRound size={18} /> }, { to: '/norms', label: 'Staffing norms', icon: <UsersRound size={18} /> }, { to: '/activity', label: 'Activity log', icon: <ClipboardList size={18} /> }] },
]

const PAGE: Record<string, { title: string; icon: ReactNode }> = {
  '': { title: 'Overview', icon: <LayoutDashboard size={16} /> },
  twin: { title: 'Digital twin', icon: <Network size={16} /> },
  wtp: { title: 'Water treatment plant', icon: <Factory size={16} /> },
  ips: { title: 'Pumping stations', icon: <Waves size={16} /> },
  sites: { title: 'Sites', icon: <MapPin size={16} /> },
  devices: { title: 'Devices', icon: <Cpu size={16} /> },
  map: { title: 'Scheme map', icon: <MapIcon size={16} /> },
  alerts: { title: 'Alerts', icon: <Bell size={16} /> },
  incidents: { title: 'Incidents', icon: <ClipboardList size={16} /> },
  analytics: { title: 'Operations analytics', icon: <BarChart3 size={16} /> },
  reports: { title: 'Reports', icon: <FileText size={16} /> },
  quality: { title: 'Data quality', icon: <AlertTriangle size={16} /> },
  approvals: { title: 'Approvals', icon: <CheckSquare size={16} /> },
  forms: { title: 'Field forms', icon: <ClipboardPen size={16} /> },
  'master-data': { title: 'Villages & places', icon: <ListTree size={16} /> },
  evidence: { title: 'Evidence files', icon: <FolderOpen size={16} /> },
  documents: { title: 'Documents', icon: <Files size={16} /> },
  users: { title: 'Users & roles', icon: <UsersRound size={16} /> },
  employees: { title: 'Employees', icon: <UsersRound size={16} /> },
  norms: { title: 'Staffing norms', icon: <UsersRound size={16} /> },
  components: { title: 'Component inventory', icon: <UsersRound size={16} /> },
}

/** Live IST clock for the date / time pill in the top bar. */
function useNow() {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000)
    return () => clearInterval(id)
  }, [])
  return now
}

/** Hover label rendered in a fixed layer, so the sidebar's scroll area cannot clip it. */
function HoverTip({ label, side = 'bottom', disabled = false, children }: { label: ReactNode; side?: 'bottom' | 'right'; disabled?: boolean; children: ReactNode }) {
  const [at, setAt] = useState<{ x: number; y: number } | null>(null)
  if (disabled) return <>{children}</>
  return (
    <div
      onMouseEnter={(e) => {
        const r = e.currentTarget.getBoundingClientRect()
        setAt(side === 'right' ? { x: r.right + 10, y: r.top + r.height / 2 } : { x: r.left + r.width / 2, y: r.bottom + 8 })
      }}
      onMouseLeave={() => setAt(null)}
      onClick={() => setAt(null)}
    >
      {children}
      {at && createPortal(
        <div role="tooltip" style={{ left: at.x, top: at.y }}
          className={`pointer-events-none fixed z-[100] animate-fade-up whitespace-nowrap rounded-md bg-navy px-2.5 py-1.5 text-[12px] font-medium text-white shadow-lg ring-1 ring-white/15 ${side === 'right' ? '-translate-y-1/2' : '-translate-x-1/2'}`}>
          <span className={`absolute h-2 w-2 rotate-45 bg-navy ${side === 'right' ? '-left-1 top-1/2 -translate-y-1/2' : '-top-1 left-1/2 -translate-x-1/2'}`} />
          {label}
        </div>,
        document.body,
      )}
    </div>
  )
}

function TopIcon({ to, title, count, tone, children }: { to: string; title: string; count: number; tone: string; children: ReactNode }) {
  return (
    <HoverTip label={<>{title}{count > 0 && <b className="ml-1.5">{count}</b>}</>}>
    <Link to={to} aria-label={title} className="relative flex h-9 w-9 items-center justify-center rounded-full text-slate-200 transition hover:bg-white/10 hover:text-white">
      {children}
      {count > 0 && (
        <span className={`absolute -right-1 -top-1 flex h-[18px] min-w-[18px] animate-fade-up items-center justify-center rounded-full px-1 text-[10px] font-bold text-white ring-2 ring-navy ${tone}`}>
          {count > 99 ? '99+' : count}
        </span>
      )}
    </Link>
    </HoverTip>
  )
}

export function Layout() {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const now = useNow()
  const summary = useLoad(api.summary, null, 60_000)
  const deviceList = useLoad(api.devices, null, 60_000)
  const quality = useLoad(qa.summary, null, 120_000)
  const [alertTick, setAlertTick] = useState(0)
  useEffect(() => {
    const bump = () => setAlertTick((t) => t + 1)
    window.addEventListener('wg:alerts-changed', bump)
    return () => window.removeEventListener('wg:alerts-changed', bump)
  }, [])
  const alertSum = useLoad(alertApi.summary, `${pathname}-${alertTick}`, 60_000)
  const notices = useLoad(maintenance.notifications, pathname, 60_000)
  const [open, setOpen] = useState(() => localStorage.getItem('wg.sidebar') !== 'closed')
  const [menuQ, setMenuQ] = useState('')
  const [q, setQ] = useState('')
  const [shut, setShut] = useState<string[]>(() => JSON.parse(localStorage.getItem('wg.menu.closed') ?? '[]'))
  const flip = (title: string) => {
    const next = shut.includes(title) ? shut.filter((t) => t !== title) : [...shut, title]
    localStorage.setItem('wg.menu.closed', JSON.stringify(next))
    setShut(next)
  }

  const sev = (s: string) => quality.data?.by_severity.find((x) => x.severity === s)?.n ?? 0
  const critical = sev('critical')
  const newAlerts = (alertSum.data?.rows ?? []).filter((r) => r.status === 'active').reduce((a, r) => a + r.n, 0)
  const warnings = sev('warning')
  // Same rule as the Devices page: a device is silent when it has never sent a reading.
  const devices = deviceList.data?.length ?? 0
  const silent = (deviceList.data ?? []).filter((d) => freshness(d.last_data_at) === 'none').length
  const asOf = summary.data?.as_of ?? null
  const exportMode = summary.data?.data_mode !== 'live'
  setDataNow(exportMode && asOf ? new Date(asOf).getTime() : null)
  const { can } = useAuth()
  const groups = GROUPS.filter((g) => g.title !== 'Admin' || can('users.manage'))

  const [seg, sub] = pathname.split('/').filter(Boolean)
  const page = PAGE[seg ?? ''] ?? { title: seg ?? '', icon: <LayoutDashboard size={16} /> }

  const toggle = () => {
    localStorage.setItem('wg.sidebar', open ? 'closed' : 'open')
    setOpen(!open)
  }
  const search = (e: FormEvent) => {
    e.preventDefault()
    navigate(`/devices${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''}`)
  }
  const badgeFor = (b?: Item['badge']) =>
    b === 'issues' && critical > 0 ? <span className="rounded-md bg-red-500 px-1.5 text-[10px] font-bold text-white">{critical}</span>
    : b === 'alerts' && newAlerts > 0 ? <span className="rounded-md bg-red-500 px-1.5 text-[10px] font-bold text-white">{newAlerts}</span>
    : b === 'silent' && silent > 0 ? <span className="rounded-md bg-amber-500 px-1.5 text-[10px] font-bold text-white">{silent}</span>
    : <span className="h-1.5 w-1.5 rounded-full bg-white/40" />

  return (
    <div className="flex min-h-screen flex-col bg-[#eef2f6]">
      <TopProgress />
      {/* Top bar */}
      <header className="sticky top-0 z-40 flex h-14 items-center gap-2 bg-navy px-3 text-white shadow-md">
        <Link to="/" className={`flex shrink-0 items-center gap-2.5 px-2 ${open ? 'md:w-[212px]' : ''}`}>
          <img src="/brand/logo-mark.png" alt="" className="h-10 w-10 shrink-0 drop-shadow-[0_0_6px_rgba(96,193,229,0.45)]" />
          <span className="leading-none">
            <span className="block text-[19px] font-extrabold tracking-tight">
              WaterGrid<span className="bg-gradient-to-r from-water-400 to-[#2fa8ff] bg-clip-text text-transparent">360</span>
            </span>
            <span className="mt-0.5 block text-[8.5px] font-medium uppercase tracking-[0.18em] text-white/55">{tr('Monitor · Manage · Conserve')}</span>
          </span>
        </Link>
        <HoverTip label={tr(open ? 'Collapse menu' : 'Expand menu')}>
          <button type="button" onClick={toggle} aria-label="Toggle menu"
            className="hidden h-9 w-9 items-center justify-center rounded-md bg-white/10 transition hover:bg-water-400 hover:text-navy md:flex">
            <Menu size={18} />
          </button>
        </HoverTip>

        <div className="ml-2 flex items-center gap-1">
          <TopIcon to="/alerts" title={tr('Alerts needing attention')} count={newAlerts} tone="bg-red-500"><Bell size={19} /></TopIcon>
          <TopIcon to="/quality?severity=critical" title={tr('Critical data issues')} count={critical} tone="bg-red-500"><AlertOctagon size={19} /></TopIcon>
          <TopIcon to="/quality?severity=warning" title={tr('Warnings')} count={warnings} tone="bg-amber-500"><AlertTriangle size={19} /></TopIcon>
          <TopIcon to="/incidents?view=sla" title={tr('Maintenance and SLA notifications')} count={notices.data?.length ?? 0} tone="bg-red-500"><ClipboardList size={19} /></TopIcon>
          <TopIcon to="/devices" title={tr('Devices not reporting')} count={silent} tone="bg-water-500"><WifiOff size={19} /></TopIcon>
        </div>

        <div className="mx-auto hidden items-center divide-x divide-white/10 whitespace-nowrap rounded-full bg-black/25 px-2 py-1.5 text-[13px] text-slate-200 shadow-inner lg:flex">
          <span className="flex items-center gap-2 px-3">
            <CalendarDays size={14} className="text-water-400" />
            {now.toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata' })}
          </span>
          <span className="flex items-center gap-2 px-3 font-mono tabular-nums">
            <Clock size={14} className="text-water-400" />
            {now.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true, timeZone: 'Asia/Kolkata' })}
          </span>
          <span className="hidden items-center gap-2 px-3 xl:flex">
            <Database size={14} className="text-water-400" />
            {tr('Data as of')} <b className="font-semibold text-white">{asOf ? formatIST(asOf) : '—'}</b>
          </span>
        </div>

        <LanguageMenu />
        <UserMenu />
      </header>

      <div className="flex flex-1">
        {/* Sidebar */}
        <aside className={`sticky top-14 hidden h-[calc(100vh-3.5rem)] shrink-0 flex-col bg-gradient-to-b from-navy to-[#22436f] text-slate-200 transition-[width] duration-300 md:flex ${open ? 'w-[228px]' : 'w-[64px]'}`}>
          {open ? (
            <label className="relative mx-3 mt-3 block">
              <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
              <input value={menuQ} onChange={(e) => setMenuQ(e.target.value)} placeholder={tr('Search menu…')}
                className="w-full rounded-md bg-black/20 py-2 pl-9 pr-3 text-sm text-white placeholder:text-slate-400 outline-none ring-1 ring-white/5 transition focus:ring-water-400" />
            </label>
          ) : (
            <HoverTip side="right" label={tr('Open menu to search')}>
              <button type="button" onClick={toggle} className="mt-3 flex w-full justify-center text-slate-400 hover:text-white"><Search size={16} /></button>
            </HoverTip>
          )}

          <nav className="side-scroll mt-2 flex-1 overflow-y-auto overflow-x-hidden pb-3">
            {groups.map((g) => {
              const items = g.items.filter((n) => !menuQ || n.label.toLowerCase().includes(menuQ.toLowerCase()))
              if (!items.length) return null
              // Groups fold only in the wide sidebar; a menu search always shows its matches.
              const expanded = !open || !!menuQ || !shut.includes(g.title)
              return (
                <div key={g.title} className="mt-3">
                  {open ? (
                    <button type="button" onClick={() => flip(g.title)} aria-expanded={expanded}
                      className="mx-3 mb-1.5 flex w-[calc(100%-1.5rem)] items-center justify-between rounded-full bg-black/20 px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-300 transition hover:bg-black/30 hover:text-white">
                      {tr(g.title)} {tr('menu')}
                      <span className="flex items-center gap-1.5">
                        {!expanded && <span className="rounded-full bg-water-400/90 px-1.5 text-[9px] font-bold tracking-normal text-navy">{items.length}</span>}
                        <ChevronDown size={13} className={`text-water-400 transition-transform duration-300 ${expanded ? '' : '-rotate-90'}`} />
                      </span>
                    </button>
                  ) : (
                    <div className="mx-4 mb-1.5 h-px bg-white/10" />
                  )}
                  <div className={`grid transition-[grid-template-rows,opacity] duration-300 ease-out ${expanded ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0'}`}>
                  <div className="overflow-hidden">
                  {items.map((n) =>
                    n.soon ? (
                      <HoverTip key={n.to} side="right" disabled={open} label={`${tr(n.label)} · ${tr('soon')}`}>
                      <span
                        className={`flex items-center gap-3 py-2.5 text-sm text-slate-400/60 ${open ? 'px-5' : 'justify-center'}`}>
                        {n.icon}
                        {open && <><span className="flex-1">{tr(n.label)}</span><span className="rounded bg-water-400/80 px-1.5 text-[10px] font-bold text-navy">SOON</span></>}
                      </span>
                      </HoverTip>
                    ) : (
                      <HoverTip key={n.to} side="right" disabled={open} label={tr(n.label)}>
                      <NavLink to={n.to} end={n.end}
                        className={({ isActive }) =>
                          `group relative flex items-center gap-3 py-2.5 text-sm transition-colors duration-200 ${open ? 'px-5' : 'justify-center'} ${
                            isActive ? 'bg-black/25 font-semibold text-white' : 'text-slate-300 hover:bg-white/5 hover:text-white'
                          }`
                        }>
                        {({ isActive }) => (
                          <>
                            <span className={`absolute inset-y-0 left-0 w-[3px] bg-water-400 transition-opacity ${isActive ? 'opacity-100' : 'opacity-0'}`} />
                            <span className={`transition-transform duration-200 group-hover:scale-110 ${isActive ? 'text-water-400' : ''}`}>{n.icon}</span>
                            {open && <><span className="flex-1">{tr(n.label)}</span>{badgeFor(n.badge)}</>}
                          </>
                        )}
                      </NavLink>
                      </HoverTip>
                    ),
                  )}
                  </div>
                  </div>
                </div>
              )
            })}
          </nav>

          {open && (
            <div className="m-3 rounded-lg bg-black/20 p-3 text-[12px]">
              <div className="mb-2 text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-400">{tr('Telemetry')}</div>
              {([
                ['Devices reporting', deviceList.data ? `${devices - silent}/${devices}` : '—', 'bg-emerald-400'],
                ['Sites', summary.data?.sites ?? '—', 'bg-water-400'],
                ['Critical issues', quality.data ? critical : '—', 'bg-red-400'],
              ] as const).map(([k, v, dot]) => (
                <div key={k} className="flex items-center justify-between py-0.5 text-slate-300">
                  <span>{tr(k)}</span>
                  <span className="flex items-center gap-2 font-semibold tabular-nums text-white">{v}<span className={`h-2 w-2 rounded-full ${dot}`} /></span>
                </div>
              ))}
            </div>
          )}
        </aside>

        {/* Content panel */}
        <main className="min-w-0 flex-1 p-3 md:p-4">
          <div className="min-h-full overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
            <div className="flex h-12 items-stretch border-b border-slate-200 bg-slate-50/60">
              <div className="flex items-center gap-2 border-r border-slate-200 bg-white px-5 text-[13px] font-semibold uppercase tracking-wider text-slate-600">
                <span className="text-water-600">{page.icon}</span>
                {tr(page.title)}
              </div>
              <div className="hidden min-w-0 flex-1 items-center gap-2 px-4 text-[13px] text-slate-500 sm:flex">
                <span className="h-2 w-2 shrink-0 animate-glow rounded-full bg-emerald-500" />
                <span className="truncate">JC Nagi Reddy RWS Scheme · Tadipatri</span>
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-2.5">
              <nav className="flex items-center gap-1.5 text-[13px] text-slate-400">
                <Link to="/" className="hover:text-water-600"><Home size={14} /></Link>
                <ChevronRight size={13} />
                <Link to={`/${seg ?? ''}`} className={sub ? 'hover:text-water-600' : 'font-medium text-slate-600'}>{tr(page.title)}</Link>
                {sub && <><ChevronRight size={13} /><span className="font-medium text-slate-600">{decodeURIComponent(sub)}</span></>}
              </nav>
              <form onSubmit={search} className="relative">
                <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr('Search devices…')}
                  className="w-56 rounded-full border border-slate-200 py-1.5 pl-8 pr-3 text-[13px] outline-none transition-[width] focus:w-72 focus:border-water-400 focus:ring-4 focus:ring-water-400/15" />
              </form>
            </div>
            <LocationSync />
            <div key={`${pathname}|${asOf ?? ''}`} className="animate-fade-up px-5 py-6 lg:px-7">
              <ErrorBoundary label="Page" resetKey={pathname}><Outlet /></ErrorBoundary>
            </div>
            <ErrorBoundary label="Ask WaterGrid" compact><AskWaterGrid /></ErrorBoundary>
            <ErrorBoundary label="Alert pop-ups" compact><AlertToasts /></ErrorBoundary>
          </div>
        </main>
      </div>
    </div>
  )
}

function UserMenu() {
  const me = useMe()
  const { signOut } = useAuth()
  const [open, setOpen] = useState(false)
  const [pw, setPw] = useState(false)
  return (
    <div className="relative ml-auto pr-2 lg:ml-0">
      <button type="button" onClick={() => setOpen(!open)} className="flex items-center gap-2.5 rounded-full py-1 pl-1 pr-2 transition hover:bg-white/10">
        <span className="flex h-9 w-9 items-center justify-center rounded-full bg-gradient-to-br from-water-400 to-water-600 text-sm font-bold uppercase ring-2 ring-white/30">
          {me.full_name.slice(0, 1)}
        </span>
        <span className="hidden text-left leading-tight sm:block">
          <b className="block text-sm font-semibold text-white">{me.full_name}</b>
          <span className="block text-[11px] text-water-200">{me.role_name}</span>
        </span>
        <ChevronDown size={14} className="hidden text-slate-300 sm:block" />
      </button>
      {open && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
          <div className="fade-up absolute right-2 top-12 z-50 w-56 overflow-hidden rounded-xl bg-white text-sm text-ink shadow-xl ring-1 ring-slate-200">
            <div className="border-b border-slate-100 px-4 py-3">
              <div className="font-semibold text-navy">{me.full_name}</div>
              <div className="text-xs text-slate-500">@{me.username} · {me.role_name}</div>
            </div>
            <Link to="/profile" onClick={() => setOpen(false)} className="flex w-full items-center gap-2 px-4 py-2.5 hover:bg-slate-50"><span className="w-[15px] text-center">👤</span>{tr('Profile')}</Link>
            <button type="button" onClick={() => { setPw(true); setOpen(false) }} className="flex w-full items-center gap-2 px-4 py-2.5 hover:bg-slate-50"><KeyRound size={15} />{tr('Change password')}</button>
            <button type="button" onClick={signOut} className="flex w-full items-center gap-2 px-4 py-2.5 text-red-600 hover:bg-red-50"><LogOut size={15} />{tr('Sign out')}</button>
          </div>
        </>
      )}
      {pw && createPortal(
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={() => setPw(false)}>
          <div className="fade-up w-full max-w-sm rounded-2xl bg-white p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <h2 className="mb-4 text-lg font-semibold text-navy">{tr('Change password')}</h2>
            <ChangePassword />
          </div>
        </div>,
        document.body,
      )}
    </div>
  )
}

/** Thin bar across the top while a page or chart is waiting for data; appears after a short delay so quick loads don't flicker. */
function TopProgress() {
  const busy = useLoadingCount() > 0
  const [show, setShow] = useState(false)
  useEffect(() => {
    const id = setTimeout(() => setShow(busy), busy ? 150 : 250)
    return () => clearTimeout(id)
  }, [busy])
  return <div className={`top-progress ${show ? 'on' : ''}`} role="progressbar" aria-hidden={!show} aria-label="Loading" />
}
