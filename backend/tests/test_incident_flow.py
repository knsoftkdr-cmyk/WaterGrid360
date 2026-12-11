import pytest

from app.services.incident_flow import WorkflowError, plan


def test_happy_path():
    assert plan("assign", "open", "AE", assigned_to="Lineman Ravi").to_status == "assigned"
    assert plan("start", "assigned", "Lineman Ravi").to_status == "in_progress"
    step = plan("submit", "in_progress", "Lineman Ravi", resolution="Recalibrated analyser", evidence_count=1)
    assert step.to_status == "pending_approval" and step.sets["resolved_by"] == "Lineman Ravi"
    step = plan("approve", "pending_approval", "EE Tadipatri", resolved_by="Lineman Ravi")
    assert step.to_status == "closed" and step.sets["approved_by"] == "EE Tadipatri"


def test_submit_needs_resolution_and_evidence():
    with pytest.raises(WorkflowError, match="Describe"):
        plan("submit", "in_progress", "A", evidence_count=1)
    with pytest.raises(WorkflowError, match="evidence"):
        plan("submit", "in_progress", "A", resolution="done", evidence_count=0)


def test_four_eyes_approval():
    with pytest.raises(WorkflowError, match="cannot approve"):
        plan("approve", "pending_approval", "ravi ", resolved_by="Ravi")


def test_reject_and_reopen_need_reason():
    with pytest.raises(WorkflowError, match="reason"):
        plan("reject", "pending_approval", "EE")
    assert plan("reject", "pending_approval", "EE", note="photo unclear").to_status == "in_progress"
    assert plan("reopen", "closed", "EE", note="fault again").to_status == "in_progress"


def test_illegal_transitions():
    with pytest.raises(WorkflowError, match="Cannot approve"):
        plan("approve", "open", "EE")
    with pytest.raises(WorkflowError, match="Cannot start"):
        plan("start", "open", "A")
    with pytest.raises(WorkflowError, match="assign"):
        plan("assign", "open", "AE", assigned_to="  ")
    assert plan("comment", "closed", "A", note="fyi").to_status == "closed"
