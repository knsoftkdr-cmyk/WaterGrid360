-- Allow Compliance Intelligence to save AI runs, keeping every agent already allowed.
do $$
declare def text;
begin
    select pg_get_constraintdef(oid) into def from pg_constraint
     where conrelid = 'wg.agent_run'::regclass and conname = 'agent_run_agent_check';
    if position('''compliance''' in def) = 0 then
        alter table wg.agent_run drop constraint agent_run_agent_check;
        execute 'alter table wg.agent_run add constraint agent_run_agent_check check (agent = ''compliance'' or '
                || substring(def from 7) || ')';
    end if;
end $$;
