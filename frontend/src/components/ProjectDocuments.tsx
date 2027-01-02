/** Project Documents on the Sites page: DPR versions and approved-versus-revised cost comparison. */
import { useState, type FormEvent } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { session } from '../api'
import { formatIST, useLoad } from '../hooks'
import { Badge, Card, Notice } from './ui'

type Value = { id: string; kind: string; name: string; value: string; unit: string | null; page: number | null; quote: string | null; source: string; edited_by: string | null }
type Version = { id: string; dpr_id: string; scheme_id: string; title: string; version: number; status: 'draft' | 'submitted' | 'approved' | 'rejected'; extraction_note: string | null; created_by: string; created_at: string; submitted_by: string | null; reviewed_by: string | null; review_note: string | null; files: { id: string; kind: string; filename: string; uploaded_by: string; uploaded_at: string }[]; values: Value[] }
type Rule = { scheme_id: string; item_pct: number; total_pct: number; contingency_pct: number; rule_reference: string }
type Data = { schemes: { id: string; name: string }[]; versions: Version[]; rules: Rule[]; can: { prepare: boolean; approve: boolean; name: string } }
type Row = { key: string; name: string; approved: number | null; revised: number | null; difference: number | null; percent: number | null; issue: string | null; exceeds: boolean; justification: string | null }
type Cmp = { rows: Row[]; approved_total: number | null; revised_total: number | null; difference: number | null; percent: number | null; contingency: Record<'approved' | 'revised', { amount: number | null; percent: number | null }>; assumptions: { name: string; approved: string | null; revised: string | null }[]; flags: string[]; unexplained: string[] }
type Run = (fn: () => Promise<unknown>) => Promise<void>

const STATUS = { draft: ['Draft', 'none'], submitted: ['Awaiting approval', 'due_soon'], approved: ['Approved', 'ok'], rejected: ['Rejected', 'breached'] } as const
const KIND: Record<string, string> = { parameter: 'Scheme parameter', assumption: 'Design assumption', cost: 'Component cost', contingency: 'Contingency' }
const input = 'mt-1 block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm'
const primary = 'rounded-lg bg-navy px-3.5 py-2 text-[13px] font-semibold text-white disabled:opacity-50'
const secondary = 'rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[13px] text-slate-700'
const money = (v: number | null) => (v === null ? 'Not available' : `₹${v.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`)
const pct = (v: number | null) => (v === null ? '—' : `${v > 0 ? '+' : ''}${v}%`)

async function call(path: string, method = 'GET', body?: unknown, file?: File) {
  const res = await fetch(`/api/v1/maintenance/dpr${path}`, { method, body: file ?? (body ? JSON.stringify(body) : undefined), headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': file ? file.type || 'application/octet-stream' : 'application/json' } })
  if (res.ok) return res
  const d = (await res.json().catch(() => ({}))).detail
  throw new Error(typeof d === 'string' ? d : `Request failed (${res.status})`)
}
const form = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); return Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string> }

export function ProjectDocuments() {
  const [version, setVersion] = useState(0)
  const [tab, setTab] = useState<'dpr' | 'cost'>('dpr')
  const [scheme, setScheme] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const { data: d, error: failed } = useLoad(() => call('').then((r) => r.json() as Promise<Data>), `dpr-${version}`)
  if (!d) return failed ? <Notice kind="error">{failed}</Notice> : null
  const sid = scheme || d.schemes[0]?.id
  const versions = d.versions.filter((v) => v.scheme_id === sid)
  const run: Run = async (fn) => {
    setError(''); setBusy(true)
    try { await fn() } catch (e) { setError((e as Error).message) }
    setBusy(false); setVersion((v) => v + 1)
  }

  return (
    <Card className="mt-6" title="Project Documents" action={d.schemes.length > 1 && <select aria-label="Scheme" className={secondary} value={sid} onChange={(e) => setScheme(e.target.value)}>{d.schemes.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}>
      <div className="space-y-3 text-[13px]">
        <div className="flex gap-2">{([['dpr', 'DPR Management'], ['cost', 'Cost Comparison']] as const).map(([k, l]) => <button key={k} type="button" aria-pressed={tab === k} className={tab === k ? primary : secondary} onClick={() => setTab(k)}>{l}</button>)}</div>
        {error && <Notice kind="error">{error}</Notice>}
        {tab === 'dpr' ? <Documents d={d} sid={sid} versions={versions} run={run} busy={busy} /> : <Comparison key={`${sid}-${version}`} d={d} sid={sid} versions={versions} run={run} />}
      </div>
    </Card>
  )
}

function Documents({ d, sid, versions, run, busy }: { d: Data; sid: string; versions: Version[]; run: Run; busy: boolean }) {
  const [open, setOpen] = useState('')
  const [editing, setEditing] = useState<{ vid: string; row?: Value } | null>(null)
  const download = async (id: string, name: string) => {
    const url = URL.createObjectURL(await (await call(`/files/${id}`)).blob())
    Object.assign(document.createElement('a'), { href: url, download: name }).click()
    URL.revokeObjectURL(url)
  }
  const docs = [...new Set(versions.map((v) => v.dpr_id))]
  return (
    <>
      {d.can.prepare && (
        <form className="grid gap-2 rounded-lg border border-slate-200 p-3 sm:grid-cols-3" onSubmit={(e) => {
          const el = e.currentTarget
          const v = form(e)
          const file = new FormData(el).get('file') as File
          void run(async () => { await call(`/files?kind=dpr&scheme_id=${sid}&title=${encodeURIComponent(v.title)}&filename=${encodeURIComponent(file.name)}`, 'POST', undefined, file); el.reset() })
        }}>
          <label>Document title<input name="title" required minLength={3} list="dpr-titles" className={input} /><datalist id="dpr-titles">{[...new Set(versions.map((v) => v.title))].map((t) => <option key={t} value={t} />)}</datalist></label>
          <label>DPR (PDF)<input name="file" type="file" accept="application/pdf" required className={input} /></label>
          <div className="self-end"><button className={primary} disabled={busy}>{busy ? 'Reading…' : 'Upload DPR'}</button></div>
          <p className="col-span-full text-slate-500">Using an existing title adds a new version.</p>
        </form>
      )}
      {!docs.length && <p className="text-slate-500">No project documents for this scheme yet.</p>}
      {docs.map((doc) => {
        const all = versions.filter((v) => v.dpr_id === doc)
        return (
          <div key={doc} className="rounded-lg border border-slate-200 p-3">
            <p className="font-semibold text-ink">{all[0].title}</p>
            <p className="text-slate-500">Version History</p>
            {all.map((v) => (
              <div key={v.id} className="border-t border-slate-100 py-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="flex-1">Version {v.version} · uploaded by {v.created_by}, {formatIST(v.created_at)}{v.reviewed_by && ` · reviewed by ${v.reviewed_by}`}{v.review_note && `: ${v.review_note}`}</span>
                  <Badge status={STATUS[v.status][1]} label={STATUS[v.status][0]} />
                  <button type="button" className={secondary} aria-expanded={open === v.id} onClick={() => { setOpen(open === v.id ? '' : v.id); setEditing(null) }}>View Document</button>
                </div>
                {open === v.id && (
                  <div className="mt-2 space-y-2 rounded-lg bg-slate-50 p-3">
                    {v.files.map((f) => <button key={f.id} type="button" className="block underline" onClick={() => void run(() => download(f.id, f.filename))}>{f.kind.toUpperCase()}: {f.filename} · {f.uploaded_by}, {formatIST(f.uploaded_at)}</button>)}
                    {v.extraction_note && <p className="text-slate-500">{v.extraction_note}</p>}
                    <div className="overflow-x-auto"><table className="w-full text-[12px]"><thead className="text-left text-slate-500"><tr>{['Type', 'Name', 'Value', 'Source', ''].map((h) => <th key={h} className="pr-3">{h}</th>)}</tr></thead>
                      <tbody>{v.values.map((x) => (
                        <tr key={x.id} className="border-t border-slate-200 align-top">
                          <td className="py-1 pr-3">{KIND[x.kind]}</td><td className="pr-3">{x.name}</td><td className="pr-3">{x.value} {x.unit}</td>
                          <td className="pr-3 text-slate-500">{x.page && `p. ${x.page} `}{x.quote ? `“${x.quote}”` : `entered by ${x.edited_by}`}</td>
                          <td className="whitespace-nowrap">{v.status === 'draft' && d.can.prepare && <><button type="button" className="underline" onClick={() => setEditing({ vid: v.id, row: x })}>Edit</button> <button type="button" className="ml-2 text-red-700 underline" onClick={() => window.confirm(`Remove ${x.name}?`) && void run(() => call(`/versions/${v.id}/values/${x.id}`, 'DELETE'))}>Remove</button></>}</td>
                        </tr>
                      ))}</tbody></table></div>
                    {!v.values.length && <p className="text-slate-500">No values recorded.</p>}
                    {editing?.vid === v.id && (
                      <form key={editing.row?.id ?? 'new'} className="grid gap-2 sm:grid-cols-5" onSubmit={(e) => { const x = form(e); void run(async () => { await call(`/versions/${v.id}/values${editing.row ? `/${editing.row.id}` : ''}`, editing.row ? 'PUT' : 'POST', { ...x, unit: x.unit || null, page: x.page ? Number(x.page) : null }); setEditing(null) }) }}>
                        <label>Type<select name="kind" defaultValue={editing.row?.kind ?? 'cost'} className={input}>{Object.entries(KIND).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
                        <label>Name<input name="name" required minLength={2} defaultValue={editing.row?.name} className={input} /></label>
                        <label>Value<input name="value" required defaultValue={editing.row?.value} className={input} /></label>
                        <label>Unit (INR, lakh, crore…)<input name="unit" defaultValue={editing.row?.unit ?? ''} className={input} /></label>
                        <label>Page<input name="page" type="number" min="1" defaultValue={editing.row?.page ?? ''} className={input} /></label>
                        <div className="col-span-full flex gap-2"><button className={primary}>Save value</button><button type="button" className={secondary} onClick={() => setEditing(null)}>Cancel</button></div>
                      </form>
                    )}
                    {v.status === 'draft' && d.can.prepare && (
                      <div className="flex flex-wrap gap-2">
                        <button type="button" className={secondary} onClick={() => setEditing({ vid: v.id })}>Add value</button>
                        {(['drawing', 'supporting'] as const).map((k) => <label key={k} className={`${secondary} cursor-pointer`}>Add {k === 'drawing' ? 'drawing' : 'supporting document'}<input type="file" accept="application/pdf,image/jpeg,image/png" className="sr-only" onChange={(e) => { const f = e.target.files?.[0]; if (f) void run(() => call(`/files?kind=${k}&version_id=${v.id}&filename=${encodeURIComponent(f.name)}`, 'POST', undefined, f)) }} /></label>)}
                        <button type="button" className={primary} onClick={() => window.confirm('Submit this version? It cannot be edited afterwards.') && void run(() => call(`/versions/${v.id}/submit`, 'POST', {}))}>Submit for approval</button>
                      </div>
                    )}
                    {v.status === 'submitted' && d.can.approve && ![v.created_by, v.submitted_by].includes(d.can.name) && (
                      <div className="flex gap-2">
                        <button type="button" className={primary} onClick={() => window.confirm(`Approve version ${v.version}?`) && void run(() => call(`/versions/${v.id}/review`, 'POST', { approve: true }))}>Approve</button>
                        <button type="button" className={secondary} onClick={() => { const note = window.prompt('Why is it rejected?'); if (note) void run(() => call(`/versions/${v.id}/review`, 'POST', { approve: false, note })) }}>Reject</button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )
      })}
    </>
  )
}

function Comparison({ d, sid, versions, run }: { d: Data; sid: string; versions: Version[]; run: Run }) {
  const approved = versions.filter((v) => v.status === 'approved')
  const [base, setBase] = useState(approved[approved.length > 1 ? 1 : 0]?.id ?? '')
  const doc = versions.find((v) => v.id === base)?.dpr_id
  const [picked, setPicked] = useState('')
  const others = versions.filter((v) => v.id !== base && v.dpr_id === doc && v.status !== 'rejected')
  const revised = others.find((v) => v.id === picked) ?? others[0]
  const { data: c, error } = useLoad(() => (base && revised ? call(`/compare?base=${base}&revised=${revised.id}`).then((r) => r.json() as Promise<Cmp>) : Promise.resolve(null)), `cmp-${base}-${revised?.id}`)
  const rule = d.rules.find((r) => r.scheme_id === sid)
  const justify = (name: string) => { const text = window.prompt(`Justification for ${name}`); if (text && revised) void run(() => call(`/versions/${revised.id}/justifications`, 'POST', { name, text })) }
  const label = (v: Version) => `${v.title} v${v.version} (${STATUS[v.status][0]})`
  const chart = c?.rows.filter((r) => r.approved !== null && r.revised !== null && !r.issue).map((r) => ({ name: r.name, Approved: r.approved! / 100000, Revised: r.revised! / 100000 }))

  return (
    <>
      <p className="text-slate-600">{rule ? `Permitted: component ±${rule.item_pct}%, total ±${rule.total_pct}%, contingency ${rule.contingency_pct}% · ${rule.rule_reference}` : 'No permissible-deviation rule is configured.'}</p>
      {d.can.approve && (
        <details><summary className="cursor-pointer text-water-700">Set deviation rule</summary>
          <form className="mt-2 grid gap-2 sm:grid-cols-4" onSubmit={(e) => { const v = form(e); void run(() => call(`/rules/${sid}`, 'PUT', { ...v, item_pct: Number(v.item_pct), total_pct: Number(v.total_pct), contingency_pct: Number(v.contingency_pct) })) }}>
            {([['item_pct', 'Component %', rule?.item_pct], ['total_pct', 'Total %', rule?.total_pct], ['contingency_pct', 'Contingency %', rule?.contingency_pct]] as const).map(([k, l, v]) => <label key={k}>{l}<input name={k} type="number" step="any" min="0" required defaultValue={v} className={input} /></label>)}
            <label>Approved rule or order<input name="rule_reference" required minLength={3} defaultValue={rule?.rule_reference} className={input} /></label>
            <div><button className={primary}>Save rule</button></div>
          </form>
        </details>
      )}
      {!approved.length ? <p className="text-slate-500">Approve a DPR version first, then upload the revised DPR under the same title.</p> : (
        <div className="grid gap-2 sm:grid-cols-2">
          <label>Approved DPR<select className={input} value={base} onChange={(e) => setBase(e.target.value)}>{approved.map((v) => <option key={v.id} value={v.id}>{label(v)}</option>)}</select></label>
          <label>Revised DPR<select className={input} value={revised?.id ?? ''} onChange={(e) => setPicked(e.target.value)}>{others.map((v) => <option key={v.id} value={v.id}>{label(v)}</option>)}</select></label>
        </div>
      )}
      {error && <Notice kind="error">{error}</Notice>}
      {c && (
        <>
          <dl className="grid gap-3 sm:grid-cols-3">
            {[['Approved Cost', money(c.approved_total)], ['Revised Cost', money(c.revised_total)], ['Total Deviation', `${money(c.difference)} (${pct(c.percent)})`]].map(([k, v]) => <div key={k} className="rounded-lg border border-slate-200 p-3"><dt className="text-slate-500">{k}</dt><dd className="text-lg font-semibold text-ink">{v}</dd></div>)}
          </dl>
          {c.flags.map((f) => <p key={f} className="text-amber-700">⚠ {f}</p>)}
          {c.unexplained.filter((k) => k.startsWith('(')).map((k) => <button key={k} type="button" className={secondary} onClick={() => justify(k)}>Justify {k.slice(1, -1)}</button>)}
          <div className="overflow-x-auto"><table className="w-full text-[12px]"><thead className="text-left text-slate-500"><tr>{['Component', 'Approved', 'Revised', 'Difference', 'Deviation', 'Review'].map((h) => <th key={h} className="pr-3">{h}</th>)}</tr></thead>
            <tbody>{c.rows.map((r) => (
              <tr key={r.key} className={`border-t border-slate-100 align-top ${r.exceeds || r.issue ? 'bg-amber-50' : ''}`}>
                <td className="py-1.5 pr-3">{r.name}</td><td className="pr-3">{money(r.approved)}</td><td className="pr-3">{money(r.revised)}</td><td className="pr-3">{money(r.difference)}</td><td className="pr-3">{pct(r.percent)}</td>
                <td>{r.exceeds ? 'Exceeds limit' : r.issue ?? ''}{r.justification && <div className="text-slate-500">{r.justification}</div>}{(r.exceeds || r.issue) && d.can.prepare && revised && ['draft', 'submitted'].includes(revised.status) && <button type="button" className="ml-1 underline" onClick={() => justify(r.key)}>Justify</button>}</td>
              </tr>
            ))}</tbody></table></div>
          <p>Contingency: approved {money(c.contingency.approved.amount)} ({pct(c.contingency.approved.percent)}) · revised {money(c.contingency.revised.amount)} ({pct(c.contingency.revised.percent)})</p>
          {c.assumptions.length > 0 && <div><p className="font-semibold text-ink">Changed design assumptions</p>{c.assumptions.map((a) => <p key={a.name}>{a.name}: {a.approved ?? 'not stated'} → {a.revised ?? 'not stated'}</p>)}</div>}
          {!!chart?.length && (
            <figure><figcaption className="font-semibold text-ink">Approved versus revised (₹ lakh)</figcaption>
              <ResponsiveContainer width="100%" height={240}><BarChart data={chart}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="name" /><YAxis width={60} /><Tooltip formatter={(v) => `₹${v} lakh`} /><Legend /><Bar dataKey="Approved" fill="#94A3B8" /><Bar dataKey="Revised" fill="#2563EB" /></BarChart></ResponsiveContainer>
            </figure>
          )}
        </>
      )}
    </>
  )
}
