from app.services.dpr import amount, compare, verify

RULE = {"item_pct": 10, "total_pct": 10, "contingency_pct": 5}


def cost(name, value, unit="lakh", kind="cost"):
    return {"kind": kind, "name": name, "value": value, "unit": unit}


def test_units_and_unclear_amounts():
    assert amount("1,250", "lakh") == 125_000_000 and amount("2", "crore") == 20_000_000
    assert amount("10", None) is None and amount("about 10", "lakh") is None


def test_missing_is_not_zero_and_limits_need_reasons():
    base = [cost("Pumps", "100"), cost("Pipes", "200"), cost("Tank", "50")]
    new = [cost("pumps", "130"), cost("Pipes", "2", "crore"), cost("Contingency", "33", kind="contingency")]
    out = compare(base, new, RULE, {})
    rows = {r["key"]: r for r in out["rows"]}
    assert rows["pumps"]["percent"] == 30 and rows["pumps"]["exceeds"] and rows["pipes"]["difference"] == 0
    assert rows["tank"]["revised"] is None and rows["tank"]["difference"] is None
    assert out["approved_total"] == 30_000_000 and out["revised_total"] == 33_000_000
    assert out["unexplained"] == ["pumps", "tank", "(contingency)"]
    assert compare(base, new, None, {})["flags"][0].startswith("No permissible")


def test_extraction_needs_the_source_text():
    pages = ["Pumping machinery cost Rs 120 lakh. Population 45,000."]
    item = {"kind": "cost", "name": "Pumps", "value": "120", "unit": "lakh", "page": 1, "quote": "Pumping machinery cost Rs 120 lakh."}
    good, dropped = verify([item, {**item, "value": "130"}, {**item, "page": 2}, {**item, "quote": "invented 120"}], pages)
    assert len(good) == 1 and dropped == 3 and good[0]["unit"] == "lakh"
    assert verify([{**item, "unit": "crore"}], pages)[0][0]["unit"] is None
