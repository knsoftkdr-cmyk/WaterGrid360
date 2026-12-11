import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { Badge, Card, Loading, Notice, PageHeader } from '../components/ui'
import { formatIST, SITE_TYPE_LABEL, useLoad } from '../hooks'

function DeviceTags({ deviceCode }: { deviceCode: string }) {
  const tags = useLoad(() => api.tags(deviceCode), deviceCode)
  if (tags.loading) return <Loading />
  if (tags.error) return <Notice kind="error">{tags.error}</Notice>
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
          <tr>
            <th className="py-2 pr-4 font-medium">Tag</th>
            <th className="py-2 pr-4 font-medium">Name</th>
            <th className="py-2 pr-4 font-medium">Unit</th>
            <th className="py-2 pr-4 font-medium">Expected range</th>
            <th className="py-2 pr-4 text-right font-medium">Latest</th>
            <th className="py-2 font-medium">At</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {tags.data!.map((t) => (
            <tr key={t.code}>
              <td className="py-1.5 pr-4 font-mono text-xs">{t.code}</td>
              <td className="py-1.5 pr-4">{t.name}</td>
              <td className="py-1.5 pr-4 text-slate-500">{t.unit ?? '—'}</td>
              <td className="py-1.5 pr-4 text-slate-500 tabular-nums">
                {t.range_min ?? '–'} … {t.range_max ?? '–'}
              </td>
              <td className="py-1.5 pr-4 text-right tabular-nums">{t.last_value ?? '—'}</td>
              <td className="py-1.5 text-slate-500">{formatIST(t.last_ts)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function SiteDetail() {
  const { code = '' } = useParams()
  const site = useLoad(() => api.site(code), code)
  const [open, setOpen] = useState<string | null>(null)

  if (site.loading) return <Loading />
  if (site.error) return <Notice kind="error">{site.error}</Notice>
  const s = site.data!

  return (
    <>
      <Link to="/sites" className="text-sm text-water-600 hover:underline">← All sites</Link>
      <PageHeader
        title={s.name}
        subtitle={`${SITE_TYPE_LABEL[s.site_type] ?? s.site_type} · ${s.code}${s.aliases.length ? ` · also known as ${s.aliases.join(', ')}` : ''}`}
      >
        <Badge status={s.status} />
      </PageHeader>

      <div className="space-y-4">
        {s.devices.map((d) => (
          <Card key={d.code}>
            <button
              type="button"
              onClick={() => setOpen(open === d.code ? null : d.code)}
              className="flex w-full flex-wrap items-center justify-between gap-3 text-left"
              aria-expanded={open === d.code}
            >
              <div>
                <div className="font-medium">{d.name}</div>
                <div className="mt-0.5 text-xs text-slate-500">
                  Mirrant {d.vendor_device_id ?? 'ID pending'} · {d.tag_count} tags
                  {d.last_calibration_on && ` · calibrated ${d.last_calibration_on}`}
                </div>
                {d.notes && <div className="mt-1 text-xs text-amber-700">{d.notes}</div>}
              </div>
              <div className="flex items-center gap-3">
                <Badge status={d.status} />
                <span className="text-slate-400">{open === d.code ? '▴' : '▾'}</span>
              </div>
            </button>
            {open === d.code && (
              <div className="mt-4 border-t border-slate-100 pt-4">
                <DeviceTags deviceCode={d.code} />
              </div>
            )}
          </Card>
        ))}
      </div>
    </>
  )
}
