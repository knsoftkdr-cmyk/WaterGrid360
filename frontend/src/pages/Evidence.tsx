import { useState } from 'react'
import { evidenceFiles } from '../api'
import { Btn, ErrorLine, Grid, inputCls, useAction } from '../components/platform'
import { Card, Loading, PageHeader } from '../components/ui'
import { formatIST, useLoad } from '../hooks'
import { tr } from '../i18n'

const SCAN = { clean: 'Antivirus passed', basic: 'Basic check passed' }
const AREA = { incident: 'Incident', maintenance: 'Maintenance', form: 'Field form', document: 'Document', dpr: 'DPR' } as const
type Area = keyof typeof AREA

/** Task 9: every stored photo and document, with its hash and safety check. */
export function Evidence() {
  const act = useAction()
  const [q, setQ] = useState('')
  const [asked, setAsked] = useState('')
  const [area, setArea] = useState<Area | ''>('')
  const { data, error } = useLoad(() => evidenceFiles.list(asked), asked)
  return (
    <>
      <PageHeader title="Evidence files" subtitle="Every photo and PDF that people uploaded in this app, in one place">
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); setAsked(q.trim()) }}>
          <input className={inputCls} type="search" aria-label={tr('Search')} placeholder={tr('Reference, file or person')} value={q} onChange={(e) => setQ(e.target.value)} /><Btn type="submit">Search</Btn>
        </form>
      </PageHeader>
      <ErrorLine>{act.error || error}</ErrorLine>
      <div className="space-y-5">
      <Card title="Files" action={<select aria-label={tr('Came from')} className="rounded border border-slate-200 bg-white px-2 py-1 text-xs" value={area} onChange={(e) => setArea(e.target.value as Area | '')}>
        <option value="">{tr('All files')}</option>{(Object.keys(AREA) as Area[]).map((a) => <option key={a} value={a}>{tr(AREA[a])}</option>)}</select>}>
        {!data ? !error && <Loading /> : (
          <Grid head={['File', 'Came from', 'Uploaded', 'Safety check', '']} empty="No files found.">
            {data.filter((f) => !area || f.area === area).map((f) => (
              <tr key={`${f.area}-${f.id}`}>
                <td className="break-all">{f.filename}<div className="text-xs text-slate-500">{Math.ceil(f.size_bytes / 1024)} KB</div></td>
                <td><b className="font-medium">{tr(AREA[f.area])}</b> {f.ref}<div className="text-xs text-slate-500">{f.title}</div></td>
                <td className="whitespace-nowrap">{formatIST(f.at)}<div className="text-xs text-slate-500">{f.actor}</div></td>
                <td>{tr(f.scan_status ? SCAN[f.scan_status] : 'Added before checks began')}</td>
                <td><Btn plain disabled={act.busy} onClick={() => act.run(() => evidenceFiles.open(f.area, f.id, f.filename))}>Download</Btn></td>
              </tr>
            ))}
          </Grid>
        )}
      </Card>
      </div>
    </>
  )
}
