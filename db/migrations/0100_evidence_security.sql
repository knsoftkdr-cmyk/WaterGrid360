-- Task 9, digital evidence repository: tenant scope, scan result, unchangeable files.
-- Migrations 0100-0199 belong to the shared-platform work, so they do not clash with the numbers other people use.

-- The tenant a request writes for. A state-level user ('*') has no single tenant, unless there is only one.
create or replace function wg.request_tenant() returns uuid
language plpgsql stable as $$
declare
    v text := coalesce(current_setting('wg.tenant_id', true), '');
    only_one uuid;
begin
    if v not in ('', '*', 'none') then return v::uuid; end if;
    if v = 'none' then return null; end if;
    select min(id::text)::uuid into only_one from wg.tenant having count(*) = 1;
    return only_one;
end $$;

-- An incident with neither a site nor a device used to be visible to every tenant.
alter table wg.incident add column tenant_id uuid references wg.tenant(id) default wg.request_tenant();
update wg.incident i set tenant_id = coalesce(
    (select c.tenant_id from wg.site s join wg.scheme c on c.id = s.scheme_id where s.id = i.site_id),
    wg.request_tenant());
drop policy tenant_isolation on wg.incident;
create policy tenant_isolation on wg.incident to wg_tenant_app
    using ((site_id is null or site_id in (select id from wg.site))
       and (device_id is null or device_id in (select id from wg.device))
       and (site_id is not null or device_id is not null or wg.tenant_ok(tenant_id)))
    with check ((site_id is null or site_id in (select id from wg.site))
       and (device_id is null or device_id in (select id from wg.device))
       and (site_id is not null or device_id is not null or wg.tenant_ok(tenant_id)));

-- Everything under an incident follows the incident.
alter table wg.incident_event enable row level security;
create policy tenant_isolation on wg.incident_event to wg_tenant_app
    using (incident_id in (select id from wg.incident)) with check (incident_id in (select id from wg.incident));
alter table wg.incident_evidence enable row level security;
create policy tenant_isolation on wg.incident_evidence to wg_tenant_app
    using (incident_id in (select id from wg.incident)) with check (incident_id in (select id from wg.incident));
alter table wg.evidence_file enable row level security;
create policy tenant_isolation on wg.evidence_file to wg_tenant_app
    using (evidence_id in (select id from wg.incident_evidence))
    with check (evidence_id in (select id from wg.incident_evidence));
alter table wg.work_order enable row level security;
create policy tenant_isolation on wg.work_order to wg_tenant_app
    using ((incident_id is null or incident_id in (select id from wg.incident))
       and (maintenance_schedule_id is null or maintenance_schedule_id in (select id from wg.maintenance_schedule)))
    with check ((incident_id is null or incident_id in (select id from wg.incident))
       and (maintenance_schedule_id is null or maintenance_schedule_id in (select id from wg.maintenance_schedule)));

-- 'basic' = built-in checks only; 'clean' = an antivirus engine (ClamAV) also passed it; null = stored before scanning.
alter table wg.evidence_file add column scan_status text check (scan_status in ('basic', 'clean'));
alter table wg.maintenance_file add column scan_status text check (scan_status in ('basic', 'clean'));

-- A stored file and its hash never change.
create or replace function wg.refuse_change() returns trigger language plpgsql as $$
begin
    raise exception '% rows cannot be changed', tg_table_name using errcode = 'restrict_violation';
end $$;
create trigger evidence_file_fixed before update of evidence_id, filename, content_type, size_bytes, sha256, data, created_at
    on wg.evidence_file for each row execute function wg.refuse_change();
create trigger maintenance_file_fixed before update of record_id, filename, content_type, size_bytes, sha256, data, created_at
    on wg.maintenance_file for each row execute function wg.refuse_change();
revoke update, delete, truncate on wg.evidence_file, wg.incident_evidence, wg.incident_event from wg_tenant_app;

insert into wg.retention_policy(dataset, keep_days, description) values
 ('evidence_file', null, 'Photos and documents attached to incidents. Kept forever until the department approves a period')
on conflict (dataset) do nothing;
