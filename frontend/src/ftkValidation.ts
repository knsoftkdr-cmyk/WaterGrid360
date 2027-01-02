// The server's rules (backend/app/api/ftk.py), checked on the phone so a problem shows beside its field.
// The server still checks everything again.
export const GPS = { latMin: 13.5, latMax: 16.5, lonMin: 76.5, lonMax: 79.5, maxAccuracy: 500 }

export type Problems = Record<string, string>

export function gpsProblem(lat: number, lon: number, accuracy: number): string | null {
  if (accuracy > GPS.maxAccuracy) return `GPS is only accurate to ±${Math.round(accuracy)} m (limit ${GPS.maxAccuracy} m). Move into the open.`
  if (lat < GPS.latMin || lat > GPS.latMax || lon < GPS.lonMin || lon > GPS.lonMax) {
    return `Your position (${lat.toFixed(4)}, ${lon.toFixed(4)}) is outside the scheme area (latitude ${GPS.latMin} to ${GPS.latMax}, longitude ${GPS.lonMin} to ${GPS.lonMax}).`
  }
  return null
}

export function testProblems(t: { site: string; kit_code: string; reagent_lot: string; reagent_expiry: string; note: string; values: string[] }): Problems {
  const found: Problems = {}
  if (!t.site) found.site = 'Choose the site.'
  if (!t.kit_code.trim()) found.kit_code = 'Enter the kit ID.'
  if (!t.reagent_lot.trim()) found.reagent_lot = 'Enter the reagent lot.'
  if (!/^\d{4}-\d{2}-\d{2}$/.test(t.reagent_expiry)) found.reagent_expiry = 'Enter the reagent expiry date.'
  if (t.note.length > 500) found.note = 'Keep the note within 500 characters.'
  const given = t.values.filter((v) => v.trim()).map(Number)
  if (!given.length) found.results = 'Enter at least one test result.'
  else if (given.some((v) => !Number.isFinite(v) || v < 0 || v > 1_000_000)) found.results = 'Each result must be a number from 0 to 1,000,000.'
  return found
}

const LABEL: Record<string, string> = {
  site: 'Site', water_type: 'Water', kit_code: 'Kit ID', reagent_lot: 'Reagent lot', reagent_expiry: 'Reagent expiry',
  lat: 'GPS latitude', lon: 'GPS longitude', accuracy_m: 'GPS accuracy', captured_at: 'Test time', note: 'Note',
  results: 'Results', photos: 'Photos', client_id: 'Record ID',
}

/** The server's reply to a bad request, as text that names each field. */
export function serverMessage(detail: unknown, status: number): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail.length) {
    return detail.map((e: { loc?: (string | number)[]; msg?: string }) => {
      const field = String(e.loc?.[1] ?? '')
      return `${LABEL[field] ?? (field || 'Request')}: ${e.msg ?? 'not accepted'}`
    }).join('; ')
  }
  return `Request failed (${status})`
}

export type TrainingRecord = { username: string; trained_on: string; valid_until: string }
export type KitRecord = { code: string; valid_until: string }

export const TRAINING_MESSAGE = {
  valid: '',
  missing: 'Training required. Contact your administrator.',
  expired: 'Training expired. Please renew your training.',
}

/** The calendar day in India (YYYY-MM-DD), as the server counts it. */
export const dayInIndia = (at: string | number = Date.now()) => new Date(new Date(at).getTime() + 5.5 * 3600_000).toISOString().slice(0, 10)

export function trainingStatus(records: TrainingRecord[], username: string, day: string): keyof typeof TRAINING_MESSAGE {
  const own = records.filter((r) => r.username.toLowerCase() === username.toLowerCase())
  if (own.some((r) => r.trained_on <= day && day <= r.valid_until)) return 'valid'
  return own.some((r) => r.valid_until < day) ? 'expired' : 'missing'
}

export const validKits = (kits: KitRecord[], day: string) => kits.filter((k) => k.valid_until >= day)

/** Kit and reagent problems on the day of the test. */
export function supplyProblems(kits: KitRecord[], kitCode: string, reagentExpiry: string, day: string): Problems {
  const found: Problems = {}
  if (kitCode && !validKits(kits, day).some((k) => k.code === kitCode)) found.kit_code = 'This kit is not registered or has expired. Choose a valid kit.'
  if (reagentExpiry && reagentExpiry < day) found.reagent_expiry = 'This reagent has expired. Use an unexpired reagent.'
  return found
}
