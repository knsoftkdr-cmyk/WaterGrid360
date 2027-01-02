import { useRef, useState, type FormEvent } from 'react'
import { master, type AreaLoad } from '../api'
import { useAuth } from '../auth'
import { Btn, ErrorLine, Field, Grid, inputCls, useAction, words } from '../components/platform'
import { Card, Loading, Notice, PageHeader } from '../components/ui'
import { useLoad } from '../hooks'
import { tr } from '../i18n'

const LEVELS = ['state', 'district', 'mandal', 'gram_panchayat', 'village', 'habitation']
const blank = { level: 'state', code: '', name: '', name_te: '', lgd_code: '', parent_code: '' }

/** Task 4: the official list of places. One LGD code can belong to only one place of a level. */
export function MasterData() {
  const manage = useAuth().can('assets.manage')
  const act = useAction()
  const { data, error } = useLoad(master.areas, act.version)
  const [f, setF] = useState(blank)
  const [file, setFile] = useState<File | null>(null)
  const [check, setCheck] = useState<AreaLoad | null>(null)
  const [level, setLevel] = useState('')
  const [saved, setSaved] = useState('')
  const form = useRef<HTMLDivElement>(null)
  const placed = data?.sites.filter((s) => s.area_code).length ?? 0
  const save = async (e: FormEvent) => {
    e.preventDefault()
    setSaved('')
    if (await act.run(() => master.save({ ...f, name_te: f.name_te || null, lgd_code: f.lgd_code || null, parent_code: f.parent_code || null }))) { setSaved(f.name); setF({ ...blank, level: f.level, parent_code: f.parent_code }) }
  }
  const load = async (dry: boolean) => { if (file) setCheck((await act.run(() => master.load(file, dry))) ?? null) }
  const input = (k: keyof typeof blank, label: string, required = false, pattern?: string) => (
    <Field label={label}><input className={inputCls} required={required} pattern={pattern} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>)
  return (
    <>
      <PageHeader title="Villages & places" subtitle="The official list of places, and which village each pump house and tank belongs to" />
      <ErrorLine>{act.error || error}</ErrorLine>
      <div className="space-y-5">
        {manage && (
          <div ref={form} className="grid scroll-mt-20 gap-5 xl:grid-cols-2">
            <Card title="Add many places from a file" className="order-2">
              <p className="mb-3 text-sm text-slate-600">{tr('Use this when you have the full village list in Excel. Save it as CSV with these columns')}: <code className="text-xs">level, code, name, name_te, lgd_code, parent_code</code></p>
              <p className="mb-3 text-sm text-slate-600">{tr('Check file only looks for mistakes. Nothing is stored until you press Save all.')}</p>
              <div className="flex flex-wrap items-center gap-2">
                <input type="file" accept=".csv,text/csv" aria-label={tr('CSV file')} className="text-sm" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setCheck(null) }} />
                <Btn plain disabled={!file || act.busy} onClick={() => load(true)}>Check file</Btn>
                <Btn disabled={!check || check.problem_count > 0 || check.saved || act.busy} onClick={() => load(false)}>Save all</Btn>
              </div>
              {check && <div className="mt-3"><Notice kind={check.problem_count ? 'warn' : 'info'}>{check.saved ? tr('Saved') : tr('Checked')}: {check.rows} {tr('rows')}, {check.new} {tr('new')}, {check.updated} {tr('already stored')}, {check.problem_count} {tr('problems')}</Notice></div>}
              {check && check.problems.length > 0 && <Grid head={['Row', 'Code', 'Problem']} empty="">{check.problems.map((p, i) => <tr key={i}><td>{p.row}</td><td>{p.code}</td><td>{p.problem}</td></tr>)}</Grid>}
            </Card>
            <Card title={data?.areas.some((a) => a.code === f.code) ? 'Correct this place' : 'Add one place'}>
              {saved && <div role="status" className="mb-3"><Notice>{tr('Saved')}: {saved}</Notice></div>}
              <form onSubmit={save} className="grid items-end gap-3 md:grid-cols-2">
                <Field label="What kind of place?"><select className={inputCls} value={f.level} onChange={(e) => setF({ ...f, level: e.target.value })}>{LEVELS.map((l) => <option key={l} value={l}>{words(l)}</option>)}</select></Field>
                {input('name', 'Name', true)}{input('code', 'Short code, different for each place (for example AP)', true)}{input('name_te', 'Name in Telugu (optional)')}{input('lgd_code', 'LGD code, numbers only (optional)', false, '[0-9]{1,10}')}
                {f.level !== 'state' && <Field label="Which place is it inside?"><select required className={inputCls} value={f.parent_code} onChange={(e) => setF({ ...f, parent_code: e.target.value })}><option value="">{tr(data?.areas.length ? 'Select' : 'Add the state first')}</option>
                  {data?.areas.filter((a) => LEVELS.indexOf(a.level) < LEVELS.indexOf(f.level)).map((a) => <option key={a.code} value={a.code}>{a.name} ({words(a.level)})</option>)}</select></Field>}
                <div><Btn type="submit" disabled={act.busy}>Save</Btn></div>
              </form>
            </Card>
          </div>
        )}
        {!data ? !error && <Loading /> : (
          <>
            <Card title="Places" action={<select aria-label={tr('Level')} className="rounded border border-slate-200 bg-white px-2 py-1 text-xs" value={level} onChange={(e) => setLevel(e.target.value)}><option value="">{tr('All levels')}</option>{LEVELS.map((l) => <option key={l} value={l}>{words(l)}</option>)}</select>}>
              {data.without_lgd > 0 && <p className="mb-3 text-sm text-amber-700">{data.without_lgd} {tr('places have no LGD code yet.')}</p>}
              <Grid head={['Name', 'Kind', 'Short code', 'LGD code', 'Inside', 'Sites', '']} empty="No places yet. Add the state first.">
                {data.areas.filter((a) => !level || a.level === level).slice(0, 500).map((a) => (
                  <tr key={a.id}><td>{a.name}{a.name_te && <div className="text-xs text-slate-500">{a.name_te}</div>}</td><td>{words(a.level)}</td><td>{a.code}</td><td>{a.lgd_code ?? '-'}</td><td>{a.parent_name ?? '-'}</td><td>{a.sites}</td>
                    <td>{manage && <Btn plain onClick={() => { setF({ level: a.level, code: a.code, name: a.name, name_te: a.name_te ?? '', lgd_code: a.lgd_code ?? '', parent_code: a.parent_code ?? '' }); setSaved(''); form.current?.scrollIntoView({ behavior: 'smooth' }) }}>Edit</Btn>}</td></tr>
                ))}
              </Grid>
            </Card>
            <Card title="Which village is each site in?">
              <p className="mb-3 text-sm text-slate-600">{placed} / {data.sites.length} {tr('sites have a village.')} {data.areas.length === 0 && tr('Add places first, then you can choose them here.')}</p>
              <Grid head={['Site', 'Type', 'Village']} empty="No sites.">
                {data.sites.map((s) => (
                  <tr key={s.code}><td>{s.name}</td><td>{words(s.site_type)}</td>
                    <td>{manage && data.areas.length > 0 ? (
                      <select aria-label={`${tr('Place')}: ${s.name}`} className={inputCls} value={s.area_code ?? ''} onChange={(e) => act.run(() => master.siteArea(s.code, e.target.value || null))}>
                        <option value="">{tr('Not set')}</option>{data.areas.map((a) => <option key={a.code} value={a.code}>{a.name} ({words(a.level)})</option>)}</select>
                    ) : s.area_name ?? tr('Not set')}</td></tr>
                ))}
              </Grid>
            </Card>
          </>
        )}
      </div>
    </>
  )
}
