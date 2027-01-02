-- Water quality non-conformance: links approved test results to an incident. Rows are only added, never changed.
create table wg.wq_failure (
    id            bigint generated always as identity primary key,
    incident_id   uuid not null references wg.incident(id) on delete cascade,
    source        text not null check (source in ('laboratory', 'field')),
    sample_id     uuid not null,
    sample_code   text not null,
    site_id       uuid not null references wg.site(id),
    water_type    text not null,
    parameter     text not null references wg.lab_limit(parameter),
    value         numeric not null,
    unit          text not null,
    min_value     numeric,
    max_value     numeric,
    kind          text not null check (kind in ('original', 'repeat', 'retest')),
    passed        boolean not null,
    collected_at  timestamptz not null,
    approved_by   text not null,
    approved_at   timestamptz not null default now(),
    unique (incident_id, source, sample_id, parameter)
);
create index wq_failure_sample on wg.wq_failure(sample_id);
alter table wg.wq_failure enable row level security;
create policy tenant_isolation on wg.wq_failure to wg_tenant_app
    using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site));
revoke all on wg.wq_failure from wg_tenant_app;
grant select, insert on wg.wq_failure to wg_tenant_app;
