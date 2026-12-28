import { useState, type FormEvent } from 'react'
import { hr, register } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'

const input = 'rounded-lg border border-slate-200 px-2 py-1 text-xs'
const link = 'text-xs text-red-600 hover:underline'
const SKILLS: Record<string, string> = { highly_skilled: 'Highly skilled', skilled: 'Skilled', semi_skilled: 'Semi-skilled' }
const SHIFTS: Record<string, string> = { general: 'General', morning: 'Morning', evening: 'Evening', night: 'Night' }
const options = (items: Record<string, string>, blank: string) => (
  <><option value="">{blank}</option>{Object.entries(items).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</>
)

export function DeploymentRegister() {
  const manage = useAuth().can('hr.manage')
  const [version, setVersion] = useState(0)
  const { data, error } = useLoad(() => register.get(), version)
  const sites = useLoad(() => hr.sites())
  const [leave, setLeave] = useState({ id: '', from_date: '', to_date: '' })
  const [vac, setVac] = useState({ site_code: '', designation: '', skill_level: '', posts: '1' })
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
  const addLeave = (e: FormEvent) => {
    e.preventDefault()
    run(() => register.addLeave(leave.id, { from_date: leave.from_date, to_date: leave.to_date }))
  }
  const addVacancy = (e: FormEvent) => {
    e.preventDefault()
    run(() => register.addVacancy({ ...vac, skill_level: vac.skill_level || null, posts: Number(vac.posts) }))
  }
  const s = data?.summary
  return (
    <div className="space-y-3 border-t border-slate-100 p-4 text-sm">
      <h3 className="font-semibold text-navy">Availability and deployment register</h3>
      <button type="button" className="text-xs underline" onClick={() => setVersion((v) => v + 1)}>Refresh register</button>
      {s && <p className="font-semibold">Deployed FTE {s.deployed_fte} | Employees {s.employees} | On leave {s.on_leave} | Vacant posts {s.vacant_posts} | Not posted {s.not_posted} | Past retirement {s.past_retirement} | Retiring in 12 months {s.retiring_soon}</p>}
      {(err || error) && <p className="text-xs text-red-700">{err || String(error)}</p>}
      {data?.people.map((p) => (
        <div key={p.id} className="rounded-lg border border-slate-200 p-2">
          <p><b>{p.full_name}</b> ({p.employee_code}, {p.employment_type.replace('_', '-')}): deployed {p.deployed_fte} FTE
            {p.on_leave && <span className="text-amber-700"> · on leave</span>}
            {p.past_retirement && <span className="text-amber-700"> · past retirement date</span>}</p>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <select disabled={!manage} className={input} value={p.skill_level ?? ''} onChange={(e) => run(() => register.details(p.id, { skill_level: e.target.value || null, retire_on: p.retire_on }))}>{options(SKILLS, 'Skill: not set')}</select>
            <label className="text-xs">Retires on <input disabled={!manage} type="date" className={input} value={p.retire_on ?? ''} onChange={(e) => run(() => register.details(p.id, { skill_level: p.skill_level, retire_on: e.target.value || null }))} /></label>
          </div>
          {p.postings.map((x) => (
            <p key={x.id} className="mt-1 text-xs">{x.site_name}, FTE {x.fte}{' '}
              <select disabled={!manage} className={input} value={x.shift ?? ''} onChange={(e) => run(() => register.shift(x.id, e.target.value || null))}>{options(SHIFTS, 'Shift: not set')}</select></p>
          ))}
          {p.leaves.map((l) => (
            <p key={l.id} className="mt-1 text-xs">Leave {l.from_date} to {l.to_date} {manage && <button className={link} onClick={() => run(() => register.removeLeave(l.id))}>Remove</button>}</p>
          ))}
        </div>
      ))}
      {manage && (
        <form onSubmit={addLeave} className="flex flex-wrap items-center gap-2">
          <select required className={input} value={leave.id} onChange={(e) => setLeave({ ...leave, id: e.target.value })}>
            <option value="">Employee on leave</option>{data?.people.map((p) => <option key={p.id} value={p.id}>{p.full_name} ({p.employee_code})</option>)}
          </select>
          <input required type="date" aria-label="Leave from" className={input} value={leave.from_date} onChange={(e) => setLeave({ ...leave, from_date: e.target.value })} />
          <input required type="date" aria-label="Leave to" className={input} value={leave.to_date} onChange={(e) => setLeave({ ...leave, to_date: e.target.value })} />
          <button className="rounded-lg bg-water-600 px-3 py-1 text-xs font-semibold text-white">Add leave</button>
        </form>
      )}
      <h4 className="font-semibold text-navy">Vacant posts</h4>
      {data?.vacancies.map((v) => (
        <p key={v.id} className="text-xs">{v.site_name}: {v.designation} x {v.posts} {SKILLS[v.skill_level ?? '']} {manage && <button className={link} onClick={() => run(() => register.removeVacancy(v.id))}>Remove</button>}</p>
      ))}
      {manage && (
        <form onSubmit={addVacancy} className="flex flex-wrap items-center gap-2">
          <select required className={input} value={vac.site_code} onChange={(e) => setVac({ ...vac, site_code: e.target.value })}>
            <option value="">Site</option>{sites.data?.map((x) => <option key={x.code} value={x.code}>{x.name}</option>)}
          </select>
          <input required minLength={2} placeholder="Designation" className={input} value={vac.designation} onChange={(e) => setVac({ ...vac, designation: e.target.value })} />
          <select className={input} value={vac.skill_level} onChange={(e) => setVac({ ...vac, skill_level: e.target.value })}>{options(SKILLS, 'Skill: not set')}</select>
          <input required type="number" min="1" aria-label="Posts" className={input} value={vac.posts} onChange={(e) => setVac({ ...vac, posts: e.target.value })} />
          <button className="rounded-lg bg-water-600 px-3 py-1 text-xs font-semibold text-white">Add vacancy</button>
        </form>
      )}
    </div>
  )
}
