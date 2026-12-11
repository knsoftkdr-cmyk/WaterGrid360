from app.services.quality import classify_reading


def test_zero_missing_null_and_invalid_are_distinct_states():
    """DATA-04 acceptance: numeric zero, no sample and invalid value yield distinct states."""
    zero = classify_reading(True, "0.00", 0, 5000)
    absent = classify_reading(False, None)
    null = classify_reading(True, "N/A")
    invalid = classify_reading(True, "Invalid date")
    out = classify_reading(True, "328.65", 0, 10)
    assert zero.status == "GOOD" and zero.reasons == ()
    assert absent.status == "MISSING" and absent.reasons == ("COMM_LOSS",)
    assert null.status == "BAD" and null.reasons == ("NULL_VALUE",)
    assert invalid.status == "BAD" and invalid.reasons == ("INVALID_PAYLOAD",)
    assert out.status == "BAD" and out.reasons == ("OUT_OF_RANGE",)
    assert len({(r.status, r.reasons) for r in (zero, absent, null, invalid, out)}) == 5


def test_level_with_unit_suffix_is_good():
    assert classify_reading(True, "0.70 m", 0, 5).status == "GOOD"
