"""Operations / water balance report as an Excel workbook (vertical slice: the report at the end of the flow).

Every figure comes from AnalyticsRepo.operations: nothing is estimated here. A missing figure is left blank with
the reason in the next column, so the report never shows a guess as a measurement.
"""

from io import BytesIO


def operations_workbook(ops: dict, generated_by: str, generated_at: str) -> bytes:
    from openpyxl import Workbook  # imported here so the API still starts if openpyxl is missing
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="0F2A44")
    days = [d["day"] for d in (ops["stations"][0]["days"] if ops["stations"] else ops["balance"]["days"])]

    def sheet(ws, header: list[str], rows: list[list], widths: dict[int, int] | None = None):
        ws.append(header)
        for c in ws[ws.max_row]:
            c.font, c.fill = head, fill
        for r in rows:
            ws.append(r)
        for i in range(1, len(header) + 1):
            ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(i, 14)
        ws.freeze_panes = ws.cell(row=ws.max_row - len(rows) + 1, column=1)

    # ---- summary
    ws = wb.active
    ws.title = "Summary"
    w = ops["window"]
    real = [s for s in ops["stations"] if s["has_real_data"]]
    e = v = 0.0
    for s in real:
        for d in s["days"]:
            if d["kwh_per_m3"]["value"] is not None:
                e += d["energy_kwh"]["value"]
                v += d["volume_m3"]["value"]
    lines = [
        ["WaterGrid 360 — Operations and water balance report"],
        ["JC Nagi Reddy RWS Scheme, Tadipatri"],
        [],
        ["Period", f"{w['first_day']} to {w['last_day']} ({w['days']} complete IST days)"],
        ["Data up to", w["data_end"]],
        ["Generated", f"{generated_at} by {generated_by}"],
        [],
        ["Energy per m³ (days with both meters working)", round(e / v, 3) if v else "not measurable"],
        ["Water pumped on those days (m³)", round(v) if v else "not measurable"],
        ["Energy on those days (kWh)", round(e) if v else "not measurable"],
        [],
        *[[f"Water balance: {b['name']} ({b['from']} → {b['to']})",
           f"{b['summary']['days_measured']} of {b['summary']['days']} days measured; difference "
           + (f"{b['summary']['difference_m3']:,.0f} m³ ({b['summary']['difference_pct']} %)"
              if b['summary']['difference_m3'] is not None else "not measurable")] for b in ops["balance"]["boundaries"]],
        ["Balance rules", "; ".join(ops["balance"]["rules"]) + ". No boundary is confirmed by engineering drawings yet."],
        [],
        ["Rules", f"Readings left out: {ops['rules']['excluded_quality_bits']}. A day needs "
                  f"{round(ops['rules']['min_coverage'] * 100)}% coverage. Nothing is estimated or filled in."],
        ["Stations without real meter data", ", ".join(s["site_name"] for s in ops["stations"] if not s["has_real_data"]) or "none"],
    ]
    for ln in lines:
        ws.append(ln)
    ws["A1"].font = Font(bold=True, size=14, color="0F2A44")
    ws.column_dimensions["A"].width = 46
    ws.column_dimensions["B"].width = 90
    for row in ws.iter_rows(min_row=4):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")

    # ---- water balance
    sheet(wb.create_sheet("Water balance"),
          ["Boundary", "Day", "Inflow (m³)", "Outflow (m³)", "Difference (m³)", "Difference %", "Result", "Why"],
          [[b["name"], d["day"], d["inflow_m3"], d["outflow_m3"], d["difference_m3"], d["difference_pct"],
            d["verdict"], d["reason"]] for b in ops["balance"]["boundaries"] for d in b["days"]], {1: 18, 8: 80})

    # ---- stations
    rows = []
    for s in real:
        for d in s["days"]:
            en, vol, k = d["energy_kwh"] or {}, d["volume_m3"] or {}, d["kwh_per_m3"]
            rows.append([s["site_name"], d["day"], en.get("value"), vol.get("value"), k["value"], d["pumping_hours"],
                         round(min(en.get("coverage", 0), vol.get("coverage", 0)) * 100),
                         k["note"] or en.get("note") or vol.get("note")])
    sheet(wb.create_sheet("Pump stations"),
          ["Station", "Day", "Energy (kWh)", "Water (m³)", "kWh per m³", "Pumping hours", "Coverage %", "Note"],
          rows, {1: 30, 8: 70})

    # ---- pumps
    rows = [[s["site_name"], p["pump"], d["day"], p["hours"], p["starts"]]
            for s in real for d in s["days"] for p in d["pumps"]]
    sheet(wb.create_sheet("Pump runtime"), ["Station", "Pump", "Day", "Run hours", "Starts"], rows, {1: 30})

    # ---- bulk
    rows = [[b["site_name"], *[x["m3"] for x in b["days"]]] for b in ops["bulk"]]
    sheet(wb.create_sheet("Bulk supply"), ["Meter (m³ per day)", *days], rows, {1: 36})

    # ---- reservoirs
    rows = [[r["site_name"], x["day"], x["min"], x["avg"], x["max"], x["readings"], r["note"]]
            for r in ops["reservoirs"] for x in r["days"]]
    sheet(wb.create_sheet("Reservoir levels"), ["Site", "Day", "Min (m)", "Avg (m)", "Max (m)", "Readings", "Note"],
          rows, {1: 30, 7: 50})

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
