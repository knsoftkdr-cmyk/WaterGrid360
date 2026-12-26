"""Incident workflow rules, kept free of the database so they can be tested on their own.

open ──assign──▶ assigned ──start──▶ in_progress ──submit──▶ pending_approval ──approve──▶ closed
                    ▲                    ▲                          │                          │
                    └──── assign ────────┘◀──────── reject ─────────┘◀──────── reopen ─────────┘

Rules (human-in-the-loop, four-eyes):
- submit needs a resolution note, the confirmed cause, at least one piece of evidence and no open work orders;
- the person who submitted the fix cannot approve it;
- if the readings after the fix are not normal, or there are none, the approver must write why it is being closed;
- reject and reopen need a reason;
- acknowledge stops the escalation response timer; acknowledging an unowned incident takes it
  (see services/escalation.py).
"""

from dataclasses import dataclass

STATUSES = ("open", "assigned", "in_progress", "pending_approval", "closed")

# action -> (statuses it is allowed from, status it moves to; None keeps the status)
TRANSITIONS: dict[str, tuple[tuple[str, ...], str | None]] = {
    "assign": (("open", "assigned", "in_progress"), "assigned"),
    "start": (("assigned",), "in_progress"),
    "acknowledge": (("open", "assigned", "in_progress"), None),
    "comment": (STATUSES, None),
    "submit": (("in_progress",), "pending_approval"),
    "approve": (("pending_approval",), "closed"),
    "reject": (("pending_approval",), "in_progress"),
    "reopen": (("closed",), "in_progress"),
}

SEVERITY_FROM_QUALITY = {"critical": "high", "warning": "medium", "info": "low"}


class WorkflowError(ValueError):
    pass


@dataclass
class Step:
    to_status: str
    sets: dict


def plan(action: str, status: str, actor: str, *, assigned_to: str | None = None, note: str | None = None,
         resolution: str | None = None, evidence_count: int = 0, resolved_by: str | None = None,
         open_work_orders: int = 0, telemetry: str | None = None, confirmed_cause: str | None = None,
         ai_verdict: str | None = None, cause_required: bool = False,
         acknowledged_by: str | None = None) -> Step:
    """Check an action against the current state and say what changes. Raises WorkflowError."""
    if action not in TRANSITIONS:
        raise WorkflowError(f"Unknown action '{action}'")
    allowed, target = TRANSITIONS[action]
    if status not in allowed:
        raise WorkflowError(f"Cannot {action} an incident that is {status.replace('_', ' ')}")
    note = (note or "").strip()
    sets: dict = {}
    if action == "assign":
        if not (assigned_to or "").strip():
            raise WorkflowError("Choose who to assign it to")
        sets["assigned_to"] = assigned_to.strip()
    elif action == "acknowledge":
        if acknowledged_by:
            raise WorkflowError(f"Already acknowledged by {acknowledged_by}")
        if not (assigned_to or "").strip():
            # nobody owns it yet: the person acknowledging takes it
            sets["assigned_to"] = actor
            target = "assigned"
    elif action == "comment" and not note:
        raise WorkflowError("Write a comment")
    elif action == "submit":
        if not (resolution or "").strip():
            raise WorkflowError("Describe what was done before sending for approval")
        if cause_required and len((confirmed_cause or "").strip()) < 5:
            raise WorkflowError("Write the confirmed cause (what was actually wrong) before sending for approval")
        if evidence_count < 1:
            raise WorkflowError("Add at least one piece of evidence before sending for approval")
        if open_work_orders:
            raise WorkflowError(f"Finish or cancel the {open_work_orders} open work order(s) before sending for approval")
        sets["resolution"] = resolution.strip()
        sets["resolved_by"] = actor
        if cause_required:
            sets["confirmed_cause"] = confirmed_cause.strip()
            sets["ai_verdict"] = ai_verdict
    elif action == "approve":
        if resolved_by and resolved_by.strip().lower() == actor.strip().lower():
            raise WorkflowError("The person who resolved the incident cannot approve it")
        if telemetry in ("not_normal", "no_data") and len(note) < 10:
            what = "are not back to normal" if telemetry == "not_normal" else "after the fix are not available"
            raise WorkflowError(f"Readings {what}. To close it anyway, write why (at least 10 characters)")
        sets["approved_by"] = actor
    elif action in ("reject", "reopen"):
        if not note:
            raise WorkflowError(f"Give a reason to {action}")
        sets["approved_by"] = None
    return Step(target or status, sets)
