/** Spare Parts: one inventory, its requests and its permanent history. */
import { Fragment, useState, type FormEvent, type ReactNode } from 'react'
import { AlertTriangle, Boxes, Clock, PackageX } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import { REQUEST, STOCK } from '../components/SpareParts'
import { Badge, Loading, Notice, PageHeader } from '../components/ui'
import { formatIST, useLoad } from '../hooks'
import { spareApi, type Inventory, type Part, type PreviewRow, type SpareRequest } from '../spareApi'

const PURPOSE: Record<string, string> = { work_order: 'Work order', preventive: 'Preventive maintenance', incident: 'Incident repair', replacement: 'Equipment replacement', chlorination: 'Chlorination maintenance', other: 'Other' }
const LINK: Record<string, string> = { work_order: 'incident', incident: 'incident', preventive: 'schedule', replacement: 'device', chlorination: 'unit' }
const input = 'mt-1 block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm'
const primary = 'rounded-lg bg-water-400 px-3.5 py-2 text-[13px] font-semibold text-navy disabled:opacity-50'
const secondary = 'rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[13px] text-slate-700 disabled:opacity-40'

type Dialog = { title: string; body: ReactNode; save: (v: Record<string, string>, form: HTMLFormElement) => Promise<unknown>; action?: string }

function Modal({ d, close, done }: { d: Dialog; close: () => void; done: () => void }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = e.currentTarget
    setBusy(true); setError('')
    try { await d.save(Object.fromEntries(new FormData(form)) as Record<string, string>, form); done(); close() } catch (x) { setError((x as Error).message); setBusy(false) }
  }
  return (
    <div className="fixed inset-0 z-[1100] flex items-start justify-center overflow-y-auto bg-slate-900/40 p-4" role="dialog" aria-modal="true" aria-label={d.title}>
      <form onSubmit={submit} className="my-8 w-full max-w-xl space-y-3 rounded-2xl bg-white p-5 text-xs text-slate-500 shadow-xl">
        <h2 className="text-base font-semibold text-ink">{d.title}</h2>
        {d.body}
        {error && <Notice kind="error">{error}</Notice>}
        <div className="flex gap-2"><button className={primary} disabled={busy}>{d.action ?? 'Save'}</button><button type="button" className={secondary} onClick={close}>Cancel</button></div>
      </form>
    </div>
  )
}

function PartFields({ d, p }: { d: Inventory; p?: Part }) {
  const field = (name: string, label: string, value: string | number | null | undefined, extra: object = {}) => <label>{label}<input name={name} defaultValue={value ?? ''} className={input} {...extra} /></label>
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {!p && <label>Scheme<select name="scheme_id" className={input}>{d.options.schemes.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>}
      {field('name', 'Name', p?.name, { required: true, minLength: 2 })}
      {field('category', 'Category', p?.category, { required: true, minLength: 2 })}
      {field('unit', 'Unit', p?.unit ?? 'pcs', { required: true })}
      {!p && field('quantity', 'Opening quantity', 0, { type: 'number', min: 0, step: 'any' })}
      {field('min_stock', 'Minimum stock', p?.min_stock ?? 0, { type: 'number', min: 0, step: 'any' })}
      {field('location', 'Storage location', p?.location, { required: true, minLength: 2 })}
      {field('compatible', 'Compatible equipment (description)', p?.compatible)}
      <label className="sm:col-span-2">Compatible devices (hold Ctrl to choose several)<select name="devices" multiple size={4} defaultValue={p?.devices} className={input}>{d.options.devices.map((o) => <option key={o.id} value={o.id}>{o.label} ({o.id})</option>)}</select></label>
      {p && <label className="flex items-center gap-2"><input type="checkbox" name="active" defaultChecked={p.active} />Active</label>}
    </div>
  )
}

const partBody = (v: Record<string, string>, form: HTMLFormElement, active: boolean) => ({
  scheme_id: v.scheme_id || null, name: v.name, category: v.category, unit: v.unit, location: v.location, compatible: v.compatible || null,
  min_stock: Number(v.min_stock || 0), quantity: Number(v.quantity || 0), active,
  devices: [...(form.elements.namedItem('devices') as HTMLSelectElement).selectedOptions].map((o) => o.value),
})

function RequestFields({ d, part, preset }: { d: Inventory; part?: string; preset: { purpose: string; link: string } }) {
  const [purpose, setPurpose] = useState(preset.purpose)
  const [picked, setPicked] = useState(part ?? '')
  const type = LINK[purpose] as 'incident' | 'schedule' | 'device' | 'unit' | undefined
  const options = type === 'device' ? d.options.devices : type ? d.options[type] : []
  const p = d.parts.find((x) => x.id === picked)
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <label className="sm:col-span-2">Spare part<select name="part_id" required value={picked} onChange={(e) => setPicked(e.target.value)} className={input}><option value="">Choose</option>{d.parts.filter((x) => x.active).map((x) => <option key={x.id} value={x.id}>{x.code} · {x.name} ({x.quantity} {x.unit})</option>)}</select></label>
      <label>Quantity{p && ` (${p.unit})`}<input name="quantity" type="number" min="0.001" step="any" required className={input} /></label>
      <label>Purpose<select name="purpose" value={purpose} onChange={(e) => setPurpose(e.target.value)} className={input}>{Object.entries(PURPOSE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      <input type="hidden" name="link_type" value={type ?? ''} />
      {type && <label className="sm:col-span-2">Related record<select key={type} name="link" defaultValue={preset.link} className={input}><option value="">Not linked</option>{options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</select></label>}
      <label className="sm:col-span-2">Why it is needed<input name="note" required minLength={3} className={input} /></label>
    </div>
  )
}

function ImportDialog({ d, close, done }: { d: Inventory; close: () => void; done: () => void }) {
  const [scheme, setScheme] = useState(d.options.schemes[0]?.id ?? '')
  const [rows, setRows] = useState<PreviewRow[] | null>(null)
  const [ai, setAi] = useState(false)
  const [checked, setChecked] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const read = async (file?: File) => {
    if (!file) return
    setBusy(true); setError(''); setRows(null); setChecked(false); setAi(file.name.toLowerCase().endsWith('.pdf'))
    try { setRows(await spareApi.preview(scheme, file)) } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  const good = rows?.filter((r) => !r.errors.length) ?? []
  const save = async () => {
    setBusy(true); setError('')
    try { await spareApi.send('/import', { scheme_id: scheme, rows: good }); done(); close() } catch (e) { setError((e as Error).message); setBusy(false) }
  }
  const edit = (i: number, key: string, value: string) => setRows(rows!.map((r, n) => (n === i ? { ...r, [key]: value } : r)))
  return (
    <div className="fixed inset-0 z-[1100] flex items-start justify-center overflow-y-auto bg-slate-900/40 p-4" role="dialog" aria-modal="true" aria-label="Import stock">
      <div className="my-8 w-full max-w-4xl space-y-3 rounded-2xl bg-white p-5 text-[13px] shadow-xl">
        <h2 className="text-base font-semibold">Import stock</h2>
        <div className="flex flex-wrap items-center gap-3">
          <select aria-label="Scheme" className="rounded-lg border border-slate-200 px-2 py-1.5" value={scheme} onChange={(e) => { setScheme(e.target.value); setRows(null) }}>{d.options.schemes.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
          <button type="button" className="text-water-700 underline" onClick={() => void spareApi.download('/template', 'spare-parts-template.xlsx')}>Download template</button>
          <input type="file" accept={`.xlsx,.csv${d.ai ? ',.pdf' : ''}`} onChange={(e) => void read(e.target.files?.[0])} />
        </div>
        {busy && <Loading />}
        {error && <Notice kind="error">{error}</Notice>}
        {ai && rows && <Notice kind="warn">These rows were read by AI. Compare every value with your document and correct it before saving.</Notice>}
        {rows && (
          <div className="max-h-80 overflow-auto rounded-lg border border-slate-200">
            <table className="w-full text-[12px]">
              <thead className="bg-slate-50 text-left"><tr>{['Name', 'Category', 'Unit', 'Quantity', 'Minimum', 'Location', 'Check'].map((h) => <th key={h} className="px-2 py-1.5">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-100">{rows.map((r, i) => (
                <tr key={r.row}>
                  {(['name', 'category', 'unit', 'quantity', 'min_stock', 'location'] as const).map((k) => <td key={k} className="px-1 py-1"><input aria-label={`${k} row ${r.row}`} className="w-full rounded border border-slate-200 px-1.5 py-1" value={r[k]} onChange={(e) => edit(i, k, e.target.value)} /></td>)}
                  <td className={`px-2 ${r.errors.length ? 'text-red-700' : 'text-emerald-700'}`}>{r.errors.join('; ') || 'OK'}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        {ai && rows && <label className="flex items-center gap-2"><input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} />I checked these rows against the document</label>}
        <div className="flex gap-2">
          <button type="button" className={primary} disabled={busy || !good.length || (ai && !checked)} onClick={() => void save()}>Save {good.length} valid row(s)</button>
          <button type="button" className={secondary} onClick={close}>Cancel</button>
        </div>
      </div>
    </div>
  )
}

export function SparePartsPage() {
  const [params, setParams] = useSearchParams()
  const [version, setVersion] = useState(0)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [importing, setImporting] = useState(false)
  const [open, setOpen] = useState<number | null>(null)
  const [q, setQ] = useState('')
  const [filter, setFilter] = useState('')
  const { data: d, error } = useLoad(spareApi.all, version)
  const tab = params.get('tab') ?? 'inventory'
  const done = () => setVersion((v) => v + 1)
  if (!d) return error ? <Notice kind="error">{error}</Notice> : <Loading />

  const preset = params.get('incident') ? { purpose: 'incident', link: params.get('incident')! } : params.get('schedule') ? { purpose: 'preventive', link: params.get('schedule')! }
    : params.get('device') ? { purpose: 'replacement', link: params.get('device')! } : params.get('unit') !== null ? { purpose: 'chlorination', link: params.get('unit')! } : { purpose: 'other', link: '' }
  const request = (part?: string) => setDialog({ title: 'Request a spare part', action: 'Send request', body: <RequestFields d={d} part={part} preset={preset} />,
    save: (v) => spareApi.send('/requests', { part_id: v.part_id, quantity: Number(v.quantity), purpose: v.purpose, link_type: v.link ? v.link_type : null, link: v.link || null, note: v.note }) })
  const receive = (p: Part) => {
    const key = crypto.randomUUID()
    setDialog({ title: `Receive or correct stock: ${p.name}`, body: <>
      <p>In stock now: {p.quantity} {p.unit}</p>
      <label className="block">Type<select name="kind" className={input}><option value="received">Received</option><option value="adjustment">Adjustment after a count (+ or −)</option></select></label>
      <label className="block">Quantity<input name="quantity" type="number" step="any" required className={input} /></label>
      <label className="block">Reference or reason<input name="note" required minLength={3} className={input} /></label></>,
      save: (v) => spareApi.send(`/parts/${p.id}/stock`, { kind: v.kind, quantity: Number(v.quantity), note: v.note, key }) })
  }
  const act = (r: SpareRequest, what: 'approve' | 'reject' | 'issue' | 'return') => {
    const key = crypto.randomUUID()
    const summary = <p className="text-[13px] text-ink">{r.ref}: {r.quantity} {r.unit} of {r.name} for {r.requested_by} · {r.in_stock} in stock</p>
    if (what === 'approve' || what === 'reject') setDialog({ title: what === 'approve' ? 'Approve this request?' : 'Reject this request?', action: what === 'approve' ? 'Approve' : 'Reject',
      body: <>{summary}<label className="block">Note{what === 'reject' ? '' : ' (optional)'}<input name="note" required={what === 'reject'} className={input} /></label></>,
      save: (v) => spareApi.send(`/requests/${r.id}/decision`, { approve: what === 'approve', note: v.note || null }) })
    if (what === 'issue') setDialog({ title: 'Issue parts', action: 'Issue and deduct stock', body: <>{summary}<label className="block">Received by<input name="received_by" required minLength={2} defaultValue={r.requested_by} className={input} /></label></>,
      save: (v) => spareApi.send(`/requests/${r.id}/issue`, v) })
    if (what === 'return') setDialog({ title: 'Return unused parts', action: 'Return to stock', body: <>{summary}<label className="block">Quantity returned<input name="quantity" type="number" min="0.001" max={r.quantity - r.returned} step="any" required className={input} /></label><label className="block">Note<input name="note" required minLength={3} className={input} /></label></>,
      save: (v) => spareApi.send(`/requests/${r.id}/return`, { quantity: Number(v.quantity), note: v.note, key }) })
  }

  const match = (...text: (string | null)[]) => text.join(' ').toLowerCase().includes(q.toLowerCase())
  const active = d.parts.filter((p) => p.active)
  const parts = d.parts.filter((p) => match(p.code, p.name, p.category, p.location, p.compatible) && (filter === 'inactive' ? !p.active : p.active && (!filter || p.stock === filter)))
  const requests = d.requests.filter((r) => match(r.ref, r.name, r.requested_by, r.reference) && (!filter || r.status === filter))
  const history = d.history.filter((t) => match(t.code, t.name, t.request, t.reference, t.actor) && (!filter || t.kind === filter))
  const cards = [['Total Part Types', active.length, Boxes, 'text-water-700'], ['Low Stock', active.filter((p) => p.stock === 'low').length, AlertTriangle, 'text-amber-600'],
    ['Out of Stock', active.filter((p) => p.stock === 'out').length, PackageX, 'text-red-600'], ['Pending Requests', d.requests.filter((r) => r.status === 'pending').length, Clock, 'text-slate-600']] as const
  const filters: [string, string][] = tab === 'inventory' ? [['', 'All active'], ['low', 'Low stock'], ['out', 'Out of stock'], ['inactive', 'Deactivated']]
    : tab === 'requests' ? [['', 'All'], ...Object.entries(REQUEST).map(([k, v]): [string, string] => [k, v[0]])] : [['', 'All'], ['received', 'Received'], ['issued', 'Issued'], ['returned', 'Returned'], ['adjustment', 'Adjustment']]
  const table = (heads: string[], empty: string, rows: ReactNode, count: number) => (
    <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
      <table className="w-full min-w-[700px] text-[13px]">
        <thead className="bg-slate-50 text-left text-xs text-slate-500"><tr>{heads.map((h) => <th key={h} className="px-3 py-2.5">{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-slate-100">{rows}{!count && <tr><td colSpan={heads.length} className="px-3 py-10 text-center text-slate-500">{empty}</td></tr>}</tbody>
      </table>
    </div>
  )
  const td = 'px-3 py-2.5 align-top'

  return (
    <>
      <PageHeader title="Spare Parts" subtitle="Stock, requests and a permanent history of every movement." />
      <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {cards.map(([label, n, Icon, color]) => <div key={label} className="rounded-xl border border-slate-200 bg-white p-4"><p className="flex items-center gap-2 text-xs text-slate-500"><Icon size={16} className={color} />{label}</p><p className="mt-1 text-2xl font-semibold text-ink">{n}</p></div>)}
      </div>
      <div className="mb-3 flex gap-4 border-b border-slate-200 text-sm font-semibold">
        {[['inventory', 'Inventory'], ['requests', 'Requests'], ['history', 'Transaction History']].map(([k, label]) => <button key={k} type="button" onClick={() => { setFilter(''); setParams({ tab: k }) }} className={`-mb-px border-b-2 px-1 pb-2 ${tab === k ? 'border-water-500 text-ink' : 'border-transparent text-slate-400'}`}>{label}</button>)}
      </div>
      <div className="mb-3 flex flex-wrap gap-2">
        <input aria-label="Search" placeholder="Search" className="w-56 rounded-lg border border-slate-200 px-3 py-2 text-sm" value={q} onChange={(e) => setQ(e.target.value)} />
        <select aria-label="Filter" className="rounded-lg border border-slate-200 px-3 py-2 text-sm" value={filter} onChange={(e) => setFilter(e.target.value)}>{filters.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <span className="flex-1" />
        {tab === 'inventory' && d.can.manage && <>
          <button type="button" className={primary} onClick={() => setDialog({ title: 'Add spare part', body: <PartFields d={d} />, save: (v, f) => spareApi.send('/parts', partBody(v, f, true)) })}>Add Spare Part</button>
          <button type="button" className={secondary} onClick={() => setImporting(true)}>Import Stock</button>
        </>}
        {tab === 'inventory' && <button type="button" className={secondary} onClick={() => void spareApi.download('/export/inventory', 'spare-parts.xlsx')}>Export Excel</button>}
        {tab === 'requests' && d.can.request && <button type="button" className={primary} onClick={() => request()}>Request part</button>}
      </div>

      {tab === 'inventory' && table(['Part', 'Category', 'Compatible equipment', 'Location', 'Quantity', 'Status', ''], 'No spare parts to show.', parts.map((p) => (
        <tr key={p.id}>
          <td className={td}><b>{p.name}</b><p className="text-xs text-slate-500">{p.code}</p></td><td className={td}>{p.category}</td>
          <td className={td}>{[p.compatible, ...p.devices].filter(Boolean).join(', ') || '—'}</td><td className={td}>{p.location}</td>
          <td className={td}>{p.quantity} {p.unit}<p className="text-xs text-slate-500">min {p.min_stock}</p></td>
          <td className={td}>{p.active ? <Badge status={STOCK[p.stock][1]} label={STOCK[p.stock][0]} /> : <Badge status="none" label="Deactivated" />}</td>
          <td className={`${td} space-x-1 whitespace-nowrap text-right`}>
            {d.can.manage && <><button type="button" className={secondary} onClick={() => setDialog({ title: `Edit ${p.code}`, body: <PartFields d={d} p={p} />, save: (v, f) => spareApi.send(`/parts/${p.id}`, partBody(v, f, v.active === 'on'), 'PUT') })}>Edit</button>
              <button type="button" className={secondary} onClick={() => receive(p)}>Receive Stock</button></>}
            {d.can.request && p.active && <button type="button" className={secondary} onClick={() => request(p.id)}>Request</button>}
          </td>
        </tr>)), parts.length)}

      {tab === 'requests' && table(['Request', 'Part', 'Purpose', 'People', 'Status', ''], 'No requests to show.', requests.map((r) => (
        <tr key={r.id}>
          <td className={td}><b>{r.ref}</b><p className="text-xs text-slate-500">{formatIST(r.requested_at)}</p></td>
          <td className={td}>{r.name}<p className="text-xs text-slate-500">{r.quantity} {r.unit}{r.returned > 0 && ` · ${r.returned} returned`}</p></td>
          <td className={td}>{PURPOSE[r.purpose]}{r.reference && ` · ${r.reference}`}<p className="text-xs text-slate-500">{r.note}</p></td>
          <td className={`${td} text-xs text-slate-500`}>Requested {r.requested_by}{r.decided_by && <><br />Decided {r.decided_by}</>}{r.issued_by && <><br />Issued {r.issued_by} to {r.received_by}</>}</td>
          <td className={td}><Badge status={REQUEST[r.status][1]} label={REQUEST[r.status][0]} />{r.decision_note && <p className="text-xs text-slate-500">{r.decision_note}</p>}</td>
          <td className={`${td} space-x-1 whitespace-nowrap text-right`}>
            {r.status === 'pending' && d.can.approve && r.requested_by.toLowerCase() !== d.me.toLowerCase() && <><button type="button" className={primary} onClick={() => act(r, 'approve')}>Approve</button><button type="button" className={secondary} onClick={() => act(r, 'reject')}>Reject</button></>}
            {r.status === 'approved' && d.can.manage && <button type="button" className={primary} onClick={() => act(r, 'issue')}>Issue</button>}
            {r.status === 'issued' && d.can.manage && r.returned < r.quantity && <button type="button" className={secondary} onClick={() => act(r, 'return')}>Return</button>}
          </td>
        </tr>)), requests.length)}

      {tab === 'history' && table(['Date and time', 'Part', 'Type', 'Quantity', 'Balance', 'Reference', ''], 'No transactions yet.', history.map((t) => (
        <Fragment key={t.id}>
          <tr>
            <td className={td}>{formatIST(t.at)}</td><td className={td}>{t.name}<p className="text-xs text-slate-500">{t.code}</p></td>
            <td className={`${td} capitalize`}>{t.kind}</td><td className={`${td} font-semibold ${t.quantity < 0 ? 'text-red-700' : 'text-emerald-700'}`}>{t.quantity > 0 && '+'}{t.quantity} {t.unit}</td>
            <td className={td}>{t.previous} → {t.remaining}</td><td className={td}>{t.request ?? t.note}{t.reference && ` · ${t.reference}`}</td>
            <td className={td}><button type="button" className="text-water-700 underline" aria-expanded={open === t.id} onClick={() => setOpen(open === t.id ? null : t.id)}>Details</button></td>
          </tr>
          {open === t.id && <tr><td colSpan={7} className="bg-slate-50 px-3 py-2 text-xs text-slate-600">Requested by {t.requested_by ?? '—'} · Approved by {t.approved_by ?? '—'} · Issued by {t.issued_by ?? '—'} · Received by {t.received_by ?? '—'} · Recorded by {t.actor} · {t.purpose ? PURPOSE[t.purpose] : 'Stock entry'}{t.note && ` · ${t.note}`}</td></tr>}
        </Fragment>)), history.length)}

      {dialog && <Modal d={dialog} close={() => setDialog(null)} done={done} />}
      {importing && <ImportDialog d={d} close={() => setImporting(false)} done={done} />}
    </>
  )
}
