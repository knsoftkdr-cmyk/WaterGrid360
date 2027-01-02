/** Contractors, warranties and AMCs, inside Preventive maintenance. Service rounds are ordinary maintenance schedules. */
import { useState, type FormEvent, type ReactNode } from 'react'
import { session } from '../api'
import { formatIST, useLoad } from '../hooks'
import { Badge, Card, Loading, Notice } from './ui'

type Perf = { completed: number; pending: number; overdue: number; sla_percent: number | null; measured: number }
type Contractor = { id: string; name: string; contact_person: string; phone: string; email: string | null; active: boolean; performance: Perf }
type Asset = { code: string; name: string; schedule_id: string | null; schedule: string | null; next_due: string | null; active: boolean | null; waiting: boolean }
type Contract = { id: string; ref: string; kind: 'amc' | 'warranty'; number: string; contractor_id: string; contractor: string; start_date: string; end_date: string; dlp_end: string | null; responsibilities: string | null; frequency_days: number | null; amount: number | null; sla_days: number; sla_terms: string | null; officer: string; renews: string | null; renewed: boolean; state: 'active' | 'expiring' | 'expired' | 'upcoming'; assets: Asset[]; documents: { id: string; filename: string; uploaded_by: string; uploaded_at: string }[] }
type Visit = { ref: string; contract: string; contractor: string; technician: string; visit_at: string; asset: string | null; work: string; outcome: string; review_status: string; performed_by: string; spare_refs: string[]; files: { id: string; filename: string }[] }
type Data = { contractors: Contractor[]; contracts: Contract[]; visits: Visit[]; summary: { active: number; upcoming: number; overdue: number; expiring: number }; options: { devices: { code: string; name: string; site: string }[]; officers: { username: string; full_name: string }[]; spares: { ref: string; name: string; quantity: number }[] }; can: { manage: boolean; work: boolean } }
type Panel = { kind: 'contractor'; row?: Contractor } | { kind: 'contract'; renews?: Contract } | { kind: 'visit'; contract: Contract; asset: Asset } | { kind: 'import' } | null

const input = 'mt-1 block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm'
const primary = 'rounded-lg bg-navy px-3.5 py-2 text-[13px] font-semibold text-white disabled:opacity-50'
const secondary = 'rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[13px] text-slate-700'
const STATE = { active: ['Active', 'ok'], expiring: ['Expiring soon', 'due_soon'], expired: ['Expired', 'breached'], upcoming: ['Not started', 'none'] } as const

async function call(path: string, method = 'GET', body?: unknown, file?: File) {
  const res = await fetch(`/api/v1/maintenance${path}`, { method, body: file ?? (body ? JSON.stringify(body) : undefined),
    headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': file ? file.type || 'application/octet-stream' : 'application/json' } })
  if (res.ok) return res
  const d = (await res.json().catch(() => ({}))).detail
  throw new Error(typeof d === 'string' ? d : d?.[0] ? `${d[0].loc?.[1] ?? 'Value'}: ${d[0].msg}` : `Request failed (${res.status})`)
}
async function save(path: string, name: string) {
  const url = URL.createObjectURL(await (await call(path)).blob())
  Object.assign(document.createElement('a'), { href: url, download: name }).click()
  URL.revokeObjectURL(url)
}

export function Contractors() {
  const [version, setVersion] = useState(0)
  const [tab, setTab] = useState<'contractors' | 'contracts' | 'history'>('contracts')
  const [panel, setPanel] = useState<Panel>(null)
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('')
  const [open, setOpen] = useState('')
  const [error, setError] = useState('')
  const { data: d, error: failed } = useLoad(() => call('/contracts').then((r) => r.json() as Promise<Data>), `contracts-${version}`, 60_000)
  if (!d) return failed ? <Notice kind="error">{failed}</Notice> : <Loading />

  const run = async (fn: () => Promise<unknown>) => {
    setError('')
    try { await fn(); setPanel(null) } catch (e) { setError((e as Error).message) }
    setVersion((v) => v + 1)
  }
  const has = (...t: (string | null)[]) => t.join(' ').toLowerCase().includes(search.toLowerCase())
  const contractors = d.contractors.filter((c) => has(c.name, c.contact_person, c.phone) && (!filter || (filter === 'active') === c.active))
  const contracts = d.contracts.filter((c) => has(c.ref, c.number, c.contractor, ...c.assets.map((a) => a.name)) && (!filter || c.state === filter || c.kind === filter))
  const visits = d.visits.filter((v) => has(v.ref, v.contractor, v.technician, v.asset) && (!filter || v.review_status === filter))
  const filters = { contractors: [['active', 'Active'], ['inactive', 'Deactivated']], contracts: [['amc', 'AMC'], ['warranty', 'Warranty'], ['expiring', 'Expiring soon'], ['expired', 'Expired']], history: [['submitted', 'Awaiting approval'], ['approved', 'Approved'], ['rejected', 'Rejected']] }[tab]

  return (
    <div className="space-y-4">
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {([['Active Contracts', d.summary.active], ['Upcoming Services (7 days)', d.summary.upcoming], ['Overdue Services', d.summary.overdue], ['Expiring Contracts', d.summary.expiring]] as const).map(([k, n]) => (
          <div key={k} className="rounded-xl border border-slate-200 bg-white p-4"><dt className="text-[13px] text-slate-500">{k}</dt><dd className={`text-2xl font-semibold ${k === 'Overdue Services' && n ? 'text-red-700' : 'text-ink'}`}>{n}</dd></div>
        ))}
      </dl>
      <div className="flex flex-wrap items-center gap-2">
        {([['contractors', 'Contractors'], ['contracts', 'Contracts'], ['history', 'Service History']] as const).map(([k, label]) => (
          <button key={k} type="button" aria-pressed={tab === k} className={tab === k ? primary : secondary} onClick={() => { setTab(k); setFilter(''); setPanel(null) }}>{label}</button>
        ))}
        <input aria-label="Search" placeholder="Search…" value={search} onChange={(e) => setSearch(e.target.value)} className="min-w-40 flex-1 rounded-lg border border-slate-200 px-3 py-2 text-sm" />
        <select aria-label="Filter" value={filter} onChange={(e) => setFilter(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2 text-sm"><option value="">All</option>{filters.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        {d.can.manage && tab !== 'history' && <>
          <button type="button" className={primary} onClick={() => setPanel({ kind: tab === 'contractors' ? 'contractor' : 'contract' })}>Add</button>
          <button type="button" className={secondary} onClick={() => setPanel({ kind: 'import' })}>Import Excel</button>
        </>}
      </div>
      {error && <Notice kind="error">{error}</Notice>}

      {panel?.kind === 'contractor' && (
        <Form key={panel.row?.id ?? 'new'} title={panel.row ? `Edit ${panel.row.name}` : 'Add contractor'} close={() => setPanel(null)}
          submit={(v) => run(() => call(panel.row ? `/contracts/contractors/${panel.row.id}` : '/contracts/contractors', panel.row ? 'PUT' : 'POST', { ...v, email: v.email || null, active: panel.row?.active ?? true }))}>
          <label>Company name<input name="name" required minLength={2} defaultValue={panel.row?.name} className={input} /></label>
          <label>Contact person<input name="contact_person" required minLength={2} defaultValue={panel.row?.contact_person} className={input} /></label>
          <label>Phone<input name="phone" required pattern="[0-9+() \-]{7,20}" defaultValue={panel.row?.phone} className={input} /></label>
          <label>Email<input name="email" type="email" defaultValue={panel.row?.email ?? ''} className={input} /></label>
        </Form>
      )}
      {panel?.kind === 'contract' && <ContractForm key={panel.renews?.id ?? 'new'} d={d} renews={panel.renews} run={run} close={() => setPanel(null)} />}
      {panel?.kind === 'visit' && <VisitForm key={panel.asset.schedule_id} d={d} contract={panel.contract} asset={panel.asset} run={run} close={() => setPanel(null)} />}
      {panel?.kind === 'import' && <Import kind={tab === 'contractors' ? 'contractors' : 'contracts'} run={run} close={() => setPanel(null)} />}

      {tab === 'contractors' && (
        <Card title="Contractors">
          {!contractors.length && <p className="text-sm text-slate-500">No contractors to show.</p>}
          {contractors.map((c) => (
            <div key={c.id} className="flex flex-wrap items-center gap-2 border-b border-slate-100 py-2.5 text-[13px]">
              <div className="min-w-56 flex-1"><b className="text-ink">{c.name}</b><p className="text-slate-500">{c.contact_person} · {c.phone}{c.email && ` · ${c.email}`}</p>
                <p className="text-slate-500">Visits: {c.performance.completed} completed · {c.performance.pending} pending · {c.performance.overdue} overdue · SLA {c.performance.sla_percent === null ? 'not yet measurable' : `${c.performance.sla_percent}% of ${c.performance.measured}`}</p></div>
              <Badge status={c.active ? 'ok' : 'none'} label={c.active ? 'Active' : 'Deactivated'} />
              {d.can.manage && <>
                <button type="button" className={secondary} onClick={() => setPanel({ kind: 'contractor', row: c })}>Edit</button>
                <button type="button" className={secondary} onClick={() => window.confirm(`${c.active ? 'Deactivate' : 'Reactivate'} ${c.name}?`) && void run(() => call(`/contracts/contractors/${c.id}`, 'PUT', { name: c.name, contact_person: c.contact_person, phone: c.phone, email: c.email, active: !c.active }))}>{c.active ? 'Deactivate' : 'Reactivate'}</button>
              </>}
            </div>
          ))}
        </Card>
      )}

      {tab === 'contracts' && (
        <Card title="Contracts">
          {!contracts.length && <p className="text-sm text-slate-500">No contracts to show.</p>}
          {contracts.map((c) => (
            <div key={c.id} className="border-b border-slate-100 py-2.5 text-[13px]">
              <div className="flex flex-wrap items-center gap-2">
                <div className="min-w-56 flex-1"><b className="text-ink">{c.ref} · {c.contractor}</b><p className="text-slate-500">{c.kind === 'amc' ? 'AMC' : 'Warranty'} {c.number} · {c.start_date} to {c.end_date} · {c.assets.length} asset(s)</p></div>
                <Badge status={c.renewed ? 'none' : STATE[c.state][1]} label={c.renewed ? 'Renewed' : STATE[c.state][0]} />
                <button type="button" className={secondary} aria-expanded={open === c.id} onClick={() => setOpen(open === c.id ? '' : c.id)}>View Details</button>
              </div>
              {open === c.id && (
                <div className="mt-2 space-y-1 rounded-lg bg-slate-50 p-3 text-slate-700">
                  <p>Responsible officer: {c.officer}{c.frequency_days && ` · service every ${c.frequency_days} days`}{c.amount !== null && ` · contract amount ₹${c.amount}`}</p>
                  <p>SLA: visits may be {c.sla_days} day(s) late{c.sla_terms && ` · ${c.sla_terms}`}</p>
                  {c.dlp_end && <p>Defect liability until {c.dlp_end}</p>}
                  {c.responsibilities && <p>Responsibilities: {c.responsibilities}</p>}
                  {c.renews && <p>Renews {d.contracts.find((x) => x.id === c.renews)?.ref}</p>}
                  {c.assets.map((a) => (
                    <p key={a.code} className="flex flex-wrap items-center gap-2"><span className="flex-1">{a.name} ({a.code}){a.schedule && ` · ${a.schedule} · next ${a.next_due}${a.waiting ? ' · awaiting approval' : ''}${a.active ? '' : ' · stopped'}`}</span>
                      {d.can.work && a.schedule_id && a.active && !a.waiting && !c.renewed && <button type="button" className={secondary} onClick={() => setPanel({ kind: 'visit', contract: c, asset: a })}>Record visit</button>}</p>
                  ))}
                  {c.documents.map((x) => <button key={x.id} type="button" className="block underline" onClick={() => void save(`/contracts/documents/${x.id}`, x.filename).catch((e: Error) => setError(e.message))}>{x.filename} · {x.uploaded_by}, {formatIST(x.uploaded_at)}</button>)}
                  {d.can.manage && <div className="flex flex-wrap items-center gap-2 pt-1">
                    <label className={`${secondary} cursor-pointer`}>Upload document<input type="file" accept="application/pdf,image/jpeg,image/png" className="sr-only" onChange={(e) => { const f = e.target.files?.[0]; if (f) void run(() => call(`/contracts/${c.id}/documents?filename=${encodeURIComponent(f.name)}`, 'POST', undefined, f)) }} /></label>
                    {!c.renewed && <button type="button" className={secondary} onClick={() => setPanel({ kind: 'contract', renews: c })}>Renew</button>}
                  </div>}
                </div>
              )}
            </div>
          ))}
        </Card>
      )}

      {tab === 'history' && (
        <Card title="Service History">
          {!visits.length && <p className="text-sm text-slate-500">No service visits recorded yet.</p>}
          {visits.map((v) => (
            <div key={v.ref} className="border-b border-slate-100 py-2.5 text-[13px]">
              <div className="flex flex-wrap items-center gap-2"><b className="flex-1 text-ink">{v.ref} · {v.asset} · {v.contractor} ({v.contract})</b>
                <Badge status={v.review_status === 'approved' ? 'ok' : v.review_status === 'submitted' ? 'due_soon' : 'breached'} label={v.review_status === 'submitted' ? 'Awaiting approval' : v.review_status} /></div>
              <p className="text-slate-500">{formatIST(v.visit_at)} · technician {v.technician} · recorded by {v.performed_by} · {v.outcome.replace('_', ' ')}{v.spare_refs.length > 0 && ` · parts ${v.spare_refs.join(', ')}`}</p>
              <p>{v.work}</p>
              {v.files.map((f) => <button key={f.id} type="button" className="mr-3 underline" onClick={() => void save(`/files/${f.id}`, f.filename).catch((e: Error) => setError(e.message))}>{f.filename}</button>)}
              {d.can.manage && v.review_status === 'submitted' && <div className="mt-1 flex gap-2">
                <button type="button" className={primary} onClick={() => window.confirm(`Approve service completion ${v.ref}?`) && void run(() => call(`/records/${v.ref}/review`, 'POST', { approve: true, note: null }))}>Approve</button>
                <button type="button" className={secondary} onClick={() => { const note = window.prompt('Why is it rejected?'); if (note) void run(() => call(`/records/${v.ref}/review`, 'POST', { approve: false, note })) }}>Reject</button>
              </div>}
            </div>
          ))}
        </Card>
      )}
    </div>
  )
}

function Form({ title, submit, close, children }: { title: string; submit: (v: Record<string, string>) => Promise<void>; close: () => void; children: ReactNode }) {
  const [busy, setBusy] = useState(false)
  const onSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault(); setBusy(true)
    await submit(Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>)
    setBusy(false)
  }
  return (
    <Card title={title}>
      <form onSubmit={onSubmit} className="grid gap-3 text-xs text-slate-500 sm:grid-cols-2 lg:grid-cols-4">
        {children}
        <div className="col-span-full flex gap-2"><button className={primary} disabled={busy}>Save</button><button type="button" className={secondary} onClick={close}>Cancel</button></div>
      </form>
    </Card>
  )
}

function ContractForm({ d, renews, run, close }: { d: Data; renews?: Contract; run: (f: () => Promise<unknown>) => Promise<void>; close: () => void }) {
  const [kind, setKind] = useState<string>(renews?.kind ?? 'amc')
  const [assets, setAssets] = useState(renews?.assets.map((a) => a.code) ?? [])
  const nextDay = renews ? new Date(Date.parse(renews.end_date) + 86_400_000).toISOString().slice(0, 10) : ''
  return (
    <Form title={renews ? `Renew ${renews.ref}` : 'Add contract'} close={close} submit={(v) => run(() => call('/contracts', 'POST', {
      ...v, kind, assets, renews: renews?.id ?? null, dlp_end: v.dlp_end || null, first_service: v.first_service || null, amount: v.amount ? Number(v.amount) : null,
      frequency_days: kind === 'amc' ? Number(v.frequency_days) : null, sla_days: Number(v.sla_days || 0), sla_terms: v.sla_terms || null, responsibilities: v.responsibilities || null }))}>
      <label>Contractor<select name="contractor_id" required defaultValue={renews?.contractor_id ?? ''} className={input}><option value="" disabled>Choose…</option>{d.contractors.filter((c) => c.active).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
      <label>Type<select value={kind} onChange={(e) => setKind(e.target.value)} className={input}><option value="amc">AMC</option><option value="warranty">Warranty</option></select></label>
      <label>{kind === 'amc' ? 'AMC contract number' : 'Warranty number'}<input name="number" required className={input} /></label>
      <label>Responsible officer<select name="officer" required defaultValue={renews?.officer ?? ''} className={input}><option value="" disabled>Choose…</option>{d.options.officers.map((o) => <option key={o.username} value={o.username}>{o.full_name}</option>)}</select></label>
      <label>Start date<input type="date" name="start_date" required min={nextDay || undefined} defaultValue={nextDay} className={input} /></label>
      <label>Expiry date<input type="date" name="end_date" required className={input} /></label>
      <label>Defect liability until<input type="date" name="dlp_end" className={input} /></label>
      <label>Contract amount (record only)<input type="number" min="0" step="0.01" name="amount" defaultValue={renews?.amount ?? ''} className={input} /></label>
      {kind === 'amc' && <>
        <label>Service every (days)<input type="number" min="1" name="frequency_days" required defaultValue={renews?.frequency_days ?? ''} className={input} /></label>
        <label>First service date (optional)<input type="date" name="first_service" className={input} /></label>
        <label>Days a visit may be late<input type="number" min="0" max="90" name="sla_days" defaultValue={renews?.sla_days ?? 0} className={input} /></label>
        <label>SLA commitments<input name="sla_terms" defaultValue={renews?.sla_terms ?? ''} className={input} /></label>
      </>}
      <label className="col-span-full">Contractor responsibilities<input name="responsibilities" defaultValue={renews?.responsibilities ?? ''} className={input} /></label>
      <label className="col-span-full">Covered assets<select multiple required value={assets} onChange={(e) => setAssets([...e.target.selectedOptions].map((o) => o.value))} className={`${input} h-32`}>{d.options.devices.map((x) => <option key={x.code} value={x.code}>{x.site} · {x.name}</option>)}</select></label>
    </Form>
  )
}

function VisitForm({ d, contract, asset, run, close }: { d: Data; contract: Contract; asset: Asset; run: (f: () => Promise<unknown>) => Promise<void>; close: () => void }) {
  const [spares, setSpares] = useState<string[]>([])
  const [file, setFile] = useState<File | null>(null)
  const now = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16)
  return (
    <Form title={`Service visit: ${asset.name} (${contract.ref})`} close={close} submit={(v) => run(async () => {
      const out = await (await call(`/contracts/${contract.id}/visits`, 'POST', { schedule_id: asset.schedule_id, technician: v.technician, visit_at: new Date(v.visit_at).toISOString(), outcome: v.outcome, work: v.work, spare_refs: spares })).json()
      if (file) await call(`/records/${out.record}/files?filename=${encodeURIComponent(file.name)}`, 'POST', undefined, file)
    })}>
      <label>Technician name<input name="technician" required minLength={2} className={input} /></label>
      <label>Visit date and time<input type="datetime-local" name="visit_at" required max={now} defaultValue={now} className={input} /></label>
      <label>Outcome<select name="outcome" className={input}><option value="completed">Completed</option><option value="partial">Partly done</option><option value="not_possible">Not possible</option></select></label>
      <label>Evidence (photo or PDF)<input type="file" accept="application/pdf,image/jpeg,image/png" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className={input} /></label>
      <label className="col-span-full">Work performed<input name="work" required minLength={10} className={input} /></label>
      {d.options.spares.length > 0 && <label className="col-span-full">Spare parts used (already issued from inventory)<select multiple value={spares} onChange={(e) => setSpares([...e.target.selectedOptions].map((o) => o.value))} className={`${input} h-24`}>{d.options.spares.map((s) => <option key={s.ref} value={s.ref}>{s.ref} · {s.name} × {s.quantity}</option>)}</select></label>}
    </Form>
  )
}

function Import({ kind, run, close }: { kind: 'contractors' | 'contracts'; run: (f: () => Promise<unknown>) => Promise<void>; close: () => void }) {
  const [rows, setRows] = useState<(Record<string, string> & { errors: unknown })[] | null>(null)
  const [error, setError] = useState('')
  const preview = async (file?: File) => {
    if (!file) return
    setError(''); setRows(null)
    try { setRows((await (await call(`/contracts/import/${kind}/preview?filename=${encodeURIComponent(file.name)}`, 'POST', undefined, file)).json()).rows) } catch (e) { setError((e as Error).message) }
  }
  const bad = rows?.filter((r) => (r.errors as string[]).length).length ?? 0
  return (
    <Card title={`Import ${kind}`}>
      <div className="space-y-2 text-[13px]">
        <div className="flex flex-wrap items-center gap-3"><button type="button" className={secondary} onClick={() => void save(`/contracts/template/${kind}`, `${kind}-template.xlsx`)}>Download template</button><input aria-label="Excel file" type="file" accept=".xlsx,.csv" onChange={(e) => void preview(e.target.files?.[0])} /></div>
        {error && <Notice kind="error">{error}</Notice>}
        {rows?.map((r, i) => <p key={i} className={(r.errors as string[]).length ? 'text-red-700' : 'text-slate-600'}>Row {i + 1}: {r.name ?? `${r.contractor} ${r.number}`} {(r.errors as string[]).join('; ') || '✓'}</p>)}
        <div className="flex gap-2">
          <button type="button" className={primary} disabled={!rows?.length || bad > 0} onClick={() => void run(() => call(`/contracts/import/${kind}/commit`, 'POST', { rows: rows!.map(({ errors: _e, ...r }) => r) }))}>Save {rows?.length ?? ''} row(s)</button>
          <button type="button" className={secondary} onClick={close}>Close</button>
        </div>
      </div>
    </Card>
  )
}
