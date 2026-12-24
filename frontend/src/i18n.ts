import { useSyncExternalStore } from 'react'
import { TE_COMPLAINTS } from './i18n-te-complaints'
import { TE_MORE } from './i18n-te-more'

/**
 * Screen language (English / Telugu). The English text in the code is the key; TE holds its Telugu.
 * Text without a Telugu entry stays in English, so nothing ever shows blank. Data (site names, numbers, units,
 * tag codes) is never translated. The choice is kept in this browser.
 */
export type Lang = 'en' | 'te'
export const LANGS: { code: Lang; label: string; short: string }[] = [
  { code: 'en', label: 'English', short: 'EN' },
  { code: 'te', label: 'తెలుగు', short: 'TE' },
]

const KEY = 'wg.lang'
let lang: Lang = (typeof localStorage !== 'undefined' && localStorage.getItem(KEY) === 'te') ? 'te' : 'en'
const listeners = new Set<() => void>()
document.documentElement.lang = lang

export function setLang(next: Lang) {
  lang = next
  localStorage.setItem(KEY, next)
  document.documentElement.lang = next
  listeners.forEach((l) => l())
}

export function getLang(): Lang {
  return lang
}

/** Translate one English UI text into the current language. */
export function tr(text: string): string {
  return lang === 'te' ? TE[text] ?? text : text
}

/** Re-renders the component when the language changes; returns [t, lang, setLang]. */
export function useT(): [(text: string) => string, Lang, (l: Lang) => void] {
  useSyncExternalStore((cb) => { listeners.add(cb); return () => { listeners.delete(cb) } }, () => lang)
  return [tr, lang, setLang]
}

/** Translate a ReactNode only when it is plain text (used by shared components such as Card and Kpi). */
export function trNode<T>(node: T): T | string {
  return typeof node === 'string' ? tr(node) : node
}

const TE: Record<string, string> = {
  // ---- menu and top bar
  Monitoring: 'పర్యవేక్షణ', Analytics: 'విశ్లేషణ', Data: 'డేటా', Operations: 'కార్యకలాపాలు', Admin: 'నిర్వహణ',
  menu: 'మెనూ', Overview: 'సారాంశం', WTP: 'WTP', IPS: 'IPS', Devices: 'పరికరాలు', Map: 'మ్యాప్', Assets: 'ఆస్తులు',
  'Data quality': 'డేటా నాణ్యత', Alerts: 'హెచ్చరికలు', Incidents: 'సంఘటనలు', 'Users & roles': 'వినియోగదారులు & పాత్రలు',
  'Water treatment plant': 'నీటి శుద్ధి కేంద్రం', 'Pumping stations': 'పంపింగ్ స్టేషన్లు', 'Scheme map': 'పథకం మ్యాప్',
  'Operations analytics': 'కార్యకలాపాల విశ్లేషణ',
  'Search menu…': 'మెనూ వెతకండి…', 'Search devices…': 'పరికరాలు వెతకండి…', 'Open menu to search': 'వెతకడానికి మెనూ తెరవండి',
  'Collapse menu': 'మెనూ మూసివేయండి', 'Expand menu': 'మెనూ తెరవండి', 'Toggle menu': 'మెనూ',
  'Alerts needing attention': 'శ్రద్ధ అవసరమైన హెచ్చరికలు', 'Critical data issues': 'తీవ్రమైన డేటా సమస్యలు',
  Warnings: 'హెచ్చరికలు', 'Devices not reporting': 'డేటా పంపని పరికరాలు', 'Data as of': 'డేటా సమయం',
  Telemetry: 'టెలిమెట్రీ', 'Devices reporting': 'డేటా పంపుతున్న పరికరాలు', Sites: 'సైట్లు', 'Critical issues': 'తీవ్రమైన సమస్యలు',
  'Change password': 'పాస్‌వర్డ్ మార్చండి', 'Sign out': 'సైన్ అవుట్', Language: 'భాష', soon: 'త్వరలో',
  'Monitor · Manage · Conserve': 'పర్యవేక్షణ · నిర్వహణ · సంరక్షణ', 'Page not found.': 'పేజీ కనబడలేదు.',

  // ---- sign in and passwords
  'Sign in to continue': 'కొనసాగడానికి సైన్ ఇన్ చేయండి', 'Username or email': 'యూజర్ నేమ్ లేదా ఈమెయిల్', Password: 'పాస్‌వర్డ్',
  'Sign in': 'సైన్ ఇన్', 'Forgot password?': 'పాస్‌వర్డ్ మర్చిపోయారా?', 'Show password': 'పాస్‌వర్డ్ చూపించు', 'Hide password': 'పాస్‌వర్డ్ దాచు',
  'Monitoring only · every action is recorded': 'పర్యవేక్షణ మాత్రమే · ప్రతి చర్య నమోదు అవుతుంది',
  'Reset your password': 'మీ పాస్‌వర్డ్ రీసెట్ చేయండి',
  'Enter the e-mail address of your account. We will send a link to choose a new password.':
    'మీ ఖాతా ఈమెయిల్ ఇవ్వండి. కొత్త పాస్‌వర్డ్ ఎంచుకోవడానికి లింక్ పంపుతాము.',
  'Send reset link': 'రీసెట్ లింక్ పంపండి', 'Back to sign in': 'సైన్ ఇన్‌కు తిరిగి వెళ్ళండి',
  'Reset by e-mail is not set up on this server. Ask your administrator to reset your password.':
    'ఈ సర్వర్‌లో ఈమెయిల్ రీసెట్ ఇంకా సెట్ చేయలేదు. మీ అడ్మినిస్ట్రేటర్‌ను పాస్‌వర్డ్ రీసెట్ చేయమని అడగండి.',
  'Choose a new password': 'కొత్త పాస్‌వర్డ్ ఎంచుకోండి', 'New password': 'కొత్త పాస్‌వర్డ్', 'New password again': 'కొత్త పాస్‌వర్డ్ మళ్ళీ',
  'At least 8 characters, mixing letters with numbers or symbols.': 'కనీసం 8 అక్షరాలు, అక్షరాలతో పాటు అంకెలు లేదా గుర్తులు ఉండాలి.',
  'Save new password': 'కొత్త పాస్‌వర్డ్ సేవ్ చేయండి', 'Password changed': 'పాస్‌వర్డ్ మారింది',
  'You were signed out everywhere. Sign in with your new password.': 'అన్ని చోట్ల సైన్ అవుట్ అయ్యారు. కొత్త పాస్‌వర్డ్‌తో సైన్ ఇన్ చేయండి.',
  'Go to sign in': 'సైన్ ఇన్‌కు వెళ్ళండి', 'The two passwords do not match': 'రెండు పాస్‌వర్డ్‌లు సరిపోలలేదు',

  // ---- page headers, cards and tiles
  'Scheme overview': 'పథకం సారాంశం', 'Scheme flow': 'పథకం ప్రవాహం', 'Pumped flow · last 24 hours': 'పంప్ చేసిన నీరు · గత 24 గంటలు',
  'Storage levels': 'నిల్వ స్థాయిలు', 'Pump houses': 'పంప్ హౌస్‌లు', 'Raw inflow': 'ముడి నీటి రాక', 'Pumps running': 'నడుస్తున్న పంపులు',
  Chlorine: 'క్లోరిన్', Storage: 'నిల్వ', 'Energy today': 'ఈరోజు విద్యుత్', 'open data issues': 'తెరిచి ఉన్న డేటా సమస్యలు',
  'all pump houses': 'అన్ని పంప్ హౌస్‌లు', 'Water Treatment Plant · 37 MLD Balappakona': 'నీటి శుద్ధి కేంద్రం · 37 MLD బాలప్పకోన',
  'Intermediate pumping stations': 'మధ్యంతర పంపింగ్ స్టేషన్లు', 'Process flow': 'ప్రక్రియ ప్రవాహం', Trends: 'ధోరణులు',
  'Plant trends': 'కేంద్రం ధోరణులు', 'Raw vs treated water': 'ముడి నీరు vs శుద్ధి నీరు', 'Residual chlorine': 'మిగిలిన క్లోరిన్',
  Turbidity: 'కలుషితం (టర్బిడిటీ)', 'Raw turbidity': 'ముడి నీటి టర్బిడిటీ', 'Treated turbidity': 'శుద్ధి నీటి టర్బిడిటీ',
  'Raw pH': 'ముడి నీటి pH', 'Treated pH': 'శుద్ధి నీటి pH', Pressure: 'ఒత్తిడి', Flow: 'ప్రవాహం', Pumps: 'పంపులు', Sump: 'సంప్',
  'Sump level': 'సంప్ స్థాయి', 'Delivery flow': 'డెలివరీ ప్రవాహం', 'Header pressure': 'హెడర్ ఒత్తిడి', 'Today volume': 'ఈరోజు పరిమాణం',
  'Intake well': 'ఇంటేక్ బావి', 'Intake flow': 'ఇంటేక్ ప్రవాహం', 'Raw water in': 'వచ్చిన ముడి నీరు', 'Clear water out': 'వెళ్ళిన శుద్ధి నీరు',
  'Clear water sump': 'శుద్ధి నీటి సంప్', 'Backwash tank': 'బ్యాక్‌వాష్ ట్యాంక్', 'Source & treatment': 'మూలం & శుద్ధి',
  'Energy per m³': 'ఒక్క m³ కు విద్యుత్', 'Energy used': 'వాడిన విద్యుత్', 'Water pumped (metered)': 'పంప్ చేసిన నీరు (మీటర్)',
  'Bulk meters, sum': 'బల్క్ మీటర్ల మొత్తం', 'Bulk supply': 'బల్క్ సరఫరా', 'Water balance': 'నీటి సమతుల్యత',
  'Pump stations, day by day': 'పంప్ స్టేషన్లు, రోజు వారీగా', 'Pump runtime (hours per day)': 'పంపు నడిచిన గంటలు (రోజుకు)',
  'Energy per m³ by day': 'రోజు వారీ ఒక్క m³ కు విద్యుత్', 'Reservoir and sump levels (m)': 'రిజర్వాయర్, సంప్ స్థాయిలు (m)',
  'Bulk supply by meter (m³ per day)': 'మీటర్ వారీ బల్క్ సరఫరా (రోజుకు m³)', 'What the data says': 'డేటా ఏం చెబుతోంది',
  'Excel report': 'ఎక్సెల్ రిపోర్ట్', Critical: 'తీవ్రమైనవి', Completeness: 'సంపూర్ణత', 'Rejected rows': 'తిరస్కరించిన వరుసలు',
  'Files imported': 'దిగుమతి చేసిన ఫైళ్లు', 'open issues': 'తెరిచి ఉన్న సమస్యలు', Rules: 'నియమాలు', Details: 'వివరాలు',
  'Audit trail': 'ఆడిట్ చరిత్ర', 'Need attention': 'శ్రద్ధ అవసరం', Open: 'తెరిచి ఉన్నవి', 'In progress': 'పని జరుగుతోంది',
  'Awaiting approval': 'ఆమోదం కోసం', Closed: 'మూసివేసినవి', Acknowledged: 'గుర్తించినవి',
  'Readings checked against limits every few minutes. An alert only tells people; WaterGrid never switches pumps or valves.':
    'ప్రతి కొన్ని నిమిషాలకు రీడింగ్‌లు పరిమితులతో పోల్చబడతాయి. హెచ్చరిక మనుషులకు తెలియజేస్తుంది మాత్రమే; WaterGrid పంపులు, వాల్వ్‌లను ఎప్పుడూ ఆపదు, నడపదు.',
  'Raise → assign → fix → add evidence → approval by a second person → closed, with every step in the audit trail.':
    'నమోదు → అప్పగింపు → సరిచేయడం → ఆధారాలు → రెండవ వ్యక్తి ఆమోదం → మూసివేత, ప్రతి అడుగు ఆడిట్‌లో నమోదు.',
  'Every site of the scheme on the map, coloured by its current state. Click a site for details.':
    'పథకంలోని ప్రతి సైట్ మ్యాప్‌పై, ప్రస్తుత స్థితి ప్రకారం రంగుతో. వివరాల కోసం సైట్‌పై క్లిక్ చేయండి.',
  'Energy per m³, pumping hours, pump runtime, bulk supply, water balance and reservoir levels per day. Real readings only; every figure shows how it was calculated.':
    'రోజు వారీగా ఒక్క m³ కు విద్యుత్, పంపింగ్ గంటలు, బల్క్ సరఫరా, నీటి సమతుల్యత, రిజర్వాయర్ స్థాయిలు. నిజమైన రీడింగ్‌లు మాత్రమే.',
  'Loading…': 'లోడ్ అవుతోంది…',

  // ---- AI
  'Ask WaterGrid': 'WaterGrid ని అడగండి', 'AI daily briefing': 'AI రోజువారీ సారాంశం', 'AI investigation': 'AI పరిశోధన',
  'Data quality agent': 'డేటా నాణ్యత ఏజెంట్', 'AI triage of open issues': 'తెరిచి ఉన్న సమస్యల AI విశ్లేషణ', "Make today's briefing": 'ఈరోజు సారాంశం తయారు చేయండి',
  'Triage with AI': 'AI తో విశ్లేషించండి', 'Investigate with AI': 'AI తో పరిశోధించండి', Refresh: 'తాజా చేయండి',
  'Ask in English or Telugu…': 'తెలుగు లేదా ఇంగ్లీష్‌లో అడగండి…', 'Checking the data…': 'డేటా పరిశీలిస్తోంది…',
  'AI assistant · answers from scheme data · read-only': 'AI సహాయకుడు · పథకం డేటా నుండి జవాబులు · చదవడం మాత్రమే',
  'AI can be wrong: check the sources before acting. It cannot operate pumps or valves.':
    'AI తప్పు కావచ్చు: చర్య తీసుకునే ముందు ఆధారాలు చూడండి. ఇది పంపులు, వాల్వ్‌లను నడపలేదు.',
  'Ask about flows, energy, levels, alerts or incidents. For example:': 'ప్రవాహం, విద్యుత్, స్థాయిలు, హెచ్చరికలు లేదా సంఘటనల గురించి అడగండి. ఉదాహరణకు:',
  Clear: 'తుడిచివేయి', Close: 'మూసివేయి', Send: 'పంపండి',
}
Object.assign(TE, TE_MORE)
for (const [k, v] of Object.entries(TE_COMPLAINTS)) TE[k] ??= v   // earlier wording wins

const ATTRS = ['placeholder', 'title', 'aria-label']
const SKIP = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'CODE', 'PRE'])

function translateText(node: Text) {
  const raw = node.nodeValue
  if (!raw) return
  const key = raw.trim()
  const te = key && TE[key]
  if (!te || te === key) return
  const el = node.parentElement
  if (!el || SKIP.has(el.tagName) || el.closest('[data-notranslate]')) return
  node.nodeValue = raw.replace(key, te)
}

function translateEl(el: Element) {
  if (SKIP.has(el.tagName) || el.closest('[data-notranslate]')) return
  for (const a of ATTRS) {
    const v = el.getAttribute(a)
    const te = v && TE[v.trim()]
    if (te && te !== v) el.setAttribute(a, te)
  }
}

function translateTree(root: Node) {
  if (root.nodeType === Node.TEXT_NODE) return translateText(root as Text)
  if (root.nodeType !== Node.ELEMENT_NODE) return
  translateEl(root as Element)
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT)
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    if (n.nodeType === Node.TEXT_NODE) translateText(n as Text)
    else translateEl(n as Element)
  }
}

/**
 * Translates fixed English texts anywhere on screen (table headings, buttons, notes) when Telugu is chosen,
 * including texts the pages draw later. Exact matches only, so data such as site names and numbers is untouched;
 * mark an element data-notranslate to leave it alone.
 */
export function startScreenTranslation() {
  const run = (muts: MutationRecord[]) => {
    if (lang !== 'te') return
    for (const m of muts) {
      if (m.type === 'characterData') translateText(m.target as Text)
      else if (m.type === 'attributes') translateEl(m.target as Element)
      else m.addedNodes.forEach(translateTree)
    }
  }
  new MutationObserver(run).observe(document.body, {
    subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS,
  })
  if (lang === 'te') translateTree(document.body)
}
