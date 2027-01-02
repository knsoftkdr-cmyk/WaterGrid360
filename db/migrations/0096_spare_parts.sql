-- Spare parts inventory. One stock record per part; every change is a permanent transaction.
create sequence wg.spare_part_seq;
create sequence wg.spare_request_seq;
create table wg.spare_part (
    id uuid primary key default gen_random_uuid(),
    code text not null unique default 'SP-' || lpad(nextval('wg.spare_part_seq')::text, 5, '0'),
    scheme_id uuid not null references wg.scheme(id),
    name text not null, category text not null, unit text not null, location text not null,
    compatible text,                                  -- equipment as described; devices are linked below
    quantity numeric not null default 0 check (quantity >= 0),
    min_stock numeric not null default 0 check (min_stock >= 0),
    active boolean not null default true,
    created_by text not null, created_at timestamptz not null default now()
);
create unique index spare_part_unique on wg.spare_part(scheme_id, lower(name), lower(unit));
create table wg.spare_part_device (
    part_id uuid not null references wg.spare_part(id) on delete cascade,
    device_id uuid not null references wg.device(id), primary key (part_id, device_id)
);
create table wg.spare_request (
    id uuid primary key default gen_random_uuid(),
    ref text not null unique default 'SR-' || lpad(nextval('wg.spare_request_seq')::text, 5, '0'),
    part_id uuid not null references wg.spare_part(id),
    quantity numeric not null check (quantity > 0),
    purpose text not null check (purpose in ('work_order','preventive','incident','replacement','chlorination','other')),
    incident_id uuid references wg.incident(id), schedule_id uuid references wg.maintenance_schedule(id),
    device_id uuid references wg.device(id), unit_id uuid references wg.chlorination_unit(id),
    note text not null,
    status text not null default 'pending' check (status in ('pending','approved','rejected','issued')),
    requested_by text not null, requested_at timestamptz not null default now(),
    decided_by text, decided_at timestamptz, decision_note text,
    issued_by text, issued_at timestamptz, received_by text
);
create unique index spare_request_open on wg.spare_request(part_id, lower(requested_by), purpose,
    coalesce(incident_id, schedule_id, device_id, unit_id, '00000000-0000-0000-0000-000000000000'::uuid)) where status = 'pending';
create table wg.spare_txn (
    id bigserial primary key,
    part_id uuid not null references wg.spare_part(id),
    request_id uuid references wg.spare_request(id),
    kind text not null check (kind in ('received','issued','returned','adjustment')),
    quantity numeric not null check (quantity <> 0),
    previous numeric not null, remaining numeric not null check (remaining >= 0),
    requested_by text, approved_by text, issued_by text, received_by text,
    actor text not null, at timestamptz not null default now(), note text,
    client_key text unique                             -- the same submission is never applied twice
);
create function wg.spare_txn_is_permanent() returns trigger language plpgsql as
$$ begin raise exception 'Stock history cannot be changed or deleted'; end $$;
create trigger spare_txn_permanent before update or delete on wg.spare_txn for each row execute function wg.spare_txn_is_permanent();

alter table wg.spare_part enable row level security;
create policy tenant_isolation on wg.spare_part to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));
do $$
declare t text;
begin
    foreach t in array array['spare_part_device','spare_request','spare_txn'] loop
        execute format('alter table wg.%I enable row level security', t);
        execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (part_id in (select id from wg.spare_part)) with check (part_id in (select id from wg.spare_part))', t);
    end loop;
end $$;
grant usage on sequence wg.spare_part_seq, wg.spare_request_seq, wg.spare_txn_id_seq to wg_tenant_app;
insert into wg.role_permission (role, permission) values
 ('operator','spare.request'), ('engineer','spare.request'), ('admin','spare.request'),
 ('engineer','spare.manage'), ('admin','spare.manage'), ('engineer','spare.approve'), ('admin','spare.approve')
on conflict do nothing;
