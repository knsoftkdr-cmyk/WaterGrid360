import { useState, type FormEvent } from 'react'
import { hr, type SiteComponent } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'
import { PumpEstimate } from '../components/PumpEstimate'
import { HeadworksEstimate } from '../components/HeadworksEstimate'
import { TypeEstimates } from '../components/TypeEstimates'
import { SharedCrews } from '../components/SharedCrews'
import { MainCorridors } from '../components/MainCorridors'
import { SharedAssets } from '../components/SharedAssets'
import { StaffFigures } from '../components/StaffFigures'

const TYPES: Record<string, string> = { intake: 'Intake', headworks: 'Headworks', pump_station: 'Pump station', rsfp: 'RSFP (rapid sand filter)', ssfp: 'SSFP (slow sand filter)', oht: 'OHT', gsr: 'GSR', raw_main: 'Raw water main', gravity_main: 'Gravity main', rising_main: 'Rising main', distribution: 'Distribution', not_staffed: 'Not a staffed component' }
const SKILLS: Record<string, string> = { highly_skilled: 'Highly skilled', skilled: 'Skilled', semi_skilled: 'Semi-skilled' }
const PLACES: Record<string, string> = { in_village: 'In village', out_village: 'Out of village' }
const STATES: Record<string, string> = { operational: 'Operational', not_operational: 'Not operational', under_construction: 'Under construction' }
// Only the categories the requirement states; the officer picks the rest.
const DEFAULT_SKILL: Record<string, string> = { pump_station: 'highly_skilled', rsfp: 'highly_skilled', gsr: 'semi_skilled' }
const input = 'w-full rounded-lg border border-slate-200 px-3 py-2 text-sm'
const empty = { category: '', site_code: '', component_type: '', skill_level: '', village_position: '', co_located: false, op_status: 'operational' }

function Options({ items, blank }: { items: Record<string, string>; blank?: string }) {
  return <>{blank && <option value="">{blank}</option>}{Object.entries(items).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</>
}

export function Components() {
  const { can } = useAuth()
  const manage = can('hr.manage')
  const [version, setVersion] = useState(0)
  const list = useLoad(() => hr.components(), version)
  const sites = useLoad(() => hr.sites())
  const [f, setF] = useState(empty)
  const [err, setErr] = useState('')
  const run = async (action: () => Promise<unknown>) => {
    setErr('')
    try {
      await action()
      setVersion((v) => v + 1)
    } catch (x) {
      setErr((x as Error).message)
    }
  }
  const save = (e: FormEvent) => {
    e.preventDefault()
    run(() => hr.saveComponent({ ...f, skill_level: f.skill_level || null, village_position: f.village_position || null, category: f.category || null }))
  }
  const rows: SiteComponent[] = list.data ?? []
  return (
    <div className="space-y-4 rounded-xl bg-white p-4 shadow-sm ring-1 ring-slate-200/70">
      <h2 className="font-semibold text-navy">Component inventory</h2>
      {manage && (
        <form onSubmit={save} className="grid gap-2 md:grid-cols-4">
          <select className={input} required value={f.site_code} onChange={(e) => setF({ ...f, site_code: e.target.value })}>
            <option value="">Site</option>{(sites.data ?? []).map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
          </select>
          <select className={input} required value={f.component_type} onChange={(e) => setF({ ...f, component_type: e.target.value, skill_level: DEFAULT_SKILL[e.target.value] ?? '' })}>
            <Options items={TYPES} blank="Component type" />
          </select>
          <select className={input} value={f.skill_level} onChange={(e) => setF({ ...f, skill_level: e.target.value })}><Options items={SKILLS} blank="Skill: not decided" /></select>
          <select className={input} value={f.village_position} onChange={(e) => setF({ ...f, village_position: e.target.value })}><Options items={PLACES} blank="Village: not known" /></select>
          <select className={input} value={f.op_status} onChange={(e) => setF({ ...f, op_status: e.target.value })}><Options items={STATES} /></select>
          <select className={input} value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}><option value="">JJM or legacy: not known</option><option value="jjm">JJM</option><option value="legacy">Legacy</option></select>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.co_located} onChange={(e) => setF({ ...f, co_located: e.target.checked })} /> Co-located</label>
          <button className="rounded-lg bg-water-600 px-3 py-2 text-sm font-semibold text-white hover:bg-navy">Save</button>
        </form>
      )}
      {(err || list.error) && <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err || String(list.error)}</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-[11px] uppercase text-slate-500">
            <tr>{['Site', 'Component', 'Scheme', 'Skill', 'Village', 'Premises', 'Status', ''].map((h) => <th key={h} className="px-3 py-2">{h}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((c) => (
              <tr key={c.id}>
                <td className="px-3 py-2">{c.site_name}</td>
                <td className="px-3 py-2">{TYPES[c.component_type]}</td>
                <td className="px-3 py-2">{c.category === 'jjm' ? 'JJM' : c.category === 'legacy' ? 'Legacy' : '-'}</td>
                <td className="px-3 py-2">{SKILLS[c.skill_level ?? ''] ?? '-'}</td>
                <td className="px-3 py-2">{PLACES[c.village_position ?? ''] ?? '-'}</td>
                <td className="px-3 py-2">{c.co_located ? 'Co-located' : 'Standalone'}</td>
                <td className="px-3 py-2">{STATES[c.op_status]}</td>
                <td className="px-3 py-2 text-right">{manage && <button onClick={() => run(() => hr.removeComponent(c.id))} className="text-xs text-red-600 hover:underline">Remove</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <PumpEstimate key={version} />
      <HeadworksEstimate key={'h' + version} />
      <SharedCrews key={'s' + version} onSaved={() => setVersion((v) => v + 1)} />
      <TypeEstimates key={'t' + version} />
      <MainCorridors />
      <SharedAssets />
      <StaffFigures />
      {list.data?.length === 0 && <p className="text-sm text-slate-500">No components yet.</p>}
    </div>
  )
}
