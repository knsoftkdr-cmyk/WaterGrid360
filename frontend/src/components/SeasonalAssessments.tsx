/** Seasonal assessment tab of a water source: pending items, record, review and compare. */
import { useAuth } from '../auth'
import { seasonalApi, type Seasonal, type SeasonalOverview } from '../seasonalApi'
import { WaterQualityComparison } from './WaterQualityComparison'
import { SeasonalCharts } from './SeasonalCharts'
import { AddForm, Field, More, Select, input, link, useAction } from './sourceForms'
import { Badge, Card, Notice } from './ui'

const SEASON = { pre_monsoon: 'Pre-monsoon', post_monsoon: 'Post-monsoon' }
const STATE = { completed: ['Completed', 'ok'], pending: ['Pending', 'due_soon'], overdue: ['Overdue', 'breached'], upcoming: ['Upcoming', 'none'] }
const VERIFY = { scheduled: 'No readings yet', submitted: 'Awaiting review', verified: 'Verified', rejected: 'Rejected: record again' }
const when = (ts: string) => new Date(ts).toLocaleDateString('en-IN', { timeZone: 'Asia/Kolkata' })
const num = (v: string) => (v === '' ? null : Number(v))

export function SeasonalAssessments({ id, data, sensor, done }: { id: string; data: SeasonalOverview; sensor: { label: string } | null; done: () => void }) {
  const { can } = useAuth()
  const open = data.assessments.filter((a) => a.status !== 'verified')
  const completed = data.assessments.filter((a) => a.status === 'verified')
  return (
    <>
    <Card title="Pending assessments">
      <p className="mb-2 text-sm text-slate-500">{sensor ? `Readings from ${sensor.label} are sent for review when each window closes.` : 'No sensor is confirmed (see Overview), so readings are entered by hand.'}</p>
      {open.map((a) => <Row key={a.id} a={a} done={done} />)}
      {!open.length && <p className="text-sm text-slate-500">Nothing pending. Dates come from the approved seasonal calendar (Settings on the source list).</p>}
    </Card>
    <Card title="Seasonal comparison">
      {!data.comparisons.length && <p className="text-sm text-slate-500">Shown once both seasons of a year are verified.</p>}
      {data.comparisons.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-slate-500"><tr>{['Year', 'Pre (MLD)', 'Post (MLD)', 'Change in availability', 'Water level'].map((h) => <th key={h} className="py-1 pr-4 font-medium">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-slate-100">{data.comparisons.map((c) => (
              <tr key={c.year}>
                <td className="py-1.5 pr-4">{c.year}</td><td className="pr-4">{c.pre_mld ?? 'No figure'}</td><td className="pr-4">{c.post_mld ?? 'No figure'}</td>
                <td className="pr-4">{c.change_mld === null ? 'Cannot compare' : `${c.change_mld > 0 ? '+' : ''}${c.change_mld} MLD${c.change_pct === null ? '' : ` (${c.change_pct}%)`}`}</td>
                <td>{c.level_note}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      <SeasonalCharts rows={data.comparisons} />
    </Card>
    <WaterQualityComparison sourceId={id} />
    {completed.length > 0 && <More title={`Completed assessments (${completed.length})`}>{completed.map((a) => <Row key={a.id} a={a} done={done} />)}</More>}
    {can('source.assess') && <More title="Advanced: schedule outside the calendar">
      <AddForm label="Schedule assessment" done={done} save={(v) => seasonalApi.schedule(id, v)}>
        <Field label="Season"><Select name="season" options={Object.entries(SEASON)} /></Field>
        <Field label="Measure from"><input type="date" name="window_start" required className={input} /></Field>
        <Field label="Measure until"><input type="date" name="window_end" required className={input} /></Field>
        <Field label="Due date"><input type="date" name="due_date" required className={input} /></Field>
      </AddForm>
    </More>}
    </>
  )
}

function Row({ a, done }: { a: Seasonal; done: () => void }) {
  const { can, user } = useAuth()
  const { run, error } = useAction(done)
  const open = (a.status === 'scheduled' || a.status === 'rejected') && a.state !== 'upcoming'
  const sensor = a.sensor_reading
  return (
    <div className="border-b border-slate-100 py-2 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-medium">{SEASON[a.season]} {a.year}</span>
        {a.status === 'submitted' ? <Badge status="due_soon" label="Awaiting review" /> : <Badge status={STATE[a.state][1]} label={STATE[a.state][0]} />}
        <span className="text-slate-500">Due {a.due_date} · measure {a.window_start} to {a.window_end}{a.status !== 'submitted' && ` · ${VERIFY[a.status]}`}</span>
      </div>
      {a.data_source && (
        <p className="mt-1">
          {a.data_source === 'sensor' ? 'Sensor' : 'Manual'} · measured {a.measured_at && when(a.measured_at)} · level {a.level === null ? 'not recorded' : `${a.level} ${a.level_unit}`} · availability {a.availability_mld ?? 'not recorded'}{a.availability_mld !== null && ' MLD'} · {a.observations}
          {a.official_ref && ` · Official record ${a.official_ref}: level ${a.official_level ?? '—'}, availability ${a.official_mld ?? '—'}`}
          {a.decision_note && ` · Note: ${a.decision_note}`}{a.decided_by && ` · Reviewed by ${a.decided_by}`}
          {a.filename && <> · <button type="button" className={link} onClick={() => run(() => seasonalApi.file(a.id, a.filename!))}>Evidence file</button></>}
        </p>
      )}
      {error && <Notice kind="error">{error}</Notice>}

      {open && can('source.assess') && <div className="mt-1"><AddForm label="Record readings" done={done} save={(v, form) => {
        const file = (form.elements.namedItem('file') as HTMLInputElement).files?.[0]
        return seasonalApi.submit(a.id, Object.fromEntries(Object.entries(v).filter(([k]) => k !== 'file')), file)
      }}>
        {sensor ? (
          <p className="col-span-full">Sensor reading: <b>{sensor.value} {sensor.unit}</b> measured {when(sensor.ts)} from {sensor.label}. Not yet verified.</p>
        ) : (
          <>
            <p className="col-span-full text-xs text-slate-500">No reliable sensor reading for this window. Enter the measured values.</p>
            <Field label="Measured on"><input type="date" name="measured_on" required min={a.window_start} max={a.window_end} className={input} /></Field>
            <Field label="Water level (if measured)"><input type="number" step="any" name="level" className={input} /></Field>
            <Field label="Level unit"><Select name="level_unit" options={[['m', 'm'], ['ft', 'ft'], ['cm', 'cm']]} /></Field>
            <Field label="Level type"><Select name="level_basis" options={[['height', 'Water height'], ['depth', 'Depth to water']]} /></Field>
          </>
        )}
        <Field label="Water availability (MLD, if known)"><input type="number" step="any" min="0" name="availability_mld" className={input} /></Field>
        <Field label="Record the availability comes from"><input name="availability_ref" className={input} /></Field>
        <Field label="Observations"><input name="observations" required minLength={3} className={input} /></Field>
        <Field label={`Photo or PDF${sensor ? ' (optional)' : ''}`}><input type="file" name="file" required={!sensor} accept="image/jpeg,image/png,image/webp,application/pdf" className={input} /></Field>
      </AddForm></div>}

      {a.status === 'submitted' && can('source.approve') && user?.username !== a.submitted_by && <div className="mt-1"><AddForm label="Review" done={done} save={(v) => seasonalApi.review(a.id, {
        approve: v.decision === 'approve', note: v.note || null, official_ref: v.official_ref || null, official_level: num(v.official_level), official_mld: num(v.official_mld),
      })}>
        <Field label="Decision"><Select name="decision" options={[['', 'Choose'], ['approve', 'Approve and complete'], ['reject', 'Reject']]} /></Field>
        <Field label={`Official record level${a.level_unit ? ` (${a.level_unit})` : ''}`}><input type="number" step="any" name="official_level" className={input} /></Field>
        <Field label="Official record availability (MLD)"><input type="number" step="any" min="0" name="official_mld" className={input} /></Field>
        <Field label="Official record reference"><input name="official_ref" className={input} /></Field>
        <Field label="Note (needed if values differ or on rejection)"><input name="note" className={input} /></Field>
        <p className="col-span-full text-xs text-slate-500">Leave official fields blank if there is no official record. Entered figures are used in comparisons.</p>
      </AddForm></div>}
    </div>
  )
}
