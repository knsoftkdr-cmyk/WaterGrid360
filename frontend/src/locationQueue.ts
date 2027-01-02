// Location captures are always saved on the phone first (IndexedDB), then sent. Each carries its own client_id and the
// server stores a client_id only once, so sending again after a lost reply never creates a second record.
import { HttpError, location, session, type LocationCapture } from './api'

export type QueuedCapture = LocationCapture & {
  username: string
  site_code: string
  site_name: string
  error?: string // the server refused it; it waits for the officer to retry or remove it
}

export const QUEUE_EVENT = 'wg:location-queue'
export const SENT_EVENT = 'wg:location-sent'

function run<T>(mode: IDBTransactionMode, action: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open('wg-location', 1)
    open.onupgradeneeded = () => open.result.createObjectStore('captures', { keyPath: 'client_id' })
    open.onerror = () => reject(open.error)
    open.onsuccess = () => {
      const db = open.result
      const tx = db.transaction('captures', mode)
      const request = action(tx.objectStore('captures'))
      tx.oncomplete = () => { db.close(); resolve(request.result) }
      tx.onabort = tx.onerror = () => { db.close(); reject(tx.error) }
    }
  })
}

const changed = () => window.dispatchEvent(new Event(QUEUE_EVENT))

export async function queued(username: string): Promise<QueuedCapture[]> {
  const all = await run<QueuedCapture[]>('readonly', (s) => s.getAll() as IDBRequest<QueuedCapture[]>)
  return all.filter((c) => c.username === username).sort((a, b) => a.captured_at.localeCompare(b.captured_at))
}

export async function enqueue(capture: QueuedCapture) {
  await run('readwrite', (s) => s.put(capture))
  changed()
}

export async function discard(clientId: string) {
  await run('readwrite', (s) => s.delete(clientId))
  changed()
}

/** True when the failure is worth trying again without the officer doing anything. */
export function retryLater(e: unknown): boolean {
  return !(e instanceof HttpError) || e.status === 401 || e.status === 408 || e.status === 429 || e.status >= 500
}

let sending: Promise<void> | null = null
let again = false

async function sendAll(username: string) {
  const token = session.token()
  for (const c of await queued(username)) {
    if (c.error || !navigator.onLine || !token || session.token() !== token) continue
    const { username: _u, site_code, site_name: _n, error: _e, ...body } = c
    try {
      await location.submit(site_code, body)
      await discard(c.client_id)
      window.dispatchEvent(new CustomEvent(SENT_EVENT, { detail: site_code }))
    } catch (e) {
      if (retryLater(e)) return
      await enqueue({ ...c, error: (e as Error).message })
    }
  }
}

/** Send what is waiting. Calls made while a send is running share it. */
export function sync(username: string): Promise<void> {
  again = true // something may have been added after the running send read the queue
  sending ??= (async () => {
    while (again) {
      again = false
      await sendAll(username).catch(() => undefined)
    }
    sending = null
  })()
  return sending
}
