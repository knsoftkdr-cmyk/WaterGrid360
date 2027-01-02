-- Task 087: laboratory samples, results, reports and chain of custody.
insert into wg.app_role(code, name, description, rank) values
 ('lab_technician', 'Lab Technician', 'Collects, receives and tests water samples.', 2),
 ('lab_officer', 'Lab Officer', 'Reviews and approves or rejects laboratory results.', 3)
on conflict (code) do nothing;
insert into wg.role_permission(role, permission)
select r, 'lab.collect' from unnest(array['operator', 'engineer', 'supervisor', 'lab_technician', 'admin']) r
union all select r, 'lab.test' from unnest(array['lab_technician', 'admin']) r
union all select r, 'lab.review' from unnest(array['lab_officer', 'admin']) r
on conflict do nothing;

create table wg.lab_limit (
    parameter   text primary key,
    name        text not null,
    unit        text not null,
    min_value   numeric,
    max_value   numeric,
    standard    text not null default 'IS 10500:2012',
    approved_by text,                -- null: not yet approved, so results are never marked Pass or Fail
    approved_at timestamptz
);
-- The first three are the limits WaterGrid360 already applies. The rest wait for a lab officer's approval.
insert into wg.lab_limit(parameter, name, unit, min_value, max_value, approved_by, approved_at) values
 ('ph', 'pH', 'pH', 6.5, 8.5, 'system: existing app limit', now()),
 ('turbidity', 'Turbidity', 'NTU', null, 1.0, 'system: existing app limit', now()),
 ('chlorine', 'Residual chlorine', 'mg/L', 0.2, 1.0, 'system: existing app limit', now()),
 ('tds', 'Total dissolved solids', 'mg/L', null, 500, null, null),
 ('hardness', 'Total hardness (as CaCO3)', 'mg/L', null, 200, null, null),
 ('chloride', 'Chloride', 'mg/L', null, 250, null, null),
 ('fluoride', 'Fluoride', 'mg/L', null, 1.0, null, null),
 ('nitrate', 'Nitrate', 'mg/L', null, 45, null, null),
 ('ecoli', 'E. coli', 'count/100 mL', null, 0, null, null),
 ('coliform', 'Total coliform', 'count/100 mL', null, 0, null, null);

create sequence wg.lab_sample_number;
create table wg.lab_sample (
    id            uuid primary key default gen_random_uuid(),
    sample_code   text not null unique
                  default 'WS-' || to_char(now(), 'YYYY') || '-' || lpad(nextval('wg.lab_sample_number')::text, 6, '0'),
    site_id       uuid not null references wg.site(id),
    device_id     uuid references wg.device(id),
    water_type    text not null check (water_type in ('treated', 'raw', 'source')),
    status        text not null default 'collected'
                  check (status in ('collected', 'received', 'tested', 'approved', 'rejected')),
    collected_by  text not null,
    collected_at  timestamptz not null,
    received_by   text,
    received_at   timestamptz,
    tested_by     text,
    tested_at     timestamptz,
    analyst       text,
    reviewed_by   text,
    reviewed_at   timestamptz,
    review_note   text,
    retest_of     uuid unique references wg.lab_sample(id),
    source        text not null default 'manual',  -- a future government laboratory feed sets its own name
    external_ref  text,                            -- and its own sample number, stored once
    unique (source, external_ref),
    check (reviewed_by is null or lower(reviewed_by) <> lower(tested_by))
);
create index lab_sample_site_idx on wg.lab_sample(site_id, collected_at desc);

create table wg.lab_result (
    sample_id  uuid not null references wg.lab_sample(id) on delete cascade,
    parameter  text not null references wg.lab_limit(parameter),
    value      numeric not null check (value >= 0),
    unit       text not null,
    method     text not null,
    min_value  numeric,               -- the limit as it was when tested
    max_value  numeric,
    outcome    text not null check (outcome in ('pass', 'fail', 'not_assessed')),
    primary key (sample_id, parameter)
);
create table wg.lab_report (
    id         uuid primary key default gen_random_uuid(),
    sample_id  uuid not null references wg.lab_sample(id) on delete cascade,
    filename   text not null,
    media_type text not null,
    data       bytea not null
);
create table wg.lab_event (            -- custody and verification history; never changed
    id        bigint generated always as identity primary key,
    sample_id uuid not null references wg.lab_sample(id) on delete cascade,
    at        timestamptz not null default clock_timestamp(),
    actor     text not null,
    event     text not null,
    note      text
);

alter table wg.lab_sample enable row level security;
create policy tenant_isolation on wg.lab_sample to wg_tenant_app
    using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site));
do $$ declare t text; begin
  foreach t in array array['lab_result', 'lab_report', 'lab_event'] loop
    execute format('alter table wg.%I enable row level security', t);
    execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (sample_id in '
                   '(select id from wg.lab_sample)) with check (sample_id in (select id from wg.lab_sample))', t);
  end loop;
end $$;
revoke all on wg.lab_limit, wg.lab_sample, wg.lab_result, wg.lab_report, wg.lab_event from wg_tenant_app;
grant select on wg.lab_limit to wg_tenant_app;
grant update (approved_by, approved_at) on wg.lab_limit to wg_tenant_app;
grant select, insert, update on wg.lab_sample to wg_tenant_app;
grant select, insert on wg.lab_result, wg.lab_report, wg.lab_event to wg_tenant_app;
grant usage on sequence wg.lab_sample_number to wg_tenant_app;
