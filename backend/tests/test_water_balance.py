from app.services.water_balance import judge


def test_missing_side_is_not_measurable():
    assert judge(None, 100, None, False)["verdict"] == "not_measurable"
    assert judge(100, None, None, False)["reason"] == "No outflow reading"


def test_zero_meter_is_an_anomaly_not_a_loss():
    r = judge(0, 17291, None, False)
    assert r["verdict"] == "meter_anomaly" and r["difference_m3"] is None


def test_tolerance_difference_and_gain():
    assert judge(1000, 970, None, False)["verdict"] == "balanced"
    r = judge(1000, 900, None, False)
    assert (r["verdict"], r["difference_m3"], r["difference_pct"]) == ("difference", 100.0, 10.0)
    assert judge(1000, 1100, None, False)["verdict"] == "gain"
    assert judge(0, 0, None, False)["verdict"] == "no_flow"


def test_storage_increase_is_subtracted_and_missing_storage_is_said():
    assert judge(1000, 900, 80, True)["verdict"] == "balanced"          # 1000 - 900 - 80 = 20 (2 %)
    assert "Storage change not included" in judge(1000, 900, None, True)["reason"]
