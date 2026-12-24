import { useState } from 'react'
import { maintenance } from '../api'
import { useLoad } from '../hooks'
import { Card } from './ui'

/** The signed-in user's unread notices (maintenance, review and SLA). Shown only when there are some. */
export function Notifications() {
  const [version, setVersion] = useState(0)
  const notices = useLoad(maintenance.notifications, version, 60_000)
  if (!notices.data?.length) return null
  return (
    <Card title="Your notifications" action={
      <button type="button" onClick={() => maintenance.markRead().then(() => setVersion((v) => v + 1))}
        className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[12px] font-medium hover:bg-slate-50">Mark all as read</button>}>
      <ul className="max-h-48 divide-y divide-slate-100 overflow-y-auto text-[13px]">
        {notices.data.map((n) => <li key={n.id} className="py-1.5" data-notranslate>{n.title}</li>)}
      </ul>
    </Card>
  )
}
