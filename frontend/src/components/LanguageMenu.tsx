import { Check, Languages } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { LANGS, useT } from '../i18n'

/** Language picker for the top bar and the sign-in screen. `dark` = light text on the navy bar. */
export function LanguageMenu({ dark = true }: { dark?: boolean }) {
  const [t, lang, setLang] = useT()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])
  const current = LANGS.find((l) => l.code === lang)!
  return (
    <div ref={box} className="relative">
      <button type="button" onClick={() => setOpen(!open)} aria-label={t('Language')} aria-expanded={open}
        className={`flex items-center gap-1.5 rounded-full px-2.5 py-1.5 text-[13px] font-semibold transition ${dark ? 'text-slate-200 hover:bg-white/10 hover:text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
        <Languages size={18} /> {current.short}
      </button>
      {open && (
        <div className="absolute right-0 z-[70] mt-2 w-40 overflow-hidden rounded-lg bg-white py-1 text-[14px] text-ink shadow-xl ring-1 ring-slate-200">
          {LANGS.map((l) => (
            <button key={l.code} type="button" onClick={() => { setOpen(false); if (l.code !== lang) setLang(l.code) }}
              className={`flex w-full items-center justify-between px-4 py-2.5 text-left hover:bg-slate-50 ${l.code === lang ? 'font-semibold text-water-700' : ''}`}>
              {l.label} {l.code === lang && <Check size={15} />}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
