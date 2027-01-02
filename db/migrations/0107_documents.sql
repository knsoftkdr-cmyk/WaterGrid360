-- Task 10, document intelligence: extracted values stay a draft until an officer confirms them. Nothing here changes a rule.
create sequence wg.document_ref_seq;
create table wg.document (
    id           uuid primary key default gen_random_uuid(),
    ref          text not null unique default ('DOC-' || lpad(nextval('wg.document_ref_seq')::text, 5, '0')),
    tenant_id    uuid references wg.tenant(id) default wg.request_tenant(),
    kind         text not null check (kind in ('dpr', 'order', 'inspection_report', 'other')),
    title        text not null check (length(title) between 3 and 200),
    filename     text not null,
    size_bytes   integer not null check (size_bytes between 1 and 8388608),
    sha256       text not null,
    scan_status  text not null check (scan_status in ('basic', 'clean')),
    data         bytea not null,
    pages        jsonb not null,                       -- text of each page; an empty text means a scanned page
    workflow_id  uuid not null references wg.workflow_instance(id),
    created_by   text not null,
    created_at   timestamptz not null default now()
);
create trigger document_fixed before update or delete on wg.document for each row execute function wg.refuse_change();
create table wg.document_field (
    id           uuid primary key default gen_random_uuid(),
    document_id  uuid not null references wg.document(id),
    name         text not null check (length(name) between 2 and 60),
    value        text not null check (length(value) between 1 and 2000),   -- as extracted or typed
    page         integer not null check (page > 0),
    quote        text not null,
    quote_found  boolean,                              -- is the quote on that page? null = scanned page, cannot be checked
    source       text not null check (source in ('ai', 'person')),
    model        text,
    status       text not null default 'proposed' check (status in ('proposed', 'confirmed', 'corrected', 'rejected')),
    final_value  text,
    decided_by   text,
    decided_at   timestamptz,
    created_by   text not null,
    created_at   timestamptz not null default now()
);
create index document_field_idx on wg.document_field(document_id);
alter table wg.document enable row level security;
create policy tenant_isolation on wg.document to wg_tenant_app
    using (wg.tenant_ok(tenant_id)) with check (wg.tenant_ok(tenant_id));
alter table wg.document_field enable row level security;
create policy tenant_isolation on wg.document_field to wg_tenant_app
    using (document_id in (select id from wg.document)) with check (document_id in (select id from wg.document));
revoke all on wg.document, wg.document_field from wg_tenant_app;
grant select, insert on wg.document, wg.document_field to wg_tenant_app;
grant update (status, final_value, decided_by, decided_at) on wg.document_field to wg_tenant_app;
grant usage on sequence wg.document_ref_seq to wg_tenant_app;
