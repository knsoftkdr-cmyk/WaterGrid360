-- SOP documents, extracted checklists, links and completion records. Originals and approved versions are never edited.
create table wg.sop_file (
    id uuid primary key default gen_random_uuid(),
    filename text not null, sha256 text not null, data bytea not null,
    pages jsonb not null,                      -- text of each page, for checking and showing sources
    uploaded_by text not null, uploaded_at timestamptz not null default now()
);
create table wg.sop_document (
    id uuid primary key default gen_random_uuid(),
    scheme_id uuid not null references wg.scheme(id),
    family uuid not null,                      -- all versions of one SOP
    version int not null, title text not null, equipment text not null, effective_date date not null,
    file_id uuid not null references wg.sop_file(id),
    status text not null default 'draft' check (status in ('draft','submitted','approved','superseded')),
    warnings jsonb not null default '[]', extracted_at timestamptz,
    created_by text not null, editors text[] not null default '{}', submitted_by text,
    approved_by text, approved_at timestamptz, review_note text, created_at timestamptz not null default now(),
    unique (family, version)
);
create unique index sop_one_open_draft on wg.sop_document(family) where status in ('draft','submitted');
create table wg.sop_task (
    id uuid primary key default gen_random_uuid(),
    sop_id uuid not null references wg.sop_document(id) on delete cascade,
    position int not null, kind text not null check (kind in ('task','inspection','safety')),
    text text not null check (length(text) between 3 and 1000), frequency text, page int, quote text,
    source text not null check (source in ('ai','manual'))
);
create table wg.sop_link (                     -- links follow the family, so the latest approved version applies
    id uuid primary key default gen_random_uuid(),
    family uuid not null,
    schedule_id uuid references wg.maintenance_schedule(id) on delete cascade,
    incident_id uuid references wg.incident(id) on delete cascade,
    device_id uuid references wg.device(id),
    linked_by text not null,
    check (num_nonnulls(schedule_id, incident_id, device_id) = 1),
    unique nulls not distinct (family, schedule_id, incident_id, device_id)
);
create table wg.sop_execution (
    id uuid primary key default gen_random_uuid(),
    sop_id uuid not null references wg.sop_document(id),   -- the exact version used
    record_id uuid references wg.maintenance_record(id) on delete cascade,
    incident_id uuid references wg.incident(id) on delete cascade,
    done uuid[] not null, note text,
    acknowledged_by text not null, acknowledged_at timestamptz not null default now(),
    check (num_nonnulls(record_id, incident_id) = 1),
    unique (sop_id, record_id), unique (sop_id, incident_id)
);
alter table wg.sop_document enable row level security;
create policy tenant_isolation on wg.sop_document to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));
do $$
declare t text;
begin
    foreach t in array array['sop_task','sop_execution'] loop
        execute format('alter table wg.%I enable row level security', t);
        execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (sop_id in (select id from wg.sop_document)) with check (sop_id in (select id from wg.sop_document))', t);
    end loop;
end $$;
insert into wg.role_permission (role, permission) values
 ('engineer','sop.manage'), ('admin','sop.manage'), ('engineer','sop.approve'), ('admin','sop.approve')
on conflict do nothing;
