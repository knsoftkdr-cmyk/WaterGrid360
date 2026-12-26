-- Task 91: AI cost in Indian rupees, easy to read in the Supabase Table Editor (wg.ai_cost_rupees).
-- Token counts are real. Google list price per 10 lakh tokens, checked 22 Dec 2026: $0.30 sent, $2.50 received.
-- Dollar rate: Rs 92.79 (22 Dec 2026 close, provisional). To use a new price or rate, change the numbers in "rates".
-- Runs on a model without a known price, or without token counts, show no cost instead of a guess.
create view wg.ai_cost_rupees with (security_invoker = true) as
with rates as (
    select 'gemini-3.5-flash-lite'::text as model, 0.30::numeric as usd_in, 2.50::numeric as usd_out, 92.79::numeric as inr
), runs as (
    select case r.agent when 'ask' then 'Ask WaterGrid (questions)' when 'triage' then 'Data Quality Triage'
                        when 'investigator' then 'Incident Investigator' when 'briefing' then 'Daily Briefing'
                        else initcap(replace(r.agent, '_', ' ')) end as ai_name,
           (r.input_tokens * p.usd_in + r.output_tokens * p.usd_out) / 1000000 * p.inr as rupees
    from wg.agent_run r left join rates p on p.model = r.model
)
select case when grouping(ai_name) = 1 then 'TOTAL' else ai_name end as "AI name",
       count(*) as "Times used",
       round(sum(rupees), 2) as "Total cost (Rs)",
       round(avg(rupees), 2) as "Cost per use (Rs)",
       count(*) - count(rupees) as "Uses without cost"
from runs group by rollup (ai_name)
order by grouping(ai_name), sum(rupees) desc nulls last;
