# DATA-01 … DATA-08 tracker

Workstream: *Data platform and master data* (Master Development Backlog, rows 30–37).
Status as of **09-Dec-2026**. The same list appears in the app under **Backlog tracker**.

"Done" means the backlog's acceptance criterion is demonstrably met. "In progress" means the code exists but something outside our control is still needed.

| ID | Acceptance criterion | Status | Evidence |
|---|---|---|---|
| DATA-01 | One asset and observation can be resolved across GIS, telemetry and incidents | In progress | `GET /api/v1/resolve/{device}/{tag}` resolves tag → device → site → area → scheme → tenant |
| DATA-02 | Merged records retain lineage and existing external references | In progress | `wg.merge_site()`, `wg.entity_version` trigger, `wg.external_ref` |
| DATA-03 | Restore test recovers consistent connections across stores | In progress | Telemetry + registry + PostGIS + `wg.evidence` (164 source files, SHA-256) |
| DATA-04 | Fixture with numeric zero, no sample and invalid value yields distinct states | **Done** | `tests/test_quality.py`; engine `python -m app.cli quality` |
| DATA-05 | Raw and aggregate retention meets capacity tests and legal policy | In progress | Monthly partitions, change-only storage (5.3 M → 0.82 M rows, 86 MB), `wg.apply_retention()`, CSV export |
| DATA-06 | Historical reports reproduce against pinned schema and formula revisions | In progress | `schema_migrations`; parser + schema version on every batch; `wg.calculation` v1 |
| DATA-07 | Rejected rows can be triaged, corrected and replayed without losing source evidence | **Done** | Data quality page; 2,811 rejected rows kept verbatim; replay flags `CORRECTED` |
| DATA-08 | Counts, hashes, links and sample values reconcile after migration | Needs input | Mirrant history: 4,974,725 rows checked, 0 mismatches (`python -m app.cli reconcile`). The SQLite dataset was not found |

## What is still needed, and from whom

| Needed | From | Unblocks |
|---|---|---|
| Historical SQLite database and incident records (file or location) | KNSOFT / previous system owner | DATA-08 |
| Village / habitation list with LGD codes for the scheme | RWS Tadipatri | DATA-01 |
| GPS coordinates of sites (or a GIS survey) | RWS / GIS team | DATA-01, GIS-01 |
| Calibration certificates (Mirrant shows dates only for 8 meters) | Mirrant | DATA-04 GOOD status, CAL issues |
| Approved quality thresholds (ranges, silence, flatline hours) | RWS + Mirrant | DATA-04 |
| Legal retention period for telemetry (3 years is a placeholder) | RWS | DATA-05 |
| Second Supabase project, or paid PITR, for the restore drill | KNSOFT | DATA-03 |
| Pedda Vaduguru "Pump Run Hours" re-export (two tabs share a name) and Yadiki pump 1 run hours | Mirrant export | Data coverage |

## Real data findings (from the quality engine on the imported exports)

- **Clear water chlorine** (MA262FM_D1): from 4 Nov the analyser reports 10–694 mg/L (expected 0–10). Analyser scaling or fault.
- **Yadiki 40KL GLBR** (MA263FM_AP1): readings of 130 m and −30 m, no data since 8 Dec, 34 % completeness.
- **Kottakonda pump house, flowmeter 1**: up to 10,000,000 m³/h.
- **GLBR levels stuck at 0.01 m** for 12–680 hours (Yadiki GLSR, Kottakonda, Lakshmipalli, G. Venkatampalli).
- **Energy counters decrease** at Pedda Vaduguru, Pedda Ekkaluru and Kottakonda (total kWh going down).
- **Yadiki pump house**: flow for 589 hours while both pump-status signals show stopped. The status signals are probably not wired.
- **No data at all**: Intake well, WTP main panel, raw water analyser, RWS&S office, Nagarur sump, Turkapalli GLBR, Suguna.
- **Rejected source rows**: 2,811 rows of `N/A` values and `Invalid date` (Nagarur sump, RWS office Gannevaripalli).

## Commands

```powershell
cd D:\WaterProject\backend
.venv\Scripts\python -m app.cli setup       # migrations + registry seed
.venv\Scripts\python -m app.cli import      # Mirrant CSVs (idempotent)
.venv\Scripts\python -m app.cli quality     # run quality engine
.venv\Scripts\python -m app.cli reconcile   # DATA-08 reconciliation (~4 min)
.venv\Scripts\python -m app.cli retention   # retention dry run
```
