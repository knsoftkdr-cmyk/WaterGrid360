-- Task 3, dynamic form builder.
create table wg.form_template (
    id           uuid primary key default gen_random_uuid(),
    code         text not null check (code ~ '^[a-z][a-z0-9_]{2,40}$'),
    version      integer not null check (version > 0),
    name         text not null check (length(name) between 3 and 120),
    asset        text not null default 'none' check (asset in ('none', 'site', 'device')),
    gps_required boolean not null default false,
    fields       jsonb not null check (jsonb_typeof(fields) = 'array'),
    status       text not null default 'draft' check (status in ('draft', 'published', 'retired')),
    created_by   text not null,
    created_at   timestamptz not null default now(),
    published_by text,
    published_at timestamptz,
    unique (code, version)
);
create unique index form_template_published on wg.form_template(code) where status = 'published';
create or replace function wg.form_fixed() returns trigger language plpgsql as $$
begin
    if old.status <> 'draft' and (new.fields, new.asset, new.gps_required, new.code, new.version)
       is distinct from (old.fields, old.asset, old.gps_required, old.code, old.version) then
        raise exception 'a published form cannot be changed; make a new version' using errcode = 'restrict_violation';
    end if;
    return new;
end $$;
create trigger form_template_fixed before update on wg.form_template for each row execute function wg.form_fixed();

create sequence wg.form_submission_ref_seq;
create table wg.form_submission (
    id           uuid primary key default gen_random_uuid(),
    ref          text not null unique default ('FS-' || lpad(nextval('wg.form_submission_ref_seq')::text, 5, '0')),
    client_id    uuid not null unique,                 -- made on the phone or browser, so a repeated send is stored once
    tenant_id    uuid references wg.tenant(id) default wg.request_tenant(),
    template_id  uuid not null references wg.form_template(id),
    site_id      uuid references wg.site(id),
    device_id    uuid references wg.device(id),
    answers      jsonb not null,
    latitude     double precision check (latitude between -90 and 90),
    longitude    double precision check (longitude between -180 and 180),
    accuracy_m   double precision check (accuracy_m >= 0),
    captured_at  timestamptz not null,
    workflow_id  uuid not null references wg.workflow_instance(id),
    created_by   text not null,
    created_at   timestamptz not null default now(),
    check ((latitude is null) = (longitude is null))
);
create index form_submission_created on wg.form_submission(created_at desc);
create table wg.form_file (
    id            uuid primary key default gen_random_uuid(),
    submission_id uuid not null references wg.form_submission(id),
    field         text not null,
    filename      text not null,
    content_type  text not null check (content_type in ('image/jpeg', 'image/png', 'image/webp', 'application/pdf')),
    size_bytes    integer not null check (size_bytes between 1 and 8388608),
    sha256        text not null,
    scan_status   text not null check (scan_status in ('basic', 'clean')),
    data          bytea not null,
    created_by    text not null,
    created_at    timestamptz not null default now()
);
create index form_file_idx on wg.form_file(submission_id);
create trigger form_submission_fixed before update or delete on wg.form_submission
    for each row execute function wg.refuse_change();
create trigger form_file_fixed before update or delete on wg.form_file for each row execute function wg.refuse_change();

alter table wg.form_submission enable row level security;
create policy tenant_isolation on wg.form_submission to wg_tenant_app
    using (wg.tenant_ok(tenant_id))
    with check (wg.tenant_ok(tenant_id) and (site_id is null or site_id in (select id from wg.site))
                and (device_id is null or device_id in (select id from wg.device)));
alter table wg.form_file enable row level security;
create policy tenant_isolation on wg.form_file to wg_tenant_app
    using (submission_id in (select id from wg.form_submission))
    with check (submission_id in (select id from wg.form_submission));
revoke all on wg.form_template, wg.form_submission, wg.form_file from wg_tenant_app;
grant select, insert on wg.form_template, wg.form_submission, wg.form_file to wg_tenant_app;
grant update (status, published_by, published_at) on wg.form_template to wg_tenant_app;
grant usage on sequence wg.form_submission_ref_seq to wg_tenant_app;
insert into wg.role_permission(role, permission) values ('engineer', 'forms.manage'), ('admin', 'forms.manage')
on conflict do nothing;
