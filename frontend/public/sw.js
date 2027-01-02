// Keeps the app itself (page, script, styles, logo) on the phone so it opens without internet.
// API replies are never cached here; see the small offline list in src/api.ts.
const CACHE = 'wg-shell-v1'

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()))

self.addEventListener('message', (e) => {
  if (e.data?.type !== 'keep') return
  e.waitUntil(caches.open(CACHE).then(async (cache) => {
    const keep = new Set(e.data.urls)
    for (const old of await cache.keys()) {
      const path = new URL(old.url).pathname
      if (path.startsWith('/assets/') && !keep.has(path)) await cache.delete(old)
    }
    await Promise.all(e.data.urls.map((u) => cache.add(u).catch(() => undefined)))
  }))
})

self.addEventListener('fetch', (e) => {
  const req = e.request
  const url = new URL(req.url)
  if (req.method !== 'GET' || url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return
  // every screen is the same page; store it once, never under a URL that may carry a reset token
  const key = req.mode === 'navigate' ? '/' : req
  e.respondWith(
    fetch(req)
      .then((res) => {
        if (res.ok) {
          const copy = res.clone()
          e.waitUntil(caches.open(CACHE).then((c) => c.put(key, copy)))
        }
        return res
      })
      .catch(async () => (await caches.match(key, { ignoreVary: true })) ?? Response.error()),
  )
})
