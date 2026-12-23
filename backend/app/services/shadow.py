"""AI shadow mode: what the AI suggested, beside what engineers decided and did. Read-only; the AI's
suggestion operates nothing. An accepted suggestion can have led to work orders, so it is not an
independent test; only the engineer can judge whether the AI was right."""

from __future__ import annotations


def shadow_summary(rows: list[dict]) -> dict:
    cases = [{"ref": r["ref"], "incident_status": r["incident_status"], "ai": str(r["content"].get("summary", ""))[:400],
              "decision": r["status"], "note": r["decision_note"], "actual": r["resolution"]} for r in rows]
    decided = [c for c in cases if c["decision"] != "pending"]
    agreed = sum(c["decision"] == "accepted" for c in decided)
    return {"total": len(cases), "agreed": agreed, "disagreed": len(decided) - agreed,
            "waiting": len(cases) - len(decided), "with_outcome": sum(bool(c["actual"]) for c in cases),
            "cases": cases}


def shadow(conn) -> dict:
    rows = conn.execute(
        """select i.ref, i.status incident_status, i.resolution, g.content, g.status, g.decision_note
             from wg.agent_suggestion g join wg.incident i on i.id = g.incident_id
            order by g.created_at desc limit 20""").fetchall()
    return shadow_summary(rows)
