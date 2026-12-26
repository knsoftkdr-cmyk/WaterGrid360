import { AlertTriangle, CheckCircle2, HelpCircle } from 'lucide-react'
import { incidents } from '../api'
import { useLoad } from '../hooks'

const LOOK = {
  normal: { title: 'Readings are back to normal', cls: 'border-emerald-200 bg-emerald-50 text-emerald-800', icon: <CheckCircle2 size={15} /> },
  not_normal: { title: 'Readings are not normal yet', cls: 'border-red-200 bg-red-50 text-red-800', icon: <AlertTriangle size={15} /> },
  no_data: { title: 'Cannot check yet', cls: 'border-amber-200 bg-amber-50 text-amber-800', icon: <HelpCircle size={15} /> },
  not_linked: { title: 'No automatic check', cls: 'border-slate-200 bg-slate-50 text-slate-700', icon: <HelpCircle size={15} /> },
}

/** Shown to the approver: did the readings come back to normal after the fix? */
export function ClosureCheck({ incidentRef }: { incidentRef: string }) {
  const r = useLoad(() => incidents.closureCheck(incidentRef), incidentRef)
  if (r.error) return <p className="mb-3 text-[12px] text-red-700">{r.error}</p>
  if (!r.data) return <p className="mb-3 text-[12px] text-slate-500">Checking the readings…</p>
  const look = LOOK[r.data.status]
  return (
    <div className={`mb-3 rounded-lg border p-2.5 text-[12px] ${look.cls}`}>
      <div className="flex items-center gap-1.5 font-semibold">{look.icon}<span>{look.title}</span></div>
      <p className="mt-1">{r.data.message}</p>
      {(r.data.status === 'not_normal' || r.data.status === 'no_data') && <p className="mt-1">To close it anyway, write why in the box below.</p>}
    </div>
  )
}
