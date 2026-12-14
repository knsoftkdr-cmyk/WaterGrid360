-- AI agents, phase 2: Daily Briefing and Data Quality Triage. Both only read data and write their own run record.
alter table wg.agent_run drop constraint agent_run_agent_check;
alter table wg.agent_run add constraint agent_run_agent_check
    check (agent in ('ask', 'investigator', 'briefing', 'triage'));
create index agent_run_agent_idx on wg.agent_run(agent, created_at desc) where status = 'ok';
