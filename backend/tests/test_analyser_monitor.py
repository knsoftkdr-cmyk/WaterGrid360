import pytest

from app.services.analyser_monitor import classify


def check(value, bits=0, age=5, cal="approved", raw=False):
    return classify("chlorine", value, bits, age, 60, (0, 5), cal, raw)


@pytest.mark.parametrize("args,expected", [
    (dict(value=0.5), ("valid", "within")), (dict(value=0.05), ("valid", "violation")),
    (dict(value=0.05, cal="not_approved"), ("valid", "needs_verification")),
    (dict(value=0.05, bits=8), ("suspect", "needs_verification")),
    (dict(value=9), ("invalid", "insufficient")), (dict(value=0.5, age=600), ("stale", "insufficient")),
    (dict(value=None), ("no_data", "insufficient")),
])
def test_violation_is_only_called_for_reliable_readings(args, expected):
    assert check(**args) == expected
