import { AlertTriangle, CheckCircle2, HelpCircle } from 'lucide-react'
import type { AnswerCheck } from '../api'
import { tr } from '../i18n'

/** Result of the plain-code check of an AI answer. Older answers have no check and show nothing. */
export function CheckBadge({ check }: { check?: AnswerCheck }) {
  if (!check || check.verdict === 'no_figures') return null
  if (check.verdict === 'verified') {
    return (
      <p className="mt-2 flex items-center gap-1 text-[11px] text-emerald-700">
        <CheckCircle2 size={12} className="shrink-0" />{tr('Figures found in the data')} ({check.found}/{check.figures})
      </p>
    )
  }
  const poor = check.verdict === 'insufficient'
  return (
    <div className={`mt-2 rounded-md p-2 text-[11.5px] ${poor ? 'bg-red-50 text-red-800' : 'bg-amber-50 text-amber-800'}`}>
      <p className="flex items-center gap-1 font-semibold">
        {poor ? <HelpCircle size={12} className="shrink-0" /> : <AlertTriangle size={12} className="shrink-0" />}
        {tr(poor ? 'Not enough good data' : 'Check these figures')}{!poor && ` (${check.found}/${check.figures})`}
      </p>
      {poor && <p>{tr('No good recent reading was available. Do not act on this answer alone.')}</p>}
      {check.not_found.length > 0 && <p>{tr('Not found in the data read, so calculated or wrong:')} {check.not_found.join(' · ')}</p>}
    </div>
  )
}
