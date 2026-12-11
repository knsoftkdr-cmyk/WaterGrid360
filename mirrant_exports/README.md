# Mirrant Cloud exports (09 Dec 2026)

These files were exported from mirrantcloud.com device charts as CSV. Each file holds one parameter, sampled every 30 seconds.

- **Folder name:** device ID. See `../docs/Mirrant_Cloud_Live_Discovery_2026-12-09.md` for which site each ID is.
- **File name:** `<deviceID>__<tab>__<n>_<parameter>.csv`
- **Format:** `"Date";"Time";"<PARAM><unit>"`. Date is DD/MM/YYYY, time is 12-hour IST wall clock. Flowmeter-type files use a comma separator.

## Coverage
| Devices | Range | Notes |
|---|---|---|
| MA262FM_D1 (Clear water analyser) | 09 Oct → 09 Dec (60 days) | pH, NTU, chlorine. Chlorine ~1 mg/L in Oct, ~328 mg/L now |
| MA263FM_H2, MA264FM_VB_N2, MA264FM_VC_N2, MA263FM_K2 (pump houses) | 09 Nov → 09 Dec (30 days) | Level, pressure, flow, pump status, run hours, kWh, D45–D48 |
| MA263FM_S1, AR1, BE1, AF1, BV1, AP1, N1 (GLBR/GLSR level) | 30 days | `__main.csv` = level |
| MA264FM_VE2 (Yaragantapalli) | 30 days, partial | Stopped after the first file |
| Flowmeter-type devices (MA251FM_*, MA254FM_AH1, MA262FM_K1/AM2/AM3, MA253FM_S1, MA264FM_NG1, MA2512FM_BM1, MA247FM_AB1) | **24 hours only** | Flow rate (30 s), hourly total, daily total (from 01 Dec). The date picker on this page type was not applied |

## Not exported
- MA263FM_C2 (WTP 37 MLD)
- MA263FM_G2 (Intake well)
- MA262FM_AM1 (Raw water analyser; the page froze Chrome)
- MA264FM_VM_N2 (RWS&S office)
- Suguna sponge steel
- MA263FM_BB1 (Turkapalli; no data since June)

## Known gaps in this export
- **MA263FM_K2:** it has two tabs named "Pump Run Hours". The second tab overwrote the first tab's files, so pumps 1–2 run hours are missing.
- **MA263FM_H2:** Pump Run Hours files 1–2 (pump 1) are missing. Only the older un-numbered copies from the first run remain.
- **Delete if not needed:** the `TEST/` folder and `x.csv` (page blob, not data).
