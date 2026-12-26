-- Allow Maintenance Intelligence to save its AI advice runs (same pattern as 0035).
alter table wg.agent_run drop constraint agent_run_agent_check;
alter table wg.agent_run add constraint agent_run_agent_check
    check (agent in ('ask', 'investigator', 'briefing', 'triage', 'tank', 'water_quality', 'treatment', 'energy', 'distribution', 'leakage', 'pressure', 'supervisor', 'data_quality', 'maintenance'));
