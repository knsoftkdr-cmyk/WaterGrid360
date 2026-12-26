"""AI usage and cost (task 91): what the AI runs used and what that costs at Google's published price.

Tokens are the real counts Google returned for each run (wg.agent_run). The cost is those tokens times the paid
"Standard" list price below. It is a list-price figure, not a bill: a free-tier key pays nothing. A model that is not
in the table gets no cost at all, never a guess.
"""

# USD per 1 million tokens (input, output including thinking).
PRICES = {"gemini-3.5-flash-lite": (0.30, 2.50)}
PRICE_SOURCE = "https://ai.google.dev/gemini-api/docs/pricing"
PRICE_CHECKED = "2026-12-22"


def cost_usd(model: str, tokens_in: int, tokens_out: int) -> float | None:
    price = PRICES.get(model)
    return None if price is None else (tokens_in * price[0] + tokens_out * price[1]) / 1_000_000


def summarise(rows: list[dict]) -> dict:
    """rows: one per day, agent, actor and model, with runs, failed, unmetered, tokens_in, tokens_out."""
    def group(key: str) -> list[dict]:
        out: dict = {}
        for r in rows:
            g = out.setdefault(r[key], {key: r[key], "runs": 0, "failed": 0, "tokens_in": 0, "tokens_out": 0,
                                        "cost_usd": 0.0, "unpriced_runs": 0})
            _add(g, r)
        return list(out.values())

    total = {"runs": 0, "failed": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0, "unpriced_runs": 0}
    for r in rows:
        _add(total, r)
    by_cost = lambda g: (-g["cost_usd"], -g["runs"])  # noqa: E731
    return {"total": total, "by_agent": sorted(group("agent"), key=by_cost),
            "by_user": sorted(group("actor"), key=by_cost),
            "by_day": sorted(group("day"), key=lambda g: g["day"], reverse=True),
            "prices": [{"model": m, "input_per_million": p[0], "output_per_million": p[1]} for m, p in PRICES.items()],
            "price_source": PRICE_SOURCE, "price_checked": PRICE_CHECKED}


def _add(g: dict, r: dict) -> None:
    g["runs"] += r["runs"]
    g["failed"] += r["failed"]
    g["tokens_in"] += r["tokens_in"]
    g["tokens_out"] += r["tokens_out"]
    cost = cost_usd(r["model"], r["tokens_in"], r["tokens_out"])
    if cost is not None:
        g["cost_usd"] += cost
    # no price for the model, or Google's counts were not stored: these runs are missing from the cost
    g["unpriced_runs"] += r["runs"] if cost is None else r["unmetered"]


def usage(conn, days: int) -> dict:
    rows = conn.execute(
        """select (r.created_at at time zone 'Asia/Kolkata')::date::text as day, r.agent, r.actor, r.model,
                  count(*)::int runs, (count(*) filter (where r.status = 'error'))::int failed,
                  (count(*) filter (where r.input_tokens is null))::int unmetered,
                  coalesce(sum(r.input_tokens), 0)::bigint tokens_in, coalesce(sum(r.output_tokens), 0)::bigint tokens_out
           from wg.agent_run r left join wg.app_user u on u.username = r.actor
           where (r.created_at at time zone 'Asia/Kolkata')::date > (now() at time zone 'Asia/Kolkata')::date - %s::int
             and (coalesce(current_setting('wg.tenant_id', true), '') in ('', '*')
                  or u.tenant_id::text = current_setting('wg.tenant_id', true))
           group by 1, 2, 3, 4""", (days,)).fetchall()
    return {"days": days, **summarise(rows)}
