from datetime import datetime

from app.services.answer_check import cap, cap_items, check, figures

DATA = [{"volume_m3": 771.64, "kwh": 486, "share": 0.923, "day": "2026-12-19", "note": "FM1 at 19 Dec 2026 13:36 IST"}]


def measured(text):
    return [f["text"] for f in figures(text)]


def test_dates_times_codes_and_list_numbers_are_not_figures():
    assert measured("1. On 19 Dec 2026 at 13:36, FM1 and PH-2 of INC-0004 (2026-12-19), Dec 18") == []
    assert measured("772 m3 and 1,234.5 kWh, 0.63 kWh/m3") == ["772 m³", "1,234.5 kWh", "0.63 kWh/m³"]


def test_rounded_figures_and_percentages_are_found():
    r = check("Yadiki pumped **772 m3** with 486 kWh (92%).", DATA)
    assert r["verdict"] == "verified" and r["figures"] == r["found"] == 3


def test_a_figure_that_is_not_in_the_data_is_named():
    r = check("Pumped 772 m3, 500 kWh used.", DATA)
    assert r["verdict"] == "check" and r["not_found"] == ["500 kWh"]
    assert check("The level is 19 m", DATA)["verdict"] == "check"  # 19 is only a date in the data


def test_telugu_answers_are_checked_too():
    assert check("యాడికి 772 m3 పంప్ చేసింది", DATA)["verdict"] == "verified"
    assert check("యాడికి 900 m3 పంప్ చేసింది", DATA)["verdict"] == "check"


def test_figures_without_any_data_are_insufficient():
    assert check("Flow is 55 m3/h", [])["verdict"] == "insufficient"
    assert check("Hello, how can I help?", [])["verdict"] == "no_figures"


def test_only_bad_or_old_readings_are_insufficient():
    now = datetime(2026, 12, 19, 13, 36)
    row = {"value": 3.2, "reading_quality": "good", "at": "19 Dec 2026 12:00 IST"}
    good = [{"latest_readings": [row]}]
    assert check("Level 3.2 m", good, now_ist=now)["verdict"] == "verified"
    old = [{"latest_readings": [{**row, "at": "10 Dec 2026 12:00 IST"}]}]
    assert check("Level 3.2 m", old, now_ist=now)["verdict"] == "insufficient"
    bad = [{"readings_good": 0, "readings_bad_or_sample": 40}]
    assert check("No usable data", bad)["verdict"] == "insufficient"


def test_confidence_is_capped_by_the_evidence():
    assert cap("high", "verified") == "high" and cap("high", "check") == "medium" and cap("medium", "insufficient") == "low"
    causes = [{"cause": "Cable", "likelihood": "high", "evidence": ["486 kWh"]},
              {"cause": "Valve", "likelihood": "high", "evidence": ["999 kWh"]}]
    assert cap_items(causes, "likelihood", ("cause", "evidence"), DATA, "", "check") == 1
    assert [c["likelihood"] for c in causes] == ["high", "medium"] and causes[1]["likelihood_from_ai"] == "high"
