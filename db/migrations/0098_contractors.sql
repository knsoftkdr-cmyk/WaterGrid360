-- Contractors, warranties and AMCs. Service rounds are ordinary maintenance schedules, so work orders, reminders,
-- service records, approval and history are the existing ones. No payments or procurement.
create sequence wg.contract_ref_seq;
create table wg.contractor (
    id             uuid primary key default gen_random_uuid(),
    scheme_id      uuid not null references wg.scheme(id),
    name           text not null check (length(name) between 2 and 150),
    contact_person text not null check (length(contact_person) between 2 and 100),
    phone          text not null check (phone ~ '^[0-9+() -]{7,20}$'),
    email          text check (length(email) <= 150),
    active         boolean not null default true,
    created_by     text not null,
    created_at     timestamptz not null default now()
);
create unique index contractor_name on wg.contractor(scheme_id, lower(name));
create table wg.contract (
    id               uuid primary key default gen_random_uuid(),
    ref              text not null unique default 'CT-' || lpad(nextval('wg.contract_ref_seq')::text, 4, '0'),
    scheme_id        uuid not null references wg.scheme(id),
    contractor_id    uuid not null references wg.contractor(id),
    kind             text not null check (kind in ('amc', 'warranty')),
    number           text not null check (length(number) between 1 and 80),
    start_date       date not null,
    end_date         date not null,
    dlp_end          date,                                   -- defect liability period
    responsibilities text check (length(responsibilities) <= 2000),
    frequency_days   integer check (frequency_days between 1 and 3650),
    amount           numeric(14, 2) check (amount >= 0),     -- recorded only; nothing is paid from here
    sla_days         integer not null default 0 check (sla_days between 0 and 90),  -- days a visit may be late
    sla_terms        text check (length(sla_terms) <= 2000),
    officer          text not null,                          -- responsible officer, told of due and missed visits
    renews           uuid unique references wg.contract(id),
    created_by       text not null,
    created_at       timestamptz not null default now(),
    check (end_date >= start_date),
    check (kind <> 'amc' or frequency_days is not null)
);
create unique index contract_number on wg.contract(scheme_id, contractor_id, lower(number));
create table wg.contract_asset (
    contract_id uuid not null references wg.contract(id),
    device_id   uuid not null references wg.device(id),
    schedule_id uuid references wg.maintenance_schedule(id),
    primary key (contract_id, device_id)
);
create table wg.contract_document (
    id          uuid primary key default gen_random_uuid(),
    contract_id uuid not null references wg.contract(id),
    filename    text not null,
    media_type  text not null,
    data        bytea not null,
    uploaded_by text not null,
    uploaded_at timestamptz not null default now()
);
-- what the contractor adds to an existing maintenance record
create table wg.contract_visit (
    record_id     uuid primary key references wg.maintenance_record(id),
    contract_id   uuid not null references wg.contract(id),
    schedule_id   uuid not null references wg.maintenance_schedule(id),
    technician    text not null check (length(technician) between 2 and 100),
    visit_at      timestamptz not null,
    spare_refs    text[] not null default '{}',              -- issues already recorded in the inventory
    created_by    text not null,
    created_at    timestamptz not null default now()
);
alter table wg.contractor enable row level security;
alter table wg.contract enable row level security;
create policy tenant_isolation on wg.contractor to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));
create policy tenant_isolation on wg.contract to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));
do $$ declare t text; begin
  foreach t in array array['contract_asset', 'contract_document', 'contract_visit'] loop
    execute format('alter table wg.%I enable row level security', t);
    execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (contract_id in (select id from '
                   'wg.contract)) with check (contract_id in (select id from wg.contract))', t);
  end loop;
end $$;
revoke all on wg.contractor, wg.contract, wg.contract_asset, wg.contract_document, wg.contract_visit from wg_tenant_app;
grant select, insert, update on wg.contractor, wg.contract, wg.contract_asset to wg_tenant_app;
grant select, insert on wg.contract_document, wg.contract_visit to wg_tenant_app;
grant usage on sequence wg.contract_ref_seq to wg_tenant_app;
