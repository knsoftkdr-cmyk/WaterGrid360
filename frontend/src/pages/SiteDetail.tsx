import { TankCleaning } from '../components/TankCleaning'
import { AnalyserStatus } from '../components/AnalyserStatus'
import { ArrowLeft } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, type DeviceRow, type TagRow } from '../api'
import { LocationVerification } from '../components/LocationVerification'
import { TagTile } from '../components/TagTile'
import { TrendChart } from '../components/TrendChart'
import { Badge, Card, FreshDot, Loading, Notice, PageHeader } from '../components/ui'
import { formatIST, freshness, SITE_TYPE_LABEL, timeAgo, useLoad } from '../hooks'

const SECTIONS: { key: string; label: string; match: (t: TagRow) => boolean }[] = [
  { key: 'levels', label: 'Levels & pressure', match: (t) => t.quantity === 'level' || t.quantity === 'pressure' },
  { key: 'quality', label: 'Water quality', match: (t) => ['ph', 'turbidity', 'chlorine'].includes(t.quantity) },
  { key: 'flow', label: 'Flow', match: (t) => t.quantity === 'flow_rate' || t.quantity === 'volume' },
  { key: 'pumps', label: 'Pumps', match: (t) => t.quantity === 'state' || t.quantity === 'runtime' },
  { key: 'energy', label: 'Energy', match: (t) => t.quantity === 'energy' },
  { key: 'digital', label: 'Digital inputs', match: (t) => t.quantity === 'digital' },
]

function DevicePanel({ device }: { device: DeviceRow }) {
  const tags = useLoad(() => api.tags(device.code), device.code, 60_000)
  const sections = useMemo(
    () => SECTIONS.map((s) => ({ ...s, tags: (tags.data ?? []).filter(s.match) })).filter((s) => s.tags.length),
    [tags.data],
  )
  const [section, setSection] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)

  const active = sections.find((s) => s.key === section) ?? sections[0]
  useEffect(() => {
    if (!active) return
    if (!selected || !active.tags.some((t) => t.code === selected)) {
      setSelected((active.tags.find((t) => t.last_value !== null) ?? active.tags[0]).code)
    }
  }, [active, selected])

  if (tags.loading && !tags.data) return <Loading />
  if (tags.error) return <Notice kind="error">{tags.error}</Notice>
  if (!active) return <Notice>No tags registered for this device.</Notice>

  const selectedTag = active.tags.find((t) => t.code === selected)
  const hasData = (tags.data ?? []).some((t) => t.last_value !== null)

  return (
    <div className="space-y-5">
      {!hasData && (
        <Notice kind="warn">
          No readings for this device yet.
        </Notice>
      )}
      <div className="flex gap-1 overflow-x-auto border-b border-slate-200">
        {sections.map((s) => (
          <button
            key={s.key}
            type="button"
            onClick={() => setSection(s.key)}
            className={`-mb-px whitespace-nowrap border-b-2 px-4 py-2.5 text-sm font-medium transition ${
              s.key === active.key ? 'border-water-600 text-water-700' : 'border-transparent text-slate-500 hover:text-ink'
            }`}
          >
            {s.label}
            <span className="ml-1.5 rounded-full bg-slate-100 px-1.5 text-[11px] text-slate-500">{s.tags.length}</span>
          </button>
        ))}
      </div>

      {selectedTag && (
        <Card
          title={<span className="text-base normal-case tracking-normal text-ink">{selectedTag.name}</span>}
          action={<span className="font-mono text-xs text-slate-400">{selectedTag.code}</span>}
        >
          <TrendChart deviceCode={device.code} tagCode={selectedTag.code} />
        </Card>
      )}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {active.tags.map((t) => (
          <TagTile key={t.code} tag={t} selected={t.code === selected} onSelect={() => setSelected(t.code)} />
        ))}
      </div>
    </div>
  )
}

export function SiteDetail() {
  const { code = '' } = useParams()
  const site = useLoad(() => api.site(code), code)
  const sites = useLoad(api.sites)
  const [deviceCode, setDeviceCode] = useState<string | null>(null)

  if (site.loading && !site.data) return <Loading />
  // a site never opened before cannot be shown offline, but its location can still be captured
  if (site.error) return (
    <>
      <Notice kind="error">{site.error}</Notice>
      {!navigator.onLine && <div className="mt-4"><LocationVerification key={code} code={code} name={sites.data?.find((x) => x.code === code)?.name ?? code} /></div>}
    </>
  )
  const s = site.data!
  const device = s.devices.find((d) => d.code === deviceCode) ?? s.devices[0]
  const lastAt = sites.data?.find((x) => x.code === s.code)?.last_data_at ?? null
  const f = freshness(lastAt)

  return (
    <>
      <Link to="/sites" className="mb-3 inline-flex items-center gap-1 text-sm text-water-600 hover:underline">
        <ArrowLeft size={14} /> All sites
      </Link>
      <PageHeader
        title={s.name}
        subtitle={
          <>
            {SITE_TYPE_LABEL[s.site_type] ?? s.site_type} · <span className="font-mono">{s.code}</span>
            {s.aliases.length > 0 && <> · also “{s.aliases.join('”, “')}”</>}
          </>
        }
      >
        <div className="flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1.5 text-sm">
          <FreshDot f={f} />
          <span className="text-slate-600">{f === 'none' ? 'No data' : `Last data ${timeAgo(lastAt)}`}</span>
          {lastAt && <span className="hidden text-xs text-slate-400 sm:inline">· {formatIST(lastAt)}</span>}
        </div>
      </PageHeader>

      <AnalyserStatus key={`q-${s.code}`} site={s.code} />

      <TankCleaning key={`clean-${s.code}`} site={s.code} />

      <LocationVerification key={s.code} code={s.code} name={s.name} />

      {s.devices.length > 1 && (
        <div className="mb-5 flex flex-wrap gap-2">
          {s.devices.map((d) => (
            <button
              key={d.code}
              type="button"
              onClick={() => setDeviceCode(d.code)}
              className={`rounded-xl border px-4 py-2 text-left text-sm transition ${
                d.code === device.code ? 'border-water-500 bg-water-50 text-water-700' : 'border-slate-200 bg-white hover:border-slate-300'
              }`}
            >
              <div className="font-medium">{d.name}</div>
              <div className="text-[11px] text-slate-500">{d.vendor_device_id ?? 'ID pending'} · {d.tag_count} tags</div>
            </button>
          ))}
        </div>
      )}

      {device && (
        <Card>
          <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-lg font-semibold">{device.name}</div>
              <div className="text-xs text-slate-500">
                Mirrant <span className="font-mono">{device.vendor_device_id ?? 'ID pending'}</span>
                {device.last_calibration_on && <> · calibrated {device.last_calibration_on}</>}
              </div>
            </div>
            <Badge status={device.status} />
          </div>
          <DevicePanel key={device.code} device={device} />
        </Card>
      )}
    </>
  )
}
