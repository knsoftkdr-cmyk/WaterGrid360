from app.services.shadow import shadow_summary


def row(status, resolution=None):
    return {"ref": "INC-1", "incident_status": "open", "resolution": resolution, "content": {"summary": "s"},
            "status": status, "decision_note": None}


def test_counts_agreement_and_outcomes():
    s = shadow_summary([row("accepted", "fixed"), row("rejected"), row("pending")])
    assert (s["total"], s["agreed"], s["disagreed"], s["waiting"], s["with_outcome"]) == (3, 1, 1, 1, 1)


def test_empty():
    assert shadow_summary([])["total"] == 0
