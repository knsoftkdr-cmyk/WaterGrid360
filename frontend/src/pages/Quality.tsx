import { DataQualityCard } from '../components/AiCards'
import { Reconciliation } from '../components/Reconciliation'
import { Btn, ErrorLine, useAction } from '../components/platform'
import { AlertOctagon, AlertTriangle, CheckCircle2, Download, FileWarning, Gauge, Info, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { download, qa, recon, type Issue, type RejectedRow } from '../api'
import { useAuth, usePeople } from '../auth'
import { TrendChart } from '../components/TrendChart'
import { Badge, Card, Kpi, Loading, Notice, PageHeader } from '../components/ui'
import { fmtNum, formatIST, useLoad } from '../hooks'

const SEV_ICON = {
  critical: <AlertOctagon size={15} className="text-red-600" />,
  warning: <AlertTriangle size={15} className="text-amber-600" />,
  info: <Info size={15} className="text-water-600" />,
}
const SEV_STYLE: Record<string, string> = {
  critical: 'bg-red-50 text-red-700 ring-red-600/20',
  warning: 'bg-amber-50 text-amber-700 ring-amber-600/20',
  info: 'bg-water-50 text-water-700 ring-water-600/20',
}



function detailText(v: unknown): string {
  if (v === null || v === undefined) return '—'
  if (typeof v === 'number') return fmtNum(v)
  if (typeof v === 'string' && /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}/.test(v)) return formatIST(v.replace(' ', 'T'))
  if (Array.isArray(v)) return v.map(detailText).join(' … ')
  return String(v)
}

// ---------------------------------------------------------------- issue drawer
function IssueDrawer({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: () => void }) {
  const [version, setVersion] = useState(0)
  const issue = useLoad(() => qa.issue(id), `${id}/${version}`)
  const { can } = useAuth()
  const { people, nameOf } = usePeople()
  const [assignee, setAssignee] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const i = issue.data

  async function act(action: string) {
    setErr(null)
    if (action === 'assign' && !assignee) return setErr('Choose who should own this issue.')
    setBusy(true)
    try {
      await qa.act(id, { action, assigned_to: assignee || undefined, note: note.trim() || undefined })
      setNote('')
      setVersion((v) => v + 1)
      onChanged()
    } catch (e) {
      setErr((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-ink/30 backdrop-blur-[2px]" onClick={onClose}>
      <aside className="flex h-full w-full max-w-2xl flex-col overflow-y-auto bg-white shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="sticky top-0 z-10 flex items-start justify-between gap-4 border-b border-slate-200 bg-white px-6 py-4">
          {i ? (
            <div>
              <div className="flex items-center gap-2">
                <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${SEV_STYLE[i.severity]}`}>
                  {SEV_ICON[i.severity]} {i.severity}
                </span>
                <Badge status={i.status === 'open' ? 'stale' : i.status === 'resolved' ? 'ok' : 'none'} label={i.status} />
                <span className="font-mono text-xs text-slate-400">{i.rule_code}</span>
              </div>
              <h2 className="mt-1.5 text-lg font-semibold">{i.rule_name}</h2>
              <p className="text-sm text-slate-500">
                {i.site_code ? <Link to={`/sites/${i.site_code}`} className="text-water-700 hover:underline">{i.site_name}</Link> : 'Unmapped'}
                {' · '}{i.device_name}{i.tag_name && <> · <b className="font-medium text-ink">{i.tag_name}</b></>}
              </p>
            </div>
          ) : <div />}
          <button type="button" onClick={onClose} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-ink" aria-label="Close">
            <X size={18} />
          </button>
        </div>

        {!i ? <Loading /> : (
          <div className="space-y-5 px-6 py-5">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-2 rounded-xl bg-slate-50 p-4 text-sm">
              <dt className="text-slate-500">First seen in data</dt><dd>{formatIST(i.started_at)}</dd>
              <dt className="text-slate-500">Last seen in data</dt><dd>{formatIST(i.ended_at)}</dd>
              {Object.entries(i.detail).filter(([k]) => k !== 'batch_id').map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-slate-500">{k.replace(/_/g, ' ')}</dt>
                  <dd className="break-all font-medium tabular-nums">{detailText(v)}{k.includes('seen') && i.unit ? ` ${i.unit}` : ''}</dd>
                </div>
              ))}
              <dt className="text-slate-500">Owner</dt><dd>{i.assigned_to ?? <span className="text-slate-400">unassigned</span>}</dd>
            </dl>

            {i.tag_code && i.device_code && (
              <div>
                <div className="mb-2 flex items-center justify-between">
                  <h3 className="text-sm font-semibold">Evidence: {i.tag_name}</h3>
                  <button type="button" onClick={() => download(qa.exportUrl(i.device_code!, i.tag_code!, 24 * 60), `${i.tag_code}.csv`).catch((e) => setErr(e.message))}
                    className="inline-flex items-center gap-1 text-xs text-water-700 hover:underline">
                    <Download size={13} /> CSV
                  </button>
                </div>
                <TrendChart deviceCode={i.device_code} tagCode={i.tag_code} height={220} />
              </div>
            )}

            {!can('quality.acknowledge') ? (
              <p className="rounded-xl border border-slate-200 p-4 text-xs text-slate-500">Your role can view data quality issues but not change them.</p>
            ) : (
            <div className="rounded-xl border border-slate-200 p-4">
              <h3 className="mb-3 text-sm font-semibold">Triage</h3>
              {i.assigned_to && <p className="mb-2 text-xs text-slate-500">Owner: <b className="text-ink">{nameOf(i.assigned_to)}</b></p>}
              {can('quality.manage') && (
                <label className="block text-xs text-slate-500">Assign to
                  <select value={assignee} onChange={(e) => setAssignee(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-ink outline-none focus:border-water-500">
                    <option value="">Choose a person…</option>
                    {people.filter((p) => p.role !== 'viewer').map((p) => <option key={p.username} value={p.username}>{p.full_name} ({p.role})</option>)}
                  </select>
                </label>
              )}
              <label className="mt-3 block text-xs text-slate-500">Note
                <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} placeholder="What was checked or done"
                  className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-ink outline-none focus:border-water-500" />
              </label>
              {err && <div className="mt-2 text-sm text-red-600">{err}</div>}
              <div className="mt-3 flex flex-wrap gap-2">
                {can('quality.manage') && <button disabled={busy} onClick={() => act('assign')} className="rounded-lg bg-water-400 px-3 py-1.5 text-sm font-semibold text-navy transition hover:brightness-95 disabled:opacity-50">Assign</button>}
                {i.status === 'open' && <button disabled={busy} onClick={() => act('acknowledge')} className="rounded-lg border border-slate-200 px-3 py-1.5 text-sm font-medium hover:bg-slate-50 disabled:opacity-50">Acknowledge</button>}
                {i.status !== 'resolved' && can('quality.manage') && <button disabled={busy} onClick={() => act('resolve')} className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-sm font-medium text-emerald-700 hover:bg-emerald-100 disabled:opacity-50">Resolve</button>}
                {i.status !== 'resolved' && can('incident.create') && <Link to={`/incidents?issue=${i.id}`} className="rounded-lg bg-navy px-3 py-1.5 text-sm font-semibold text-white transition hover:bg-water-600">Create incident</Link>}
                {i.status === 'resolved' && can('quality.manage') && <button disabled={busy} onClick={() => act('reopen')} className="rounded-lg border border-slate-200 px-3 py-1.5 text-sm font-medium hover:bg-slate-50 disabled:opacity-50">Reopen</button>}
              </div>
            </div>
            )}

            <div>
              <h3 className="mb-2 text-sm font-semibold">History</h3>
              <ol className="relative space-y-3 border-l border-slate-200 pl-4">
                {(i.events ?? []).map((e, n) => (
                  <li key={n} className="text-sm">
                    <span className="absolute -left-[5px] mt-1.5 h-2.5 w-2.5 rounded-full bg-water-500" />
                    <div><b className="font-medium">{e.action}</b> <span className="text-slate-500">by {nameOf(e.actor)}</span></div>
                    <div className="text-xs text-slate-400">{formatIST(e.at)}</div>
                    {e.note && <div className="mt-0.5 text-slate-600">{e.note}</div>}
                  </li>
                ))}
              </ol>
            </div>
          </div>
        )}
      </aside>
    </div>
  )
}

// ---------------------------------------------------------------- tabs
function IssuesTab({ refreshKey, onChanged }: { refreshKey: number; onChanged: () => void }) {
  const [params, setParams] = useSearchParams()
  const severity = params.get('severity') ?? ''
  const rule = params.get('rule') ?? ''
  const status = params.get('status') ?? 'active'
  const open = params.get('issue')
  const issues = useLoad(() => qa.issues({ status: status === 'all' ? '' : status, severity, rule }), `${severity}/${rule}/${status}/${refreshKey}`)
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params)
    if (v) p.set(k, v); else p.delete(k)
    setParams(p, { replace: true })
  }
  const rules = useMemo(() => [...new Set((issues.data ?? []).map((i) => i.rule_code))].sort(), [issues.data])

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        {['', 'critical', 'warning', 'info'].map((s) => (
          <button key={s} type="button" onClick={() => set('severity', s)}
            className={`rounded-full px-3 py-1 text-xs font-semibold ring-1 ring-inset transition ${severity === s ? 'bg-water-400 text-navy ring-water-400' : 'bg-white text-slate-600 ring-slate-200 hover:ring-slate-300'}`}>
            {s || 'All severities'}
          </button>
        ))}
        <select value={rule} onChange={(e) => set('rule', e.target.value)} className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs">
          <option value="">All rules</option>
          {(rule && !rules.includes(rule) ? [rule, ...rules] : rules).map((r) => <option key={r} value={r}>{r}</option>)}
        </select>
        <select value={status} onChange={(e) => set('status', e.target.value)} className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs">
          <option value="active">Open + acknowledged</option>
          <option value="open">Open</option>
          <option value="acknowledged">Acknowledged</option>
          <option value="resolved">Resolved</option>
          <option value="all">All</option>
        </select>
        <span className="ml-auto text-xs text-slate-400">{issues.data?.length ?? 0} issues</span>
      </div>
      {issues.loading && !issues.data ? <Loading /> : issues.error ? <Notice kind="error">{issues.error}</Notice> : (
        <div className="overflow-hidden rounded-xl border border-slate-200">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-2.5 font-medium">Issue</th>
                <th className="px-4 py-2.5 font-medium">Where</th>
                <th className="px-4 py-2.5 font-medium">Status</th>
                <th className="px-4 py-2.5 font-medium">Owner</th>
                <th className="px-4 py-2.5 font-medium">Last seen</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(issues.data ?? []).map((i: Issue) => (
                <tr key={i.id} onClick={() => set('issue', i.id)} className="cursor-pointer hover:bg-water-50/50">
                  <td className="px-4 py-2.5">
                    <div className="flex items-center gap-2 font-medium">{SEV_ICON[i.severity]}{i.rule_name}</div>
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="text-ink">{i.site_name ?? '—'}</div>
                    <div className="text-xs text-slate-500">{i.tag_name ?? i.device_name}</div>
                  </td>
                  <td className="px-4 py-2.5"><Badge status={i.status === 'open' ? 'stale' : i.status === 'resolved' ? 'ok' : 'none'} label={i.status} /></td>
                  <td className="px-4 py-2.5 text-slate-600">{i.assigned_to ?? <span className="text-slate-300">—</span>}</td>
                  <td className="px-4 py-2.5 text-xs text-slate-500">{formatIST(i.ended_at ?? i.started_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open && <IssueDrawer id={open} onClose={() => set('issue', '')} onChanged={onChanged} />}
    </>
  )
}

function CompletenessTab() {
  const rows = useLoad(qa.completeness)
  if (rows.loading) return <Loading />
  if (rows.error) return <Notice kind="error">{rows.error}</Notice>
  return (
    <div className="overflow-hidden rounded-xl border border-slate-200">
      <table className="w-full text-sm">
        <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
          <tr>
            <th className="px-4 py-2.5 font-medium">Site · tag</th>
            <th className="w-1/3 px-4 py-2.5 font-medium">Completeness</th>
            <th className="px-4 py-2.5 text-right font-medium">Gaps</th>
            <th className="px-4 py-2.5 text-right font-medium">Missing h</th>
            <th className="px-4 py-2.5 font-medium">Period</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.data!.map((r) => {
            const c = Number(r.completeness)
            return (
              <tr key={`${r.device_code}/${r.tag_code}`}>
                <td className="px-4 py-2"><Link to={`/sites/${r.site_code}`} className="text-water-700 hover:underline">{r.site_name}</Link><div className="text-xs text-slate-500">{r.name}</div></td>
                <td className="px-4 py-2">
                  <div className="flex items-center gap-2">
                    <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100">
                      <div className={`h-full rounded-full ${c >= 98 ? 'bg-emerald-500' : c >= 90 ? 'bg-amber-500' : 'bg-red-500'}`} style={{ width: `${c}%` }} />
                    </div>
                    <span className="w-14 text-right text-xs font-semibold tabular-nums">{c.toFixed(1)}%</span>
                  </div>
                </td>
                <td className="px-4 py-2 text-right tabular-nums">{r.gaps}</td>
                <td className="px-4 py-2 text-right tabular-nums">{Number(r.missing_hours).toFixed(1)}</td>
                <td className="px-4 py-2 text-xs text-slate-500">{formatIST(r.first_ts)} → {formatIST(r.last_ts)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function RejectedTab({ onChanged }: { onChanged: () => void }) {
  const [version, setVersion] = useState(0)
  const rows = useLoad(() => qa.rejected(), version)
  const { can } = useAuth()
  const [editing, setEditing] = useState<RejectedRow | null>(null)
  const [ts, setTs] = useState('')
  const [value, setValue] = useState('')
  const [err, setErr] = useState<string | null>(null)

  async function run(fn: () => Promise<unknown>) {
    setErr(null)
    try {
      await fn()
      setEditing(null)
      setVersion((v) => v + 1)
      onChanged()
    } catch (e) {
      setErr((e as Error).message)
    }
  }

  if (rows.loading && !rows.data) return <Loading />
  if (rows.error) return <Notice kind="error">{rows.error}</Notice>
  const byFile = new Map<string, RejectedRow[]>()
  for (const r of rows.data!) byFile.set(r.file_name, [...(byFile.get(r.file_name) ?? []), r])

  return (
    <div className="space-y-4">
      <Notice>
        Rows Mirrant sent that could not be loaded. The raw text is kept as evidence. A correction loads a value flagged
        <b> CORRECTED</b>, so it stays separate from direct readings.
      </Notice>
      <div className="flex items-center gap-3">
        {err && <span className="text-sm text-red-600">{err}</span>}
      </div>
      {[...byFile.entries()].map(([file, list]) => (
        <Card key={file} title={<span className="font-mono normal-case tracking-normal">{file}</span>}
          action={<span className="text-xs text-slate-500">{list.length} rows · {list.filter((r) => r.status === 'open').length} open</span>}>
          <div className="max-h-72 overflow-y-auto">
            <table className="w-full text-sm">
              <tbody className="divide-y divide-slate-100">
                {list.slice(0, 200).map((r) => (
                  <tr key={r.id}>
                    <td className="w-14 py-1.5 text-xs text-slate-400">#{r.row_no}</td>
                    <td className="py-1.5 font-mono text-xs">{r.raw}</td>
                    <td className="py-1.5"><span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-semibold text-slate-600">{r.reason_code}</span></td>
                    <td className="py-1.5 text-right">
                      {r.status !== 'open' ? (
                        <span className="text-xs text-slate-500">{r.status}{r.corrected_value !== null && ` → ${r.corrected_value}`} · {r.resolved_by}</span>
                      ) : !can('quality.manage') ? (
                        <span className="text-xs text-slate-400">open</span>
                      ) : editing?.id === r.id ? (
                        <span className="inline-flex items-center gap-1">
                          <input type="datetime-local" step={30} value={ts} onChange={(e) => setTs(e.target.value)} className="rounded border border-slate-200 px-1 py-0.5 text-xs" title="IST" />
                          <input value={value} onChange={(e) => setValue(e.target.value)} placeholder="value" className="w-20 rounded border border-slate-200 px-1 py-0.5 text-xs" />
                          <button className="rounded bg-water-400 px-2 py-0.5 text-xs font-semibold text-navy" onClick={() => run(() => qa.replay(r.id, { ts: `${ts.length === 16 ? `${ts}:00` : ts}+05:30`, value: Number(value) }))}>Load</button>
                          <button className="px-1 text-xs text-slate-500" onClick={() => setEditing(null)}>Cancel</button>
                        </span>
                      ) : (
                        <span className="inline-flex gap-2 text-xs">
                          {r.tag_code && <button className="text-water-700 hover:underline" onClick={() => { setEditing(r); setTs(''); setValue('') }}>Correct</button>}
                          <button className="text-slate-500 hover:underline" onClick={() => run(() => qa.ignore(r.id, { note: 'source value not recoverable' }))}>Ignore</button>
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {list.length > 200 && <div className="pt-2 text-xs text-slate-400">Showing 200 of {list.length}.</div>}
          </div>
        </Card>
      ))}
    </div>
  )
}

function ImportsTab() {
  const rows = useLoad(qa.imports)
  if (rows.loading) return <Loading />
  if (rows.error) return <Notice kind="error">{rows.error}</Notice>
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200">
      <table className="w-full text-sm">
        <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
          <tr>
            <th className="px-3 py-2.5 font-medium">Source file</th>
            <th className="px-3 py-2.5 font-medium">Mapped to</th>
            <th className="px-3 py-2.5 text-right font-medium">Read</th>
            <th className="px-3 py-2.5 text-right font-medium">Stored</th>
            <th className="px-3 py-2.5 text-right font-medium">Rejected</th>
            <th className="px-3 py-2.5 font-medium">SHA-256</th>
            <th className="px-3 py-2.5 font-medium">Versions</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.data!.map((b) => (
            <tr key={b.id} className={b.status === 'skipped' ? 'bg-amber-50/40' : ''}>
              <td className="px-3 py-2 font-mono text-xs">{b.file_name}</td>
              <td className="px-3 py-2 text-xs">
                {b.status === 'skipped' ? <span className="text-amber-700">skipped: {b.skipped_reason}</span> : <span className="font-mono">{b.device_code} / {b.tag_code}</span>}
              </td>
              <td className="px-3 py-2 text-right tabular-nums">{b.rows_read?.toLocaleString('en-IN')}</td>
              <td className="px-3 py-2 text-right tabular-nums">{b.rows_loaded?.toLocaleString('en-IN')}</td>
              <td className={`px-3 py-2 text-right tabular-nums ${b.rows_bad ? 'font-semibold text-red-600' : ''}`}>{b.rows_bad}</td>
              <td className="px-3 py-2 font-mono text-[11px] text-slate-400" title={b.file_sha256}>{b.file_sha256.slice(0, 12)}…</td>
              <td className="px-3 py-2 text-[11px] text-slate-500">{b.parser_version} · {b.schema_version?.slice(0, 4)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const TABS = [
  { key: 'issues', label: 'Issues' },
  { key: 'completeness', label: 'Completeness' },
  { key: 'rejected', label: 'Rejected rows' },
  { key: 'imports', label: 'Import lineage' },
  { key: 'reconciliation', label: 'Reconciliation' },
]

export function Quality() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') ?? 'issues'
  const [refreshKey, setRefreshKey] = useState(0)
  const summary = useLoad(qa.summary, refreshKey)
  const s = summary.data
  const { can } = useAuth()
  const check = useAction()
  const [checking, setChecking] = useState(false)
  const sev = (k: string) => s?.by_severity.find((x) => x.severity === k)?.n ?? 0
  useEffect(() => { document.title = 'Data quality · WaterGrid 360' }, [])

  return (
    <>
      <PageHeader
        title="Data quality"
        subtitle={s?.completeness.as_of ? <>Evaluated against data up to <b className="font-medium text-ink">{formatIST(s.completeness.as_of)}</b> · rules from the Telemetry Quality spec</> : 'Quality checks on imported Mirrant telemetry'}
      >
        {can('quality.manage') && (checking
          ? <Btn plain onClick={() => { setChecking(false); setRefreshKey((k) => k + 1) }}>Check started. Refresh</Btn>
          : <Btn plain disabled={check.busy} onClick={async () => { if (await check.run(recon.runQuality)) setChecking(true) }}>Run check now</Btn>)}
      </PageHeader>
      <ErrorLine>{check.error}</ErrorLine>
      {summary.error && <Notice kind="error">{summary.error}</Notice>}
      {s && (
        <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-5">
          <Kpi icon={<AlertOctagon size={16} />} label="Critical" value={sev('critical')} tone={sev('critical') ? 'bad' : 'good'} hint="open issues" />
          <Kpi icon={<AlertTriangle size={16} />} label="Warnings" value={sev('warning')} tone={sev('warning') ? 'warn' : 'good'} hint="open issues" />
          <Kpi icon={<Gauge size={16} />} label="Completeness" value={`${s.completeness.avg ?? '—'}%`} hint={`${s.completeness.below_95} of ${s.completeness.tags} tags below 95%`} />
          <Kpi icon={<FileWarning size={16} />} label="Rejected rows" value={s.rejected.open.toLocaleString('en-IN')} hint={`of ${s.rejected.total.toLocaleString('en-IN')} kept as evidence`} />
          <Kpi icon={<CheckCircle2 size={16} />} label="Files imported" value={`${s.imports.done}/${s.imports.files}`} hint={`${Number(s.imports.rows_read).toLocaleString('en-IN')} rows read`} />
        </div>
      )}

      <DataQualityCard refreshKey={refreshKey} />

      <div className="mb-5 flex gap-1 border-b border-slate-200">
        {TABS.map((t) => (
          <button key={t.key} type="button" onClick={() => setParams({ tab: t.key }, { replace: true })}
            className={`-mb-px border-b-2 px-4 py-2.5 text-sm font-medium transition ${tab === t.key ? 'border-water-600 text-water-700' : 'border-transparent text-slate-500 hover:text-ink'}`}>
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'issues' && <IssuesTab refreshKey={refreshKey} onChanged={() => setRefreshKey((k) => k + 1)} />}
      {tab === 'completeness' && <CompletenessTab />}
      {tab === 'rejected' && <RejectedTab onChanged={() => setRefreshKey((k) => k + 1)} />}
      {tab === 'imports' && <ImportsTab />}
      {tab === 'reconciliation' && <Reconciliation />}
    </>
  )
}
