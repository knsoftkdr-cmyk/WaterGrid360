-- Task 21: allow the Tank management agent to save its runs.
alter table wg.agent_run drop constraint agent_run_agent_check;
alter table wg.agent_run add constraint agent_run_agent_check
    check (agent in ('ask', 'investigator', 'briefing', 'triage', 'tank'));
