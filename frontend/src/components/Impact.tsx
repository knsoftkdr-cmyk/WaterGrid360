/** Task 069: affected area on an incident and on the Map, and the connections added to the Network page. */
import L from 'leaflet'
import { useEffect, type RefObject } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useLoad } from '../hooks'
import { topologyApi, type Incomplete, type Place } from '../topologyApi'
import { Card, Loading, Notice } from './ui'

const unsureText = (u: Incomplete) => `Pipeline ${u.code} (${u.from ?? 'unknown'} → ${u.to ?? 'unknown'}): ${u.reason}`
const placeText = (p: Place) => [
  !p.registered ? 'not a registered site, so not on the map' : p.lat === null ? 'no map position' : p.approximate ? 'approximate position' : '',
  p.other_supply.length ? `may still be supplied from ${p.other_supply.join(', ')}` : '',
].filter(Boolean).join('; ')

export function AffectedArea({ incidentRef }: { incidentRef: string }) {
  const { data, error } = useLoad(() => topologyApi.impact(incidentRef), incidentRef)
  return (
    <Card title="Potentially affected area" action={data?.origin ? <Link className="text-[12px] text-water-700 hover:underline" to={`/map?incident=${data.incident}`}>Show on map</Link> : undefined}>
      {error ? <Notice kind="error">{error}</Notice> : !data ? <Loading /> : !data.origin ? (
        <p className="text-[13px] text-slate-500">This incident has no site, so the affected area cannot be traced.</p>
      ) : (
        <div className="space-y-2 text-[13px]">
          {!data.open && <p className="text-slate-500">This incident is closed. The list shows the current network.</p>}
          {data.category === 'data_quality' && <p className="text-slate-500">A data-quality incident does not by itself mean supply is affected.</p>}
          <p><b>At:</b> {data.origin.name}</p>
          <p><b>Downstream sites ({data.downstream.length}):</b> {!data.downstream.length && 'none in the recorded network'}</p>
          <ul className="list-disc pl-5">{data.downstream.map((p) => <li key={p.name}>{p.name}{placeText(p) && <span className="text-slate-500"> — {placeText(p)}</span>}</li>)}</ul>
          <p><b>Villages:</b> {data.villages.join(', ') || 'none recorded for these connections'}</p>
          {data.valves.length > 0 && <p><b>Valves on the route:</b> {data.valves.join(', ')} <span className="text-slate-500">(open or closed is not recorded)</span></p>}
          {data.incomplete.map((u) => <p key={u.code} className="text-amber-600">Uncertain: {unsureText(u)}</p>)}
          <p className="text-[11.5px] text-slate-500">Traced from recorded connections and flow direction. It is not a confirmation that supply has stopped.</p>
        </div>
      )}
    </Card>
  )
}

/** On the Map page, /map?incident=REF highlights what is known geographically. No route is drawn for diagram links. */
export function ImpactLayer({ map }: { map: RefObject<L.Map | null> }) {
  const [params, setParams] = useSearchParams()
  const ref = params.get('incident')
  const { data, error } = useLoad(() => (ref ? topologyApi.impact(ref) : Promise.resolve(null)), ref ?? '')

  useEffect(() => {
    const m = map.current
    if (!m || !data || data.incident !== ref) return
    const group = L.featureGroup().addTo(m)
    for (const g of data.geometry) {
      L.geoJSON(g.shape, { style: { color: '#be185d', weight: 4, fillOpacity: 0.1 } }).bindTooltip(document.createTextNode(g.label) as unknown as HTMLElement).addTo(group)
    }
    for (const p of [data.origin, ...data.downstream]) {
      if (!p || p.lat === null || p.lon === null) continue
      const label = `${p === data.origin ? 'Incident site' : 'Downstream'}: ${p.name}${p.approximate ? ' (approximate)' : ''}`
      L.circleMarker([p.lat, p.lon], { radius: p === data.origin ? 17 : 13, color: '#be185d', weight: 3, fill: false, dashArray: p.approximate ? '4 4' : undefined, interactive: true })
        .bindTooltip(document.createTextNode(label) as unknown as HTMLElement).addTo(group)
    }
    if (group.getLayers().length) m.fitBounds(group.getBounds().pad(0.2))
    return () => { group.remove() }
  }, [map, data, ref])

  if (!ref) return null
  const unplaced = data ? data.downstream.filter((p) => p.lat === null).length : 0
  return (
    <div className="rounded-xl bg-white p-4 text-[12.5px] text-slate-700 shadow-sm ring-1 ring-pink-300">
      <p className="font-semibold">Affected area: <Link className="underline" to={`/incidents/${ref}`}>{ref}</Link></p>
      {error && <Notice kind="error">{error}</Notice>}
      {data && <p>Pink rings and shapes are potentially affected.{unplaced > 0 && ` ${unplaced} affected place(s) have no map position; see the incident.`}</p>}
      <button type="button" className="underline" onClick={() => setParams({})}>Clear highlight</button>
    </div>
  )
}

export function NetworkAdditions() {
  const { data } = useLoad(topologyApi.overview)
  const added = data?.links.filter((x) => !x.sources.includes('diagram')) ?? []
  if (!data || (!added.length && !data.incomplete.length)) return null
  return (
    <Card title="Connections from pipeline mapping">
      <ul className="space-y-1 text-[13px]">
        {added.map((x) => <li key={x.from + x.to}>{x.from} → {x.to} <span className="text-slate-500">(verified pipeline {x.pipes.join(', ')})</span></li>)}
        {data.incomplete.map((u) => <li key={u.code} className="text-amber-600">Not used yet: {unsureText(u)}</li>)}
      </ul>
    </Card>
  )
}
