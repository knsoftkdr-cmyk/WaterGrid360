import { api } from '../api'
import { Card, Loading, Notice, PageHeader } from '../components/ui'
import { formatIST, useLoad } from '../hooks'

export function Activity() {
  const a = useLoad(api.activity)
  return (
    <>
      <PageHeader title="Activity log" subtitle="Who changed what, and when (latest 200)" />
      {a.error ? <Notice kind="error">{a.error}</Notice> : !a.data ? <Loading /> : (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead><tr className="text-slate-500"><th className="py-2">Time</th><th>User</th><th>Action</th><th>Item</th></tr></thead>
              <tbody>
                {a.data.map((r, i) => (
                  <tr key={i} className="border-t border-slate-100">
                    <td className="py-1.5 pr-3">{formatIST(r.at)}</td><td className="pr-3">{r.actor}</td>
                    <td className="pr-3">{r.action}</td><td>{r.entity} {r.entity_id ?? ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!a.data.length && <p className="text-slate-400">No activity yet.</p>}
          </div>
        </Card>
      )}
    </>
  )
}
