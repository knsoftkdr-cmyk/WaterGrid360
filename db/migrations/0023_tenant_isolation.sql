-- Multi-tenant data isolation (AI Blueprint task 86).
--
-- Every user belongs to one tenant (a department or district office); NULL means state level, which sees every tenant.
-- The backend connects as `postgres`, which bypasses row-level security, so for each signed-in request it switches to
-- the restricted role wg_tenant_app and sets `wg.tenant_id` to the user's tenant ('*' for state level). The policies below
-- then hide other tenants' sites, devices, tags, readings, alerts, incidents and certificates.
-- The importer, CLI and migrations keep running as `postgres` and see everything.

alter table wg.app_user add column if not exists tenant_id uuid references wg.tenant(id);
comment on column wg.app_user.tenant_id is 'Tenant whose data the user sees. NULL = state level (every tenant).';

-- Today there is one tenant; put every existing user in it so nobody's view changes.
update wg.app_user set tenant_id = (select id from wg.tenant order by created_at limit 1)
 where tenant_id is null and (select count(*) from wg.tenant) = 1;

do $$
begin
    if not exists (select 1 from pg_roles where rolname = 'wg_tenant_app') then
        create role wg_tenant_app nologin nobypassrls;
    end if;
end $$;
grant wg_tenant_app to postgres;

grant usage on schema wg to wg_tenant_app;
grant all on all tables in schema wg to wg_tenant_app;
grant all on all sequences in schema wg to wg_tenant_app;
grant execute on all functions in schema wg to wg_tenant_app;
alter default privileges for role postgres in schema wg grant all on tables to wg_tenant_app;
alter default privileges for role postgres in schema wg grant all on sequences to wg_tenant_app;
alter default privileges for role postgres in schema wg grant execute on functions to wg_tenant_app;
grant usage on schema extensions to wg_tenant_app;

-- True when the current request may see rows of tenant t.
--   '*'          state-level user
--   <tenant id>  that tenant only
--   anything else (unset, empty, 'none')  nothing: fail closed
create or replace function wg.tenant_ok(t uuid) returns boolean
language sql stable as $$
    select case coalesce(current_setting('wg.tenant_id', true), '')
             when '*' then true
             when ''  then false
             when 'none' then false
             else t::text = current_setting('wg.tenant_id', true)
           end
$$;
grant execute on function wg.tenant_ok(uuid) to wg_tenant_app;

-- Policies apply only to wg_tenant_app. Other API roles (anon, authenticated) get no policy, so with RLS on they see nothing.
alter table wg.tenant enable row level security;
create policy tenant_isolation on wg.tenant to wg_tenant_app using (wg.tenant_ok(id)) with check (wg.tenant_ok(id));

alter table wg.scheme enable row level security;
create policy tenant_isolation on wg.scheme to wg_tenant_app
    using (wg.tenant_ok(tenant_id)) with check (wg.tenant_ok(tenant_id));

-- Each child table checks its parent through a subquery; the parent is itself filtered, so the rule chains down
-- tenant -> scheme -> site -> device -> tag -> readings.
alter table wg.site enable row level security;
create policy tenant_isolation on wg.site to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));

alter table wg.site_alias enable row level security;
create policy tenant_isolation on wg.site_alias to wg_tenant_app
    using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site));

alter table wg.device enable row level security;
create policy tenant_isolation on wg.device to wg_tenant_app
    using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site));

alter table wg.calibration enable row level security;
create policy tenant_isolation on wg.calibration to wg_tenant_app
    using (device_id in (select id from wg.device)) with check (device_id in (select id from wg.device));

alter table wg.meter_certificate enable row level security;
create policy tenant_isolation on wg.meter_certificate to wg_tenant_app
    using (device_id is null or device_id in (select id from wg.device))
    with check (device_id is null or device_id in (select id from wg.device));

alter table wg.tag enable row level security;
create policy tenant_isolation on wg.tag to wg_tenant_app
    using (device_id in (select id from wg.device)) with check (device_id in (select id from wg.device));

alter table wg.tag_latest enable row level security;
create policy tenant_isolation on wg.tag_latest to wg_tenant_app
    using (tag_id in (select id from wg.tag)) with check (tag_id in (select id from wg.tag));

alter table wg.tag_quality_summary enable row level security;
create policy tenant_isolation on wg.tag_quality_summary to wg_tenant_app
    using (tag_id in (select id from wg.tag)) with check (tag_id in (select id from wg.tag));

-- Partitioned: the policy on the parent covers every query through wg.observation.
alter table wg.observation enable row level security;
create policy tenant_isolation on wg.observation to wg_tenant_app
    using (tag_num in (select num from wg.tag)) with check (tag_num in (select num from wg.tag));

alter table wg.quality_issue enable row level security;
create policy tenant_isolation on wg.quality_issue to wg_tenant_app
    using ((tag_id is null or tag_id in (select id from wg.tag)) and (device_id is null or device_id in (select id from wg.device)))
    with check ((tag_id is null or tag_id in (select id from wg.tag)) and (device_id is null or device_id in (select id from wg.device)));

alter table wg.alert enable row level security;
create policy tenant_isolation on wg.alert to wg_tenant_app
    using ((site_id is null or site_id in (select id from wg.site))
       and (device_id is null or device_id in (select id from wg.device))
       and (tag_id is null or tag_id in (select id from wg.tag)))
    with check ((site_id is null or site_id in (select id from wg.site))
       and (device_id is null or device_id in (select id from wg.device))
       and (tag_id is null or tag_id in (select id from wg.tag)));

alter table wg.incident enable row level security;
create policy tenant_isolation on wg.incident to wg_tenant_app
    using ((site_id is null or site_id in (select id from wg.site))
       and (device_id is null or device_id in (select id from wg.device)))
    with check ((site_id is null or site_id in (select id from wg.site))
       and (device_id is null or device_id in (select id from wg.device)));
