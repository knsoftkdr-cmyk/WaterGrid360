import { useState } from 'react'
import { lineage, type LineageTag, type ReportQuery } from '../api'
import { useAuth } from '../auth'
import { fmtNum, formatIST, useLoad } from '../hooks'
import { tr } from '../i18n'
import { Approval, Btn, ErrorLine, Grid, State, inputCls, useAction, words } from './platform'
import { Card, Loading, Notice } from './ui'

/** Task 5: which readings, calculation and files stand behind the report on screen. */
export function LineagePanel({ reportId, query, period, focus, onClose }: { reportId: string; query: ReportQuery; period: { start: string; end: string }; focus: string; onClose: () => void }) {
  const { data, error } = useLoad(() => lineage.report(reportId, query), JSON.stringify([reportId, query]))
  const [q, setQ] = useState('')
  const [tag, setTag] = useState<LineageTag | null>(null)
  const about = (t: LineageTag) => [t.site_name, t.device, t.device_name, t.tag, t.tag_name].join(' ').toLowerCase()
  const near = data?.tags.filter((t) => focus && [t.site_name, t.device, t.device_name].some((n) => n && focus.toLowerCase().includes(n.toLowerCase()))) ?? []
  const base = near.length ? near : data?.tags ?? []
  const list = base.filter((t) => about(t).includes(q.toLowerCase()))
  return (
    <Card title="Where the numbers come from" action={<Btn plain onClick={onClose}>Close</Btn>}>
      {error && <Notice kind="error">{error}</Notice>}
      {!data ? !error && <Loading /> : (
        <div className="space-y-4">
          <p className="text-sm text-slate-600">{near.length > 0 ? tr('Readings of the place in the row you clicked.') : tr('All readings used in this report.')}{data.all_readings && ` ${tr('Some totals also use every reading of the period.')}`}</p>
          {base.length > 8 && <input className={inputCls} type="search" placeholder={tr('Site, device or tag')} aria-label={tr('Search')} value={q} onChange={(e) => setQ(e.target.value)} />}
          <Grid head={['Reading', 'Calculation', 'Source files', '']} empty="This report uses no sensor readings. It comes from records such as incidents.">
            {list.slice(0, 100).map((t) => (
              <tr key={`${t.device}-${t.tag}`} className={tag === t ? 'bg-water-50' : ''}><td>{t.tag_name}{t.unit && ` (${t.unit})`}<div className="text-xs text-slate-500">{t.site_name}, {t.device}</div></td>
                <td>{t.method.map(words).join('; ')}</td><td>{t.files.length}</td><td><Btn plain onClick={() => setTag(tag === t ? null : t)}>Open</Btn></td></tr>
            ))}
          </Grid>
          {tag && <TagDay key={`${tag.device}-${tag.tag}`} t={tag} period={period} />}
        </div>
      )}
    </Card>
  )
}

function TagDay({ t, period }: { t: LineageTag; period: { start: string; end: string } }) {
  const { data, error } = useLoad(() => lineage.tag(t.device, t.tag, period.start, period.end), `${t.device}-${t.tag}-${period.start}-${period.end}`)
  const [at, setAt] = useState<string | null>(null)
  if (error) return <Notice kind="error">{error}</Notice>
  if (!data) return <Loading />
  const s = data.summary
  return (
    <div className="space-y-3 border-t border-slate-100 pt-4 text-sm">
      <h3 className="font-semibold">{data.tag.name}</h3>
      <p>{tr('Stored readings')}: {s.n}, {tr('good')}: {s.used}. {tr('Sum')} {fmtNum(s.total)}, {tr('average')} {fmtNum(s.mean)}, {tr('lowest')} {fmtNum(s.low)}, {tr('highest')} {fmtNum(s.high)}</p>
      <ul className="space-y-1 text-slate-600">{data.files.map((f) => <li key={f.id} className="break-all">{f.file_name} <span className="font-mono text-xs text-slate-500" title={f.file_sha256}>SHA-256 {f.file_sha256.slice(0, 12)}…</span></li>)}</ul>
      {data.cut && <p className="text-xs text-slate-500">{tr('Showing the first 500 readings.')}</p>}
      <div className="max-h-80 overflow-auto">
        <Grid head={['Time', 'Value', 'Marks', '']} empty="No readings in this period.">
          {data.rows.map((r) => <tr key={r.ts}><td>{formatIST(r.ts)}</td><td>{r.value}</td><td>{r.flags.join(', ') || '-'}</td><td><Btn plain onClick={() => setAt(r.ts)}>Source row</Btn></td></tr>)}
        </Grid>
      </div>
      {at && <SourceRow key={at} device={t.device} tag={t.tag} at={at} />}
    </div>
  )
}

function SourceRow({ device, tag, at }: { device: string; tag: string; at: string }) {
  const { data, error } = useLoad(() => lineage.reading(device, tag, at), at)
  if (error) return <Notice kind="error">{error}</Notice>
  if (!data) return <Loading />
  return (
    <Notice><b>{formatIST(data.ts)}: {data.value} {data.unit}</b>
      {data.files.length === 0 && <div>{tr('No source file is recorded for this time.')}</div>}
      {data.files.map((f) => <div key={f.file_sha256} className="mt-1 break-all">{f.file_name}: {f.source_row.found ? <>{tr('row')} {f.source_row.row}, <code>{f.source_row.text}</code></> : tr(f.source_row.why ?? '')}</div>)}
      {data.correction && <div className="mt-1">{tr('Corrected by')} {data.correction.resolved_by}: {data.correction.raw}</div>}
    </Notice>
  )
}

/** Frozen reports and their approval. */
export function Snapshots() {
  const act = useAction()
  const { data, error } = useLoad(lineage.snapshots, act.version)
  const [open, setOpen] = useState<string | null>(null)
  if (!data?.length) return error ? <ErrorLine>{error}</ErrorLine> : null
  const row = data.find((s) => s.ref === open)
  return (
    <Card title="Saved report versions" className="mt-6">
      <Grid head={['Ref', 'Report', 'Saved', 'State', '']} empty="">
        {data.map((s) => <tr key={s.ref}><td className="whitespace-nowrap">{s.ref}</td><td>{s.title}</td><td>{formatIST(s.created_at)}<div className="text-xs text-slate-500">{s.created_by}</div></td><td><State value={s.state} /></td><td><Btn plain onClick={() => setOpen(open === s.ref ? null : s.ref)}>Open</Btn></td></tr>)}
      </Grid>
      {row && <SnapshotView key={row.ref} id={row.ref} flow={row.workflow_ref} onChanged={() => act.run(async () => undefined)} />}
    </Card>
  )
}

function SnapshotView({ id, flow, onChanged }: { id: string; flow: string; onChanged: () => void }) {
  const { data, error } = useLoad(() => lineage.snapshot(id), id)
  if (error) return <Notice kind="error">{error}</Notice>
  if (!data) return <Loading />
  return (
    <div className="mt-4 grid gap-6 border-t border-slate-100 pt-4 xl:grid-cols-[1fr_340px]">
      <div className="min-w-0 space-y-4 text-sm">
        {data.intact ? <p className="text-emerald-700">{tr('Unchanged since it was saved.')} <span className="font-mono text-xs text-slate-500">{data.sha256.slice(0, 16)}…</span></p> : <Notice kind="error">{tr('This saved version does not match its hash. Do not use it.')}</Notice>}
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-3">{data.result.kpis.map((k) => <div key={k.label}><dt className="text-xs text-slate-500">{k.label}</dt><dd className="font-semibold">{k.value ?? '-'} {k.value !== null && k.unit}</dd></div>)}</dl>
        {data.result.tables.map((t) => (
          <div key={t.title}><h3 className="mb-1 font-semibold">{t.title}</h3>
            <Grid head={t.columns.map((c) => c.label)} empty="No rows for this period.">{t.rows.map((r, i) => <tr key={i}>{t.columns.map((c) => <td key={c.key}>{r[c.key] ?? '-'}</td>)}</tr>)}</Grid></div>
        ))}
      </div>
      <Approval flowRef={flow} onChanged={onChanged} />
    </div>
  )
}

export function FreezeButton({ reportId, query, disabled }: { reportId: string; query: ReportQuery; disabled: boolean }) {
  const { can } = useAuth()
  const act = useAction()
  const [ref, setRef] = useState('')
  if (!can('workflow.start')) return null
  return (
    <span className="inline-flex flex-col">
      <Btn plain disabled={disabled || act.busy} onClick={async () => { const s = await act.run(() => lineage.freeze(reportId, query)); if (s) setRef(s.ref) }}>Send for publishing</Btn>
      {ref && <span className="mt-1 text-xs text-emerald-700">{tr('Saved as')} {ref}</span>}
      {act.error && <span role="alert" className="mt-1 max-w-52 text-xs text-red-700">{act.error}</span>}
    </span>
  )
}
