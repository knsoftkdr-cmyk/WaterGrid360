import { useState } from 'react'
import { recon, type MatchRow } from '../api'
import { useAuth } from '../auth'
import { formatIST, useLoad } from '../hooks'
import { tr } from '../i18n'
import { Btn, ErrorLine, Field, Grid, inputCls, useAction, words } from './platform'
import { Card, Kpi, Loading, Notice } from './ui'

const n = (v: number) => Number(v).toLocaleString('en-IN')

/** Task 7: does every source row end up somewhere, and do other sources agree with us? */
export function Reconciliation() {
  const manage = useAuth().can('quality.manage')
  const act = useAction()
  const { data, error } = useLoad(recon.overview, act.version)
  const [open, setOpen] = useState<number | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [source, setSource] = useState('field_register')
  const [tolerance, setTolerance] = useState(2)
  const [started, setStarted] = useState(false)
  if (!data) return error ? <Notice kind="error">{error}</Notice> : <Loading />
  const b = data.balance
  return (
    <div className="space-y-5">
      <ErrorLine>{act.error}</ErrorLine>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <Kpi label="Rows read" value={n(b.rows_read)} hint={`${n(b.files)} ${tr('files')}`} />
        <Kpi label="Rejected" value={n(b.rows_bad)} hint={`${n(b.quarantined)} ${tr('kept for checking')}`} tone={Number(b.quarantine_differs) ? 'bad' : 'default'} />
        <Kpi label="Repeated" value={n(b.rows_duplicate)} hint={`${n(b.rows_conflict)} ${tr('with another value')}`} tone={Number(b.rows_conflict) ? 'warn' : 'default'} />
        <Kpi label="Skipped files" value={n(b.skipped_files)} hint={`${n(b.failed_files)} ${tr('failed')}`} />
        <Kpi label="Stored" value={n(b.rows_stored)} hint="A value is stored only when it changes" />
      </div>
      {Number(b.not_counted) > 0 && <Notice>{n(b.not_counted)} {tr('files were loaded before repeated rows were counted. Run the file check to count them.')}</Notice>}
      {manage && (
        <div className="grid gap-5 lg:grid-cols-2">
          <Card title="Check the original files">
            <p className="mb-3 text-sm text-slate-600">{tr('Compares every Mirrant file with the database: hash, row counts and each value.')}</p>
            <Btn disabled={act.busy || started || !data.files_here} onClick={async () => { if (await act.run(recon.start)) setStarted(true) }}>Start file check</Btn>
            {!data.files_here && <p className="mt-2 text-xs text-slate-500">{tr('The original files are not on this server.')}</p>}
            {started && <div className="mt-3 flex items-center gap-3 text-sm">{tr('Started. The result appears below when it finishes.')} <Btn plain onClick={() => act.run(async () => undefined)}>Refresh</Btn></div>}
          </Card>
          <Card title="Compare with another source">
            <div className="grid items-end gap-3 md:grid-cols-2">
              <Field label="Source"><select className={inputCls} value={source} onChange={(e) => setSource(e.target.value)}><option value="field_register">{tr('Field register')}</option><option value="government_portal">{tr('Government portal')}</option><option value="mirrant_portal">{tr('Mirrant portal')}</option></select></Field>
              <Field label="Allowed difference (%)"><input className={inputCls} type="number" min={0} max={50} step="any" value={tolerance} onChange={(e) => setTolerance(e.target.valueAsNumber)} /></Field>
              <Field label="CSV: date, device_code, tag_code, value"><input type="file" accept=".csv,text/csv" className="text-sm" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field>
              <div><Btn disabled={!file || act.busy || Number.isNaN(tolerance)} onClick={async () => { const r = file && await act.run(() => recon.match(file, source, tolerance)); if (r) setOpen(r.id) }}>Compare</Btn></div>
            </div>
          </Card>
        </div>
      )}
      <Card title="Results">
        <Grid head={['Date', 'Source', 'Rows checked', 'Differences', 'Result', '']} empty="No checks yet.">
          {data.runs.map((r) => (
            <tr key={r.id}><td>{formatIST(r.at)}<div className="text-xs text-slate-500">{r.created_by}</div></td><td>{words(r.source)}</td><td>{n(r.rows_checked)}</td><td>{n(r.mismatches)}</td>
              <td className={r.passed ? 'text-emerald-700' : 'text-red-700'}>{tr(r.passed ? 'Everything matches' : 'Differences found')}</td><td><Btn plain onClick={() => setOpen(open === r.id ? null : r.id)}>Open</Btn></td></tr>
          ))}
        </Grid>
        {open !== null && <Run key={open} id={open} />}
      </Card>
    </div>
  )
}

function Rows({ title, rows }: { title: string; rows?: MatchRow[] }) {
  if (!rows?.length) return null
  return (
    <div><h3 className="mb-2 mt-4 text-sm font-semibold">{tr(title)}</h3>
      <Grid head={['Row', 'Date', 'Device', 'Tag', 'Their value', 'Our value', 'Difference']} empty="">
        {rows.map((r, i) => <tr key={i}><td>{r.row}</td><td>{r.day ?? '-'}</td><td>{r.device}</td><td>{r.tag}</td><td>{r.problem ?? r.value}</td><td>{r.ours ?? '-'}</td><td>{r.gap ?? '-'}</td></tr>)}
      </Grid></div>
  )
}

function Run({ id }: { id: number }) {
  const { data, error } = useLoad(() => recon.run(id), id)
  if (error) return <Notice kind="error">{error}</Notice>
  if (!data) return <Loading />
  const d = data.detail
  return (
    <div className="mt-4 border-t border-slate-100 pt-4">
      {d.counts && <p className="text-sm">{d.counts.matched} {tr('of')} {d.counts.rows} {tr('rows match')}</p>}
      <Rows title="Different" rows={d.different} /><Rows title="We have no reading" rows={d.not_with_us} /><Rows title="Could not be read" rows={d.unreadable} />
      {d.missing_files !== undefined && <p className="mb-3 text-sm">{tr('Missing original files')}: {d.missing_files}</p>}
      {d.problems && <Grid head={['File', 'Check', 'Problem']} empty="No problems.">{d.problems.map((p, i) => <tr key={i}><td className="break-all">{p.file}</td><td>{p.check}</td><td>{p.problem}</td></tr>)}</Grid>}
    </div>
  )
}
