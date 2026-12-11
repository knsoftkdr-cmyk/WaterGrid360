import { NavLink, Outlet } from 'react-router-dom'

const NAV = [
  { to: '/', label: 'Overview', end: true },
  { to: '/sites', label: 'Sites & devices' },
  { to: '/quality', label: 'Data quality', soon: true },
  { to: '/incidents', label: 'Incidents', soon: true },
]

export function Layout() {
  return (
    <div className="flex min-h-full">
      <aside className="hidden w-60 shrink-0 flex-col bg-ink text-slate-300 md:flex">
        <div className="px-5 py-6">
          <div className="text-lg font-semibold text-white">WaterGrid 360</div>
          <div className="mt-0.5 text-xs text-slate-400">JC Nagi Reddy RWS Scheme</div>
        </div>
        <nav className="flex flex-col gap-1 px-3">
          {NAV.map((n) =>
            n.soon ? (
              <span key={n.to} className="flex items-center justify-between rounded-md px-3 py-2 text-sm text-slate-500">
                {n.label}
                <span className="rounded bg-slate-700 px-1.5 py-0.5 text-[10px] uppercase text-slate-300">soon</span>
              </span>
            ) : (
              <NavLink
                key={n.to}
                to={n.to}
                end={n.end}
                className={({ isActive }) =>
                  `rounded-md px-3 py-2 text-sm ${isActive ? 'bg-water-600 text-white' : 'hover:bg-white/5 hover:text-white'}`
                }
              >
                {n.label}
              </NavLink>
            ),
          )}
        </nav>
        <div className="mt-auto px-5 py-4 text-[11px] leading-relaxed text-slate-500">
          Read-only view of Mirrant telemetry. Field control stays with Mirrant SCADA.
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-slate-200 bg-white px-6 py-3 md:hidden">
          <span className="font-semibold">WaterGrid 360</span>
          <nav className="flex gap-3 text-sm">
            <NavLink to="/" end>Overview</NavLink>
            <NavLink to="/sites">Sites</NavLink>
          </nav>
        </header>
        <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-8">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
