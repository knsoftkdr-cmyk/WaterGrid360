# Mirrant Cloud – Live Discovery (09 Dec 2026, ~13:20–13:35 IST)

Read-only walkthrough of mirrantcloud.com (RWS&S JC Nagi Reddy account). No settings changed, nothing downloaded.

## Platform facts
- Mirrant Cloud UI is backed by **IOsense (Faclon Labs)** APIs: `appserver.iosense.io/api/account/...`
  - Device list: `/devices/{page}/{size}`; latest values: `/deviceData/lastDP`, `/deviceData/lastDataPoints`
  - History: `/deviceData/getData/{devID}/{sensorId}/{startEpochMs}/{endEpochMs}`
  - → For INT-01, ask Mirrant for an official read-only IOsense API key / data-access user, not screen scraping.
- Sampling interval observed: **30 seconds**. Timestamps shown as IST wall-clock.
- Export: per device chart → **XLSX or CSV**, any start/end date + hour/minute.
- Modules: Main Dashboard / WTP / IPS (I/O Lens views), Overview (map + quota + activity), Devices, Contacts, Notifications (activity log, exportable), Triggers (Alert, Action, Notification Schedules, Consumption, Pause Point, Custom), Reports, Dashboards, Clusters.
- Flowmeter devices have **calibration date + certificate upload** fields.

## Account quota (Overview)
| Item | Used / Limit |
|---|---|
| Device | 23 / 23 (but 30 devices listed) |
| Dashboard widget | 1016 / 1016 (full) |
| Trigger | 1 / 10 |
| Contact | 0 / 10 |
| SMS | 0 / 50 |
| Email | 0 / 200 |
| Report | 0 / 200 |

Only trigger: **OVER FLOW – MA263FM_S1 (Balappakona GLBR) Level > 2.9**, alert always. With 0 contacts, alerts reach nobody.
Clusters: 2 test clusters ("total1", "ABC"), 1 device each.

## Device inventory (30)
| Device ID | Name | Type | Tags (unit) | Snapshot 09-12 13:2x | Last data |
|---|---|---|---|---|---|
| MA263FM_C2 | WTP 37 MLD BALAPPAKONA | Custom | CWPH Sump LT (m), Backwash LT (m), CWPH PT (bar), Flow 1 (rate m3/hr, totaliser, today), Pump 1–5 run hrs + today, Pump 1–5 kWh (total/daily/monthly), Pump 1–5 run/trip status | Sump 3.25 m, PT 9.2 bar, Flow 1,728 m3/hr, Tot 7,019,299 m3, today 22,499 m3; P2, P4 ON | live |
| MA262FM_D1 | Clear water Analysers WTP | Custom | pH, NTU, Chlorine (mg/L) | pH 6.78, 0.36 NTU, **Cl 323–324 mg/L** | live |
| MA262FM_AM1 | RAW WATER ANALYSER | Custom | pH, NTU, Pressure, Level, Flow, Total | pH 7.54, 19.17 NTU; pressure/level/flow **empty** | live (partial) |
| MA262FM_AM2 | RAW WATER INLET FLOWMETER | Flowmeter | Flow rate, Totalizer | 0 m3/hr, 2,693,912 m3 | live |
| MA262FM_AM3 | RAWWATER INLET FLOWMWETER 2 | Flowmeter | Flow rate, Totalizer | 0 m3/hr, 1,925,204 m3 | live |
| MA263FM_G2 | INTAKE WELL | Custom | Intake sump LT, Pump 1–3 PT, Flow 1/2, Pump 1–3 run hrs, kWh, status | Sump 0 m, P1 PT 5 bar, flows 0, P1 ON, P1 daily 6,253 kWh | live |
| MA263FM_H2 | Yadiki Pump House | Custom | Sump LT, PT, Flow 1/2, Pump 1–2 run hrs/status, Energy 1, D45/D46 | Sump 2.32 m, 6.8 bar, 126 m3/hr, P1 ON | live |
| MA264FM_VB_N2 | Ekkaluru pump house | Custom | Sump LT, PT-1, Flow 1/2, Pump 1–3 status, Energy 1–3, Total energy, D45–D47 | Sump 3.28 m, 4.6 bar, flows 0, pumps OFF | live |
| MA264FM_VC_N2 | KOTAKONDA PUMP HOUSE1 | Custom | Sump LT, PT-1, Flow 1/2, Pump 1–3 status, Energy 1–3, D45–D47 | Sump 2.28 m, 8.9 bar, flow 0, P3 ON | live |
| MA263FM_K2 | PEDDA VADUGURU PUMP HOUSE | Custom | Sump LT, PT-1/2, Flow 1/2, Pump 1–4 status, Energy 1–4, D48 | Sump 1.24 m, 0.9/0.6 bar, flows 0 | live |
| MA264FM_VE2 | Yaragantapalli Pump house | Custom | Sump LT, PT, Flow 1/2, Pump 1–2, Energy 1–2, D45/D46 | Sump 0.79 m, 0 bar, pump status blank | **13:03 (30 min lag)** |
| MA264FM_VM_N2 | RWS&S OFFICE | Custom | Analog, run hrs, Flow 1/2, pump status, Energy 1–2 | not captured | – |
| MA251FM_AD1 | Aravinda pumphouse | Flowmeter | Flow, Totalizer; cal 10/12/2025 | 106 m3/hr, 1,439,496 m3 | live |
| MA254FM_AH1 | Arjas steel plant, Tadipatri | Flowmeter | cal 04/10/2025 | 105.6 m3/hr, 994,535 m3 | live |
| MA262FM_K1 | Bugga pumphouse municipality | Flowmeter | cal 01/09/2026 | 262.9 m3/hr, 334,274 m3 | live |
| MA251FM_M1 | Municipality Nandalapadu Tapping | Flowmeter | cal 17/11/2026 | 0 m3/hr, 21,070 m3 | live |
| MA247FM_AB1 | Nagarur sump | Flowmeter | no cal date | 48.6 m3/hr, 1,409,185 m3 | **11/07/2026 (5 months stale)** |
| MA253FM_S1 | RWS office Gannevaripalli | Flowmeter | cal 01/12/2025 | 129.5 m3/hr, 347,083 m3 | live |
| MA264FM_NG1 | Sajjaladinne 600mm Flowmeter | Flowmeter | cal 25/05/2026 | 403 m3/hr, 1,394,264 m3 | 13:21 |
| MA2512FM_BM1 | TIDCO Houses | Flowmeter | no cal date | 0 m3/hr, 8,562 m3 | live |
| MA251FM_AH1 | Vanganoor Branch line | Flowmeter | no cal date | 60.3 m3/hr, 503,430 m3 | live |
| – | Suguna sponge steel | Flowmeter | – | not captured | – |
| MA263FM_S1 | BALAPPAKONA GLBR | Piezometer (level) | Level (m) | 0.73 m | live |
| MA263FM_AR1 | A KONDAPURAM GLBR | Piezometer | Level | 1.07 m | live |
| MA263FM_BE1 | G.Venkatampalli GLBR | Piezometer | Level | 0.01 m | live |
| MA263FM_AF1 | Kotakonda GLBR | Piezometer | Level | 0.01 m | live |
| MA263FM_BV1 | Lakshmipalli GLBR | Piezometer | Level | 0.01 m | live |
| MA263FM_BB1 | Turkapalli GLBR | Piezometer | Level | 0.02 m | **06/06/2026 (6 months stale)** |
| MA263FM_AP1 | Yadiki 40KL GLBR | Piezometer | Level | **130.01 m** | 08/12/2026 16:08 |
| MA263FM_N1 | Yadiki GLSR | Piezometer | Level | 0.01 m | live |

## Data-quality findings (evidence for DATA-04 / DATA-07)
1. **Chlorine 323–324 mg/L** at clear-water outlet, still live. Physically implausible for drinking water; likely scaling (e.g. ×1000) or wrong unit, but must be verified by field test.
2. **Stale devices:** Nagarur sump (since 11 Jul), Turkapalli GLBR (since 6 Jun), Yadiki 40KL GLBR (since 8 Dec), Yaragantapalli (~30 min lag). Dashboard shows N/A without explaining why.
3. **Impossible level:** Yadiki 40KL GLBR = 130.01 m.
4. **Flat ~0.01 m levels** at 4 GLBR/GLSR, so the sensor is faulty, dry, or zero-offset.
5. **Physics mismatch:** Intake Well pump 1 ON at 5 bar, but sump level 0 m and both intake flowmeters at 0 m3/hr. Raw-water inlet flowmeters are also 0.
6. **Energy mapping errors:** Intake pump 1 total kWh = monthly kWh (876,187). Ekkaluru "TOTAL ENERGY" monthly 1,207,920 > total 5,978. WTP pump 1 daily kWh last updated 31 May.
7. **Unlabelled tags:** D45, D46, D47, D48 appear in the first tab of several pump houses.
8. **Empty configured tags:** Raw water analyser pressure/level/flow, pump trip status.
9. **Licence:** 30 devices against a 23-device quota, and the widget quota is full.

## Where WaterGrid 360 adds value (vs what Mirrant has)
| Need | Mirrant today | WaterGrid 360 |
|---|---|---|
| Data trust | Raw values, N/A | Quality flags, staleness, range/physics checks, calibration validity (DATA-04/07) |
| Alerts | 1 trigger, 0 contacts | Rule engine + incident → escalation → work order with audit |
| Water balance | Separate totalisers | WTP outlet vs downstream meters, loss per segment (ENG) |
| Energy | kWh per meter | kWh/m3 per pump house, abnormal energy |
| Pumps | Status + run hours | Runtime anomalies, starts/day, predictive maintenance |
| Reservoirs | Level number | Overflow/depletion forecasting (once sensors fixed) |
| Network | SLD image | GIS + hydraulic model |
| Master data | Free-text names, typos | Canonical asset registry: device ID ↔ site ↔ tag ↔ unit (DATA-01/02) |
