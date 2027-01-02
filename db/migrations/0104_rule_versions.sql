-- Task 2, business rules engine: proposed changes with approval, and the history of every live rule.
create table wg.rule_change (
    id             uuid primary key default gen_random_uuid(),
    domain         text not null check (domain in ('quality', 'alert', 'sla')),
    code           text not null,
    changes        jsonb not null check (jsonb_typeof(changes) = 'object' and changes <> '{}'::jsonb),
    reason         text not null check (length(reason) >= 5),
    effective_from date not null,
    workflow_id    uuid not null references wg.workflow_instance(id),
    created_by     text not null,
    created_at     timestamptz not null default now(),
    applied_at     timestamptz
);
create index rule_change_idx on wg.rule_change(domain, code, created_at desc);

create table wg.rule_history (
    id          bigint generated always as identity primary key,
    domain      text not null,
    code        text not null,
    version     integer not null,
    data        jsonb not null,
    valid_from  timestamptz not null default now(),
    changed_by  text not null,
    unique (domain, code, version)
);
create trigger rule_history_fixed before update or delete on wg.rule_history
    for each row execute function wg.refuse_change();

-- Any change to a live rule is recorded, also one made outside the approval screen.
create or replace function wg.track_rule() returns trigger language plpgsql security definer set search_path = pg_catalog as $$
declare
    d text := tg_argv[0];
    j jsonb := to_jsonb(new);
    c text := case d when 'sla' then (j->>'kind') || ':' || (j->>'level') else j->>'code' end;
begin
    if tg_op = 'UPDATE' and j - 'updated_at' - 'updated_by' = to_jsonb(old) - 'updated_at' - 'updated_by' then
        return new;
    end if;
    insert into wg.rule_history(domain, code, version, data, changed_by)
    select d, c, coalesce(max(version), 0) + 1, j,
           coalesce(nullif(current_setting('wg.actor', true), ''), j->>'updated_by', 'system')
    from wg.rule_history where domain = d and code = c;
    return new;
end $$;
create trigger quality_rule_history after insert or update on wg.quality_rule for each row execute function wg.track_rule('quality');
create trigger alert_rule_history after insert or update on wg.alert_rule for each row execute function wg.track_rule('alert');
create trigger sla_policy_history after insert or update on wg.sla_policy for each row execute function wg.track_rule('sla');

insert into wg.rule_history(domain, code, version, data, changed_by)
select 'quality', code, 1, to_jsonb(r), 'baseline' from wg.quality_rule r
union all select 'alert', code, 1, to_jsonb(r), 'baseline' from wg.alert_rule r
union all select 'sla', kind || ':' || level, 1, to_jsonb(r), 'baseline' from wg.sla_policy r;

revoke all on wg.rule_change, wg.rule_history from wg_tenant_app;
grant select, insert on wg.rule_change to wg_tenant_app;
grant update (applied_at) on wg.rule_change to wg_tenant_app;
grant select on wg.rule_history to wg_tenant_app;
