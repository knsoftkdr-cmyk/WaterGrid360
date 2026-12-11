import { Link } from 'react-router-dom'
import { api, type SiteRow } from '../api'
import { Card, Loading, Notice, PageHeader } from '../components/ui'
import { formatIST, SITE_TYPE_LABEL, SITE_TYPE_ORDER, useLoad } from '../hooks'

export function Sites() {
  const sites = useLoad(api.sites)

  const groups = new Map<string, SiteRow[]>()
  for (const s of sites.data ?? []) groups.set(s.site_type, [...(groups.get(s.site_type) ?? []), s])
  const ordered = SITE_TYPE_ORDER.filter((t) => groups.has(t))

  return (
    <>
      <PageHeader title="Sites & devices" subtitle="Source to tap, as registered from Mirrant Cloud" />
      {sites.loading && <Loading />}
      {sites.error && <Notice kind="error">{sites.error}</Notice>}
      <div className="space-y-6">
        {ordered.map((type) => (
          <Card key={type} title={`${SITE_TYPE_LABEL[type]} (${groups.get(type)!.length})`}>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="py-2 pr-4 font-medium">Site</th>
                    <th className="py-2 pr-4 font-medium">Code</th>
                    <th className="py-2 pr-4 text-right font-medium">Devices</th>
                    <th className="py-2 pr-4 text-right font-medium">Tags</th>
                    <th className="py-2 font-medium">Last data</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {groups.get(type)!.map((s) => (
                    <tr key={s.code} className="hover:bg-slate-50">
                      <td className="py-2 pr-4">
                        <Link to={`/sites/${s.code}`} className="font-medium text-water-600 hover:underline">
                          {s.name}
                        </Link>
                      </td>
                      <td className="py-2 pr-4 font-mono text-xs text-slate-500">{s.code}</td>
                      <td className="py-2 pr-4 text-right tabular-nums">{s.device_count}</td>
                      <td className="py-2 pr-4 text-right tabular-nums">{s.tag_count}</td>
                      <td className="py-2 text-slate-500">{formatIST(s.last_data_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        ))}
      </div>
    </>
  )
}
