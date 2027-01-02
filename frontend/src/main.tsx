import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { startScreenTranslation } from './i18n'

startScreenTranslation()

// built app only: keep it on the phone so it opens without internet
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', async () => {
    await navigator.serviceWorker.register('/sw.js')
    const worker = (await navigator.serviceWorker.ready).active
    const urls = performance.getEntriesByType('resource').map((r) => new URL(r.name))
      .filter((u) => u.origin === window.location.origin && !u.pathname.startsWith('/api/')).map((u) => u.pathname)
    worker?.postMessage({ type: 'keep', urls: ['/', ...new Set(urls)] })
  })
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
