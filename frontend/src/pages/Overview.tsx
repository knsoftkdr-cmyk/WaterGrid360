import { api } from '../api'
import { Badge, Card, Loading, Notice, PageHeader, Stat } from '../components/ui'
import { useLoad } from '../hooks'

export function Overview() {
  const health = useLoad(api.health)
  const summary = useLoad(api.summary)
  const db = health.data?.database

  return (
    <>
      <PageHeader title="Scheme overview" subtitle="JC Nagi Reddy Rural Water Supply Scheme · Tadipatri, Ananthapur">
        {health.data && <Badge status={health.data.status} />}
      </PageHeader>

      {health.data && !db?.ok && (
        <div className="mb-6">
          <Notice kind="error">
            Database not connected: {db?.error}. Add the Supabase <code>DATABASE_URL</code> to <code>.env</code>, then run{' '}
            <code>python -m app.cli setup</code> in <code>backend/</code>.
          </Notice>
        </div>
      )}
      {db?.ok && !db.migrated && (
        <div className="mb-6">
          <Notice>Database connected but not migrated yet. Run <code>python -m app.cli setup</code>.</Notice>
        </div>
      )}

      {summary.loading ? (
        <Loading />
      ) : summary.data ? (
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
          <Stat label="Sites" value={summary.data.sites} />
          <Stat label="Devices" value={summary.data.devices} />
          <Stat label="Tags" value={summary.data.tags} />
          <Stat label="Stale devices" value={summary.data.stale_devices} tone={summary.data.stale_devices ? 'warn' : 'default'} />
          <Stat label="Open quality issues" value={summary.data.open_quality_issues} tone={summary.data.open_quality_issues ? 'bad' : 'default'} />
        </div>
      ) : null}

      <div className="mt-6 grid gap-4 lg:grid-cols-2">
        <Card title="Platform">
          {health.loading ? (
            <Loading />
          ) : health.error ? (
            <Notice kind="error">API not reachable: {health.error}. Start the backend on port 8000.</Notice>
          ) : (
            <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
              <dt className="text-slate-500">API version</dt>
              <dd>{health.data?.version}</dd>
              <dt className="text-slate-500">Environment</dt>
              <dd>{health.data?.env}</dd>
              <dt className="text-slate-500">PostgreSQL</dt>
              <dd>{db?.postgres ?? '—'}</dd>
              <dt className="text-slate-500">PostGIS</dt>
              <dd>{db?.postgis ?? '—'}</dd>
            </dl>
          )}
        </Card>
        <Card title="Build progress">
          <ol className="space-y-2 text-sm">
            {[
              ['Phase 0 · Project setup', true],
              ['Phase 1 · Asset & tag registry', true],
              ['Phase 2 · Mirrant CSV import', false],
              ['Phase 3 · Data-quality engine', false],
              ['Phase 4 · Command centre', false],
              ['Phase 5 · Incidents & work orders', false],
            ].map(([label, done]) => (
              <li key={label as string} className="flex items-center gap-2">
                <span className={`h-2 w-2 rounded-full ${done ? 'bg-emerald-500' : 'bg-slate-300'}`} />
                <span className={done ? '' : 'text-slate-500'}>{label}</span>
              </li>
            ))}
          </ol>
        </Card>
      </div>
    </>
  )
}
