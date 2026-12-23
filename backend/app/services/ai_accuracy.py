"""Task 68: AI accuracy monitoring from saved runs. Counts runs, failures and what engineers decided on
suggestions. This measures acceptance by people, not whether an answer was physically right."""

from __future__ import annotations


def rate(part: int, whole: int) -> int | None:
    return round(100 * part / whole) if whole else None


def summarise(runs: list[dict], decisions: list[dict], days: int) -> dict:
    agents = [{"agent": r["agent"], "runs": r["runs"], "failed": r["failed"],
               "failed_pct": rate(r["failed"], r["runs"]), "last": r["last"],
               "checked": r.get("checked", 0), "unverified": r.get("unverified", 0)} for r in runs]
    n = {d["status"]: d["n"] for d in decisions}
    accepted, rejected = n.get("accepted", 0), n.get("rejected", 0)
    return {"days": days, "agents": agents,
            "suggestions": {"accepted": accepted, "rejected": rejected, "pending": n.get("pending", 0),
                            "accepted_pct": rate(accepted, accepted + rejected)}}


def accuracy(conn, days: int = 30) -> dict:
    runs = conn.execute(
        """select agent, count(*) runs, count(*) filter (where status = 'error') failed, max(created_at) "last",
                  count(*) filter (where tool_calls @> '[{"tool": "number_check"}]') checked,
                  count(*) filter (where tool_calls @> '[{"tool": "number_check", "ok": false}]') unverified
           from wg.agent_run where created_at > now() - make_interval(days => %s)
           group by agent order by agent""", (days,)).fetchall()
    decisions = conn.execute(
        """select status, count(*) n from wg.agent_suggestion
           where created_at > now() - make_interval(days => %s) group by status""", (days,)).fetchall()
    return summarise(runs, decisions, days)
