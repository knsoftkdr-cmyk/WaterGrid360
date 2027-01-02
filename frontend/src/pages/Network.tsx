// Scheme network diagram (register 096, 109). Links copied from the Mirrant IPS diagram "Copy 3 of SLD 2";
// confirm them against field records before acceptance.
import { NetworkAdditions } from '../components/Impact'
import { useNavigate } from 'react-router-dom'
import { useLatestIndex } from '../components/process'
import { Card, Loading, Notice, PageHeader } from '../components/ui'
import { fmtNum, freshness } from '../hooks'

type Node = { id: string; name: string; x: number; y: number; device?: string; pumps?: number }

const NODES: Node[] = [
  { id: 'bal', name: 'Balappakona GLBR', x: 10, y: 250, device: 'DEV-MA263FM_S1' },
  { id: 'yph', name: 'Yadiki PH', x: 250, y: 50, device: 'DEV-MA263FM_H2', pumps: 2 },
  { id: 'ekk', name: 'Pedda Ekkaluru PH', x: 250, y: 190, device: 'DEV-MA264FM_VB_N2', pumps: 3 },
  { id: 'rws', name: 'RWS&S Office PH', x: 250, y: 350, device: 'DEV-MA264FM_VM_N2', pumps: 2 },
  { id: 'yer', name: 'Yerraguntapalli PH', x: 250, y: 470, device: 'DEV-MA264FM_VE2', pumps: 2 },
  { id: 'y40', name: 'Yadiki 40KL GLBR', x: 490, y: 10, device: 'DEV-MA263FM_AP1' },
  { id: 'ysr', name: 'Yadiki GLSR', x: 490, y: 100, device: 'DEV-MA263FM_N1' },
  { id: 'tur', name: 'Turkapalli GLBR', x: 490, y: 190, device: 'DEV-MA263FM_BB1' },
  { id: 'city', name: 'City OHTs', x: 490, y: 350 },
  { id: 'kon', name: 'A. Kondapuram GLBR', x: 490, y: 470, device: 'DEV-MA263FM_AR1' },
  { id: 'kph', name: 'Kottakonda PH', x: 710, y: 190, device: 'DEV-MA264FM_VC_N2', pumps: 3 },
  { id: 'kgl', name: 'Kottakonda GLBR', x: 930, y: 190, device: 'DEV-MA263FM_AF1' },
  { id: 'pvd', name: 'Pedda Vaduguru PH', x: 1150, y: 190, device: 'DEV-MA263FM_K2', pumps: 4 },
  { id: 'gvp', name: 'G. Venkatampalli GLBR', x: 1370, y: 100, device: 'DEV-MA263FM_BE1' },
  { id: 'lak', name: 'Lakshmipalli GLBR', x: 1370, y: 280, device: 'DEV-MA263FM_BV1' },
]

const LINKS = [
  ['bal', 'yph'], ['bal', 'ekk'], ['bal', 'rws'], ['bal', 'yer'], ['yph', 'y40'], ['yph', 'ysr'], ['ekk', 'tur'],
  ['rws', 'city'], ['yer', 'kon'], ['tur', 'kph'], ['kph', 'kgl'], ['kgl', 'pvd'], ['pvd', 'gvp'], ['pvd', 'lak'],
]

const W = 180
const H = 90
const at = (id: string) => NODES.find((n) => n.id === id)!

export function Network() {
  const L = useLatestIndex()
  const nav = useNavigate()
  if (L.loading && !L.rows.length) return <Loading />
  if (L.error && !L.rows.length) return <Notice kind="error">{L.error}</Notice>

  // A reading older than 1 hour is not shown as current. The team still has to confirm this limit.
  const fresh = (device: string, tag: string) => {
    const r = L.row(device, tag)
    return r && freshness(r.ts) === 'live' ? r.value : null
  }
  const text = (device: string, tag: string, unit: string) => {
    const v = fresh(device, tag)
    return v === null ? '—' : fmtNum(v, unit)
  }

  return (
    <>
      <PageHeader title="Pumping network" subtitle="Green: ON · Grey: OFF · Amber ?: no reading in the last hour. Click a box for details." />
      <Card>
        <div className="overflow-x-auto">
          <svg viewBox="0 0 1560 570" className="min-w-[1200px]" role="img" aria-label="Pumping network diagram">
            <defs>
              <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto">
                <path d="M0 0 L10 5 L0 10 z" fill="#1566b5" />
              </marker>
            </defs>
            {LINKS.map(([a, b]) => {
              const s = at(a)
              const t = at(b)
              const x = s.x + W
              return <path key={a + b} d={`M${x} ${s.y + H / 2} H${x + 25} V${t.y + H / 2} H${t.x}`} fill="none" stroke="#1566b5" strokeWidth={2} markerEnd="url(#arrow)" />
            })}
            {NODES.map((n) => {
              const d = n.device
              return (
                <g key={n.id} onClick={() => d && nav(`/devices/${d}`)} className={d ? 'cursor-pointer' : ''}>
                  <rect x={n.x} y={n.y} width={W} height={H} rx={8} fill="#f1fafd" stroke="#1e3a5f" strokeWidth={1.5} />
                  <text x={n.x + 8} y={n.y + 18} fontSize={13} fontWeight={600} fill="#0f172a">{n.name}</text>
                  {d && (
                    <text x={n.x + 8} y={n.y + 36} fontSize={11} fill="#475569">
                      {n.pumps ? `Sump ${text(d, 'SUMP_LEVEL', 'm')} · ${text(d, 'PT1', 'bar')}` : `Level ${text(d, 'LEVEL', 'm')}`}
                    </text>
                  )}
                  {d && n.pumps && (
                    <>
                      <text x={n.x + 8} y={n.y + 52} fontSize={11} fill="#475569">
                        FM1 {text(d, 'FM1_FLOW_RATE', 'm3/h')} · FM2 {text(d, 'FM2_FLOW_RATE', 'm3/h')}
                      </text>
                      {Array.from({ length: n.pumps }, (_, i) => {
                        const v = fresh(d, `P${i + 1}_STATUS`)
                        return (
                          <g key={i}>
                            <circle cx={n.x + 18 + i * 30} cy={n.y + 72} r={11} fill={v === null ? '#f59e0b' : v ? '#10b981' : '#94a3b8'} />
                            <text x={n.x + 18 + i * 30} y={n.y + 76} fontSize={11} textAnchor="middle" fill="#fff">{v === null ? '?' : i + 1}</text>
                          </g>
                        )
                      })}
                    </>
                  )}
                </g>
              )
            })}
          </svg>
        </div>
      </Card>
      <div className="mt-5"><NetworkAdditions /></div>
    </>
  )
}
