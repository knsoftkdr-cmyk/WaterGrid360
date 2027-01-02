// Field tests are saved on the phone first and then sent, like Task 061 location captures. The server stores each
// client_id once, so sending again never creates a second record.
import { HttpError, session } from './api'
import { serverMessage } from './ftkValidation'
import { retryLater } from './locationQueue'

export type FtkCapture = {
  client_id: string; username: string; site: string; site_name: string; water_type: string; kit_code: string
  reagent_lot: string; reagent_expiry: string; lat: number; lon: number; accuracy_m: number; captured_at: string
  note: string | null; results: { parameter: string; value: number }[]; photos: string[]; error?: string
}
export const FTK_EVENT = 'wg:ftk-queue'

export async function ftkRequest(path: string, body?: unknown): Promise<Response> {
  const res = await fetch(`/api/v1/ftk${path}`, { method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined,
    headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': 'application/json' } })
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail
    throw new HttpError(res.status, serverMessage(detail, res.status))
  }
  return res
}

function run<T>(mode: IDBTransactionMode, action: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open('wg-ftk', 1)
    open.onupgradeneeded = () => open.result.createObjectStore('tests', { keyPath: 'client_id' })
    open.onerror = () => reject(open.error)
    open.onsuccess = () => {
      const db = open.result
      const tx = db.transaction('tests', mode)
      const request = action(tx.objectStore('tests'))
      tx.oncomplete = () => { db.close(); resolve(request.result) }
      tx.onabort = tx.onerror = () => { db.close(); reject(tx.error) }
    }
  })
}
const changed = () => window.dispatchEvent(new Event(FTK_EVENT))

export const ftkQueued = async (username: string) =>
  (await run<FtkCapture[]>('readonly', (s) => s.getAll() as IDBRequest<FtkCapture[]>)).filter((c) => c.username === username)
export async function ftkSave(c: FtkCapture) { await run('readwrite', (s) => s.put(c)); changed() }
export async function ftkDiscard(id: string) { await run('readwrite', (s) => s.delete(id)); changed() }

let sending: Promise<void> | null = null

export function ftkSync(username: string): Promise<void> {
  sending ??= (async () => {
    const token = session.token()
    for (const c of await ftkQueued(username)) {
      if (c.error || !navigator.onLine || !token || session.token() !== token) continue
      const { username: _u, site_name: _n, error: _e, ...body } = c
      try {
        await ftkRequest('/tests', body)
        await ftkDiscard(c.client_id)
      } catch (e) {
        if (retryLater(e)) return
        await ftkSave({ ...c, error: (e as Error).message })
      }
    }
  })().catch(() => undefined).finally(() => { sending = null })
  return sending
}
