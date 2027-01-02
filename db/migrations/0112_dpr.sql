-- DPR documents (versioned), extracted values with their source, cost comparison rules. No payments or funding.
create table wg.project_dpr (
    id        uuid primary key default gen_random_uuid(),
    scheme_id uuid not null references wg.scheme(id),
    title     text not null check (length(title) between 3 and 200)
);
create unique index project_dpr_title on wg.project_dpr(scheme_id, lower(title));
create table wg.dpr_version (
    id              uuid primary key default gen_random_uuid(),
    dpr_id          uuid not null references wg.project_dpr(id),
    version         integer not null,
    status          text not null default 'draft' check (status in ('draft', 'submitted', 'approved', 'rejected')),
    extraction_note text,
    created_by      text not null,
    created_at      timestamptz not null default now(),
    submitted_by    text,
    submitted_at    timestamptz,
    reviewed_by     text,
    reviewed_at     timestamptz,
    review_note     text check (length(review_note) <= 500),
    unique (dpr_id, version),
    check (reviewed_by is null or (lower(reviewed_by) <> lower(submitted_by) and lower(reviewed_by) <> lower(created_by)))
);
create unique index dpr_one_open on wg.dpr_version(dpr_id) where status in ('draft', 'submitted');
create table wg.dpr_file (
    id          uuid primary key default gen_random_uuid(),
    version_id  uuid not null references wg.dpr_version(id),
    kind        text not null check (kind in ('dpr', 'drawing', 'supporting')),
    filename    text not null,
    media_type  text not null,
    data        bytea not null,
    uploaded_by text not null,
    uploaded_at timestamptz not null default now()
);
create table wg.dpr_value (
    id         uuid primary key default gen_random_uuid(),
    version_id uuid not null references wg.dpr_version(id),
    kind       text not null check (kind in ('parameter', 'assumption', 'cost', 'contingency')),
    name       text not null check (length(name) between 2 and 200),
    value      text not null check (length(value) between 1 and 500),
    unit       text,                       -- for money: INR, lakh or crore
    page       integer,
    quote      text,
    source     text not null check (source in ('ai', 'manual')),
    edited_by  text
);
create table wg.dpr_justification (
    version_id uuid not null references wg.dpr_version(id),
    name       text not null,              -- normalised component name
    text       text not null check (length(text) between 5 and 1000),
    written_by text not null,
    written_at timestamptz not null default now(),
    primary key (version_id, name)
);
create table wg.dpr_rule (
    scheme_id           uuid primary key references wg.scheme(id),
    item_pct            numeric not null check (item_pct >= 0),
    total_pct           numeric not null check (total_pct >= 0),
    contingency_pct     numeric not null check (contingency_pct >= 0),
    rule_reference      text not null check (length(rule_reference) between 3 and 200),
    set_by              text not null,
    set_at              timestamptz not null default now()
);
-- files and values of a submitted, approved or rejected version are part of the record
create or replace function wg.dpr_frozen() returns trigger language plpgsql as $$
declare s text;
begin
  select status into s from wg.dpr_version where id = coalesce(new.version_id, old.version_id);
  if s <> 'draft' then raise exception 'This DPR version can no longer be changed'; end if;
  if tg_op = 'DELETE' then return old; end if;
  return new;
end $$;
create trigger dpr_value_frozen before insert or update or delete on wg.dpr_value for each row execute function wg.dpr_frozen();
create trigger dpr_file_frozen before insert or update or delete on wg.dpr_file for each row execute function wg.dpr_frozen();

alter table wg.project_dpr enable row level security;
alter table wg.dpr_rule enable row level security;
create policy tenant_isolation on wg.project_dpr to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));
create policy tenant_isolation on wg.dpr_rule to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));
alter table wg.dpr_version enable row level security;
create policy tenant_isolation on wg.dpr_version to wg_tenant_app
    using (dpr_id in (select id from wg.project_dpr)) with check (dpr_id in (select id from wg.project_dpr));
do $$ declare t text; begin
  foreach t in array array['dpr_file', 'dpr_value', 'dpr_justification'] loop
    execute format('alter table wg.%I enable row level security', t);
    execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (version_id in (select id from '
                   'wg.dpr_version)) with check (version_id in (select id from wg.dpr_version))', t);
  end loop;
end $$;
revoke all on wg.project_dpr, wg.dpr_version, wg.dpr_file, wg.dpr_value, wg.dpr_justification, wg.dpr_rule from wg_tenant_app;
grant select, insert on wg.project_dpr, wg.dpr_file to wg_tenant_app;
grant select, insert, update on wg.dpr_version, wg.dpr_justification, wg.dpr_rule to wg_tenant_app;
grant select, insert, update, delete on wg.dpr_value to wg_tenant_app;
