from datetime import date

import pytest

from app.services.reports import ReportError, _period, to_csv, to_xlsx


def test_period_limits():
    with pytest.raises(ReportError):
        _period(date(2026, 12, 8), date(2026, 12, 1))
    with pytest.raises(ReportError):
        _period(date(2026, 1, 1), date(2026, 12, 1))
    a, b = _period(date(2026, 12, 8), date(2026, 12, 8))
    assert (b - a).total_seconds() == 86400 and a.utcoffset().total_seconds() == 19800  # one IST day


def test_csv_opens_in_excel_with_unicode():
    data = to_csv(["Time (IST)", "Yadiki · Flow (m³/h)"], [["2026-12-08 10:00", 12.5]])
    assert data.startswith("﻿".encode()) and "m³/h".encode() in data


def test_xlsx_has_data_and_about_sheets():
    from openpyxl import load_workbook
    import io
    wb = load_workbook(io.BytesIO(to_xlsx({"Readings": (["Time", "A"], [["t", 1]])}, [("Report", "x")])))
    assert wb.sheetnames == ["Readings", "About"] and wb["Readings"]["B2"].value == 1
