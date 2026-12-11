# WaterGrid 360 – Development Plan (fresh build, real Mirrant data)

Date: 09 Dec 2026
Sources: Pilot Proposal, Master Development Backlog (195 tasks), DATA-01..08 specs, Mirrant Cloud live discovery, exported CSVs in `../mirrant_exports`.

## 1. Goal
Build one platform that turns the Mirrant telemetry into **trusted data → alerts/incidents → human-approved actions → reports** for the JC Nagi Reddy scheme.

- **Read-only towards Mirrant.** WaterGrid never controls pumps, valves or dosing.
- **AI comes last.** It is only added once the data is trusted.

## 2. Tech stack (from Technology Stack doc, trimmed for the pilot)
| Layer | Choice |
|---|---|
| Frontend | React + TypeScript + Vite + Tailwind, Recharts (charts), MapLibre (map, later) |
| Backend | Python 3.11 + FastAPI + psycopg 3 + plain SQL migrations |
| Database | Supabase Postgres + PostGIS (locations) + native monthly partitions for telemetry (TimescaleDB is deprecated on Supabase PG17) |
| Jobs | Simple scheduled workers first; Temporal later |
| Auth | Local users + roles first; Keycloak/OIDC in production |
| Deploy | Docker Compose |

**Deferred until needed:** LangGraph, MLflow, Keycloak, Temporal, GeoServer, EPANET.

## 3. Phases (vertical slices; each ends with something working on real data)

### Phase 0 – Project setup (FND-03/04/05, OPS-01)
- Create the repo structure: `backend/`, `frontend/`, `db/`, `docs/`, `mirrant_exports/`
- Supabase project (hosted Postgres); app tables in private schema `wg`; migrations via `python -m app.cli setup`
- Health endpoint, migrations, test runner, lint
- **Done when:** the UI talks to the API and the API talks to Supabase (`/api/health` shows PostGIS).

### Phase 1 – Asset & tag registry (DATA-01, DATA-02, EDGE-01, EDGE-03)
- **Hierarchy:** Tenant → Scheme → Site (WTP / pump house / GLBR / consumer tap) → Device (Mirrant ID) → Tag (parameter, unit, expected range)
- Seed it from the 30 devices in the discovery file, with canonical names and aliases for the Mirrant spellings
- **Done when:** the UI lists all sites, devices and tags. Each tag shows its unit and last data.

### Phase 2 – Ingestion of Mirrant CSV exports (INT-03, INT-04, INT-06, DATA-03, DATA-08)
- Parser for both Mirrant formats:
  - `;` or `,` separator
  - DD/MM/YYYY date
  - 12-hour clock in IST, stored as UTC
  - unit taken from the header
- Map each file to a tag by file name
- Lineage: keep the original file (SHA-256), import batch, row number
- Idempotent: re-importing the same file adds no duplicates
- Load into the monthly-partitioned table `observation(tag_id, ts, value, quality, batch_id)`
- **Done when:** all ~178 MB are imported, with row counts reconciled against the files.

### Phase 3 – Data-quality engine (DATA-04, DATA-07). ★ First real value
Rules, each giving a flag per reading and a health score per tag:
| Rule | Real case in our data |
|---|---|
| Stale / no data | Nagarur sump (since Jul), Turkapalli (since Jun) |
| Out of physical range | Yadiki 40KL GLBR level 130 m |
| Step change / unit shift | Chlorine 1 → 328 mg/L |
| Flatline / stuck | GLBR levels fixed at 0.01 m |
| Cross-signal physics | Intake pump ON + pressure, but flow 0 |
| Counter sanity | Totaliser decreasing, monthly kWh > total kWh |
| Gaps | Missing 30 s samples |

- **Done when:** a Data Quality dashboard shows each tag as green/amber/red with reason, and an issue can be assigned to a person.

### Phase 4 – Command centre UI (MON-01..03, FND-07, FND-08)
- **Overview:** sites with live status, last data, alerts count
- **Site page:** trends (level, pressure, flow, pump ON/OFF, kWh) with a date range
- **Water quality page:** pH / NTU / chlorine against limits
- **Languages:** English + Telugu labels
- **Done when:** an operator can see the full scheme status from real data.

### Phase 5 – Incidents & work orders (WQM-01..04, OMM-01..03, IAM-03, IAM-06)
- Flow: rules → incident (severity) → acknowledge → assign → work order → close with note/evidence
- Full audit trail
- **Roles:** viewer, operator, engineer, admin
- **Done when:** the "chlorine jump" or "stale sump" case runs end-to-end, from detection to closure.

### Phase 6 – Operational analytics (ENG-01..04, MON-04..06)
- Energy per pump house: kWh per m³
- Pump runtime, starts per day, run-hour anomalies
- Daily flow per site; simple water balance (WTP outlet vs downstream meters)
- Reservoir level trends and fill/drain rates
- **Done when:** a daily operations report is generated automatically.

### Phase 7 – Live Mirrant connector (INT-01, INT-02, INT-05, INT-07)
- The Mirrant backend is IOsense (`appserver.iosense.io`). Get an official read-only API key from Mirrant.
- Incremental sync with checkpoints and retries
- Connector health page
- **Done when:** data arrives automatically every few minutes.

### Later phases (after the pilot core is trusted)
GIS map, hydraulic Digital Twin (EPANET/WNTR), forecasting models, AI agents / copilot, citizen complaints, government MIS exports.

## 4. First vertical slice (as recommended in the backlog)
1. Import the clear-water analyser CSVs.
2. The quality engine detects the chlorine step-change.
3. An incident is created.
4. The operator acknowledges it and raises a work order ("field-verify chlorine analyser").
5. The work order is closed with a note.
6. The audit trail and data-quality report show the whole chain.

## 5. Data still needed from Mirrant / client
- **Re-export for 30 days:** flowmeters, WTP 37 MLD, intake well, raw water analyser, RWS&S office, Suguna
- Official IOsense API access (read-only)
- Tag metadata: real units, sensor ranges, calibration dates
- Meaning of the D45–D48 tags
- Site GPS coordinates and pipeline network (for GIS later)
- Water-quality limits approved by the department (pH, turbidity, residual chlorine)
