-- Source Risk Assessment. No rule set or threshold is seeded: an approved DSS rule set must be entered by the department.
create table wg.water_source (
    id           uuid primary key default gen_random_uuid(),
    scheme_id    uuid not null references wg.scheme(id),
    site_id      uuid references wg.site(id),
    name         text not null check (length(name) between 2 and 150),
    source_type  text not null check (source_type in ('river','reservoir','canal','borewell','open_well',
                     'infiltration_well','summer_storage_tank','intake','other')),
    location     text not null check (length(location) between 2 and 300),
    priority     text check (priority ~ '^P[1-9]$'),
    priority_ref text,
    created_by   text not null,
    created_at   timestamptz not null default now(),
    unique (scheme_id, name),
    check (priority is null or length(priority_ref) >= 3)
);
create table wg.source_risk_rule_set (
    id                      uuid primary key default gen_random_uuid(),
    scheme_id               uuid not null references wg.scheme(id),
    title                   text not null,
    approval_reference      text not null,
    inspection_valid_days   int not null check (inspection_valid_days > 0),
    shortage_lookback_years int not null check (shortage_lookback_years > 0),
    rules                   jsonb not null,
    status                  text not null default 'draft' check (status in ('draft','approved','retired')),
    created_by              text not null,
    created_at              timestamptz not null default now(),
    approved_by             text,
    approved_at             timestamptz
);
create unique index source_rule_one_approved on wg.source_risk_rule_set(scheme_id) where status = 'approved';
create table wg.source_inspection (
    id           uuid primary key default gen_random_uuid(),
    source_id    uuid not null references wg.water_source(id) on delete cascade,
    inspected_on date not null,
    inspector    text not null,
    condition    text not null check (condition in ('adequate','reduced','critical','dry')),
    observations text not null,
    filename     text not null,
    content_type text not null,
    sha256       text not null,
    data         bytea not null,
    status       text not null default 'pending' check (status in ('pending','verified','rejected')),
    recorded_by  text not null,
    created_at   timestamptz not null default now(),
    decided_by   text,
    decided_at   timestamptz
);
create index source_inspection_idx on wg.source_inspection(source_id, inspected_on desc);
create table wg.source_shortage (
    id          uuid primary key default gen_random_uuid(),
    source_id   uuid not null references wg.water_source(id) on delete cascade,
    started_on  date not null,
    ended_on    date check (ended_on >= started_on),
    details     text not null,
    reference   text not null,
    recorded_by text not null,
    created_at  timestamptz not null default now()
);
create index source_shortage_idx on wg.source_shortage(source_id);
create table wg.source_assessment (
    id           uuid primary key default gen_random_uuid(),
    source_id    uuid not null references wg.water_source(id) on delete cascade,
    rule_set_id  uuid references wg.source_risk_rule_set(id),
    assessed_on  date not null,
    inputs       jsonb not null,
    factors      jsonb not null,
    evidence     jsonb not null,
    reasons      jsonb not null,
    risk_level   text not null check (risk_level in ('high','medium','low','insufficient')),
    status       text not null default 'pending' check (status in ('pending','approved','rejected')),
    assessed_by  text not null,
    created_at   timestamptz not null default now(),
    decided_by   text,
    decided_at   timestamptz,
    decision_note text
);
create index source_assessment_idx on wg.source_assessment(source_id, assessed_on desc, created_at desc);

-- Tenant isolation, same chain as migration 0023.
alter table wg.water_source enable row level security;
create policy tenant_isolation on wg.water_source to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));
alter table wg.source_risk_rule_set enable row level security;
create policy tenant_isolation on wg.source_risk_rule_set to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));
do $$
declare t text;
begin
    foreach t in array array['source_inspection','source_shortage','source_assessment'] loop
        execute format('alter table wg.%I enable row level security', t);
        execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (source_id in (select id from wg.water_source)) with check (source_id in (select id from wg.water_source))', t);
    end loop;
end $$;

insert into wg.role_permission (role, permission) values
 ('operator','source.assess'), ('engineer','source.assess'), ('admin','source.assess'),
 ('engineer','source.approve'), ('admin','source.approve'),
 ('engineer','source.rules'), ('admin','source.rules')
on conflict do nothing;
