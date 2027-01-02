import { ProjectDocuments } from '../components/ProjectDocuments'
import { LayoutGrid, List, Search } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, qa, type LatestRow } from '../api'
import { SiteCard } from '../components/SiteCard'
import { SourceRisk } from '../components/SourceRisk'
import { FreshDot, Loading, Notice, PageHeader } from '../components/ui'
import { formatIST, freshness, SITE_TYPE_LABEL, STAGES, timeAgo, useLoad } from '../hooks'

/** The Sites page has two tabs: the site list and the water source risk register. */
export function Sites() {
  const [params, setParams] = useSearchParams()
  const risk = params.get('tab') === 'risk'
  return (
    <>
      <div className="mb-4 flex gap-4 border-b border-slate-200 text-sm font-semibold">
        {[['Sites', false] as const, ['Source risk', true] as const].filter(([label]) => !HIDDEN_TABS.includes(label)).map(([label, value]) => (
          <button key={label} type="button" onClick={() => setParams(value ? { tab: 'risk' } : {})}
            className={`-mb-px border-b-2 px-1 pb-2 ${risk === value ? 'border-water-500 text-ink' : 'border-transparent text-slate-400 hover:text-ink'}`}>
            {label}
          </button>
        ))}
      </div>
      {risk ? <SourceRisk /> : <SiteList />}

      <ProjectDocuments />
    </>
  )
}

function SiteList() {
  const sites = useLoad(api.sites, null, 60_000)
  const latest = useLoad(api.latest, null, 60_000)
  const issues = useLoad(() => qa.issues({ status: 'active' }))
  const [q, setQ] = useState('')
  const [stage, setStage] = useState<string>('all')
  const [view, setView] = useState<'cards' | 'table'>('cards')

  const all = sites.data ?? []
  const bySite = new Map<string, LatestRow[]>()
  for (const r of latest.data ?? []) bySite.set(r.site_code, [...(bySite.get(r.site_code) ?? []), r])
  const issueCount = new Map<string, number>()
  for (const i of issues.data ?? []) if (i.site_code && i.severity !== 'info') issueCount.set(i.site_code, (issueCount.get(i.site_code) ?? 0) + 1)

  const match = (s: (typeof all)[number]) => !q || `${s.name} ${s.code}`.toLowerCase().includes(q.toLowerCase())
  const stages = STAGES.filter((st) => stage === 'all' || st.key === stage)
  const live = all.filter((s) => freshness(s.last_data_at) !== 'none').length

  return (
    <>
      <PageHeader title="Sites" subtitle={`${all.length} sites across the scheme · ${live} sending data · ${all.length - live} awaiting data`}>
        <div className="flex items-center gap-2">
          <label className="relative">
            <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search by name or code"
              className="w-64 rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm outline-none focus:border-water-500 focus:ring-2 focus:ring-water-500/20"
            />
          </label>
          <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5">
            {(['cards', 'table'] as const).map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => setView(v)}
                aria-label={v}
                className={`rounded-md p-1.5 ${view === v ? 'bg-water-400 text-navy' : 'text-slate-400 hover:text-ink'}`}
              >
                {v === 'cards' ? <LayoutGrid size={16} /> : <List size={16} />}
              </button>
            ))}
          </div>
        </div>
      </PageHeader>

      <div className="mb-6 flex flex-wrap gap-2">
        {[{ key: 'all', label: 'Whole scheme', types: [] as string[] }, ...STAGES].map((st) => {
          const n = st.key === 'all' ? all.length : all.filter((s) => st.types.includes(s.site_type)).length
          return (
            <button
              key={st.key}
              type="button"
              onClick={() => setStage(st.key)}
              className={`rounded-full px-3.5 py-1.5 text-xs font-semibold transition ${
                stage === st.key ? 'bg-water-400 text-navy shadow-sm shadow-water-400/40' : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:ring-slate-300'
              }`}
            >
              {st.label} <span className="ml-1 opacity-70">{n}</span>
            </button>
          )
        })}
      </div>

      {sites.loading && !sites.data && <Loading />}
      {sites.error && <Notice kind="error">{sites.error}</Notice>}

      {view === 'cards' ? (
        <div className="space-y-8">
          {stages.map((st, i) => {
            const list = all.filter((s) => st.types.includes(s.site_type) && match(s)).sort((a, b) => a.name.localeCompare(b.name))
            if (!list.length) return null
            return (
              <section key={st.key}>
                <div className="mb-3 flex items-center gap-3">
                  <span className="flex h-6 w-6 items-center justify-center rounded-full bg-slate-100 text-xs font-bold text-slate-600">
                    {STAGES.indexOf(st) + 1 || i + 1}
                  </span>
                  <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-600">{st.label}</h2>
                  <span className="h-px flex-1 bg-slate-200" />
                  <span className="text-xs text-slate-400">{list.length} sites</span>
                </div>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
                  {list.map((s) => (
                    <SiteCard key={s.code} site={s} rows={bySite.get(s.code) ?? []} issues={issueCount.get(s.code) ?? 0} />
                  ))}
                </div>
              </section>
            )
          })}
        </div>
      ) : (
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-3 font-medium">Site</th>
                <th className="px-4 py-3 font-medium">Type</th>
                <th className="px-4 py-3 text-right font-medium">Devices</th>
                <th className="px-4 py-3 text-right font-medium">Tags</th>
                <th className="px-4 py-3 text-right font-medium">Issues</th>
                <th className="px-4 py-3 font-medium">Last data</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {all
                .filter((s) => stages.some((st) => st.types.includes(s.site_type)) && match(s))
                .map((s) => (
                  <tr key={s.code} className="hover:bg-slate-50">
                    <td className="px-4 py-2.5">
                      <Link to={`/sites/${s.code}`} className="flex items-center gap-2 font-medium text-water-700 hover:underline">
                        <FreshDot f={freshness(s.last_data_at)} pulse={false} />
                        {s.name}
                      </Link>
                    </td>
                    <td className="px-4 py-2.5 text-slate-500">{SITE_TYPE_LABEL[s.site_type]}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{s.device_count}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{s.tag_count}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{issueCount.get(s.code) ?? 0}</td>
                    <td className="px-4 py-2.5 text-slate-500" title={formatIST(s.last_data_at)}>{timeAgo(s.last_data_at)}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}

// Tabs hidden for now. To show one again, put // in front of its line.
const HIDDEN_TABS: string[] = [
  'Source risk',
]
