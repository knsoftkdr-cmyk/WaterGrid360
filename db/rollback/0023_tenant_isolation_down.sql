-- Undo 0023_tenant_isolation.sql. Run as postgres:  python -m app.cli ... or paste into the Supabase SQL editor.
do $$
declare t text;
begin
    foreach t in array array['tenant','scheme','site','site_alias','device','calibration','meter_certificate','tag',
                             'tag_latest','tag_quality_summary','observation','quality_issue','alert','incident'] loop
        execute format('drop policy if exists tenant_isolation on wg.%I', t);
        execute format('alter table wg.%I disable row level security', t);
    end loop;
end $$;
drop function if exists wg.tenant_ok(uuid);
alter default privileges for role postgres in schema wg revoke all on tables from wg_tenant_app;
alter default privileges for role postgres in schema wg revoke all on sequences from wg_tenant_app;
alter default privileges for role postgres in schema wg revoke execute on functions from wg_tenant_app;
revoke all on all tables in schema wg from wg_tenant_app;
revoke all on all sequences in schema wg from wg_tenant_app;
revoke execute on all functions in schema wg from wg_tenant_app;
revoke usage on schema wg from wg_tenant_app;
revoke usage on schema extensions from wg_tenant_app;
alter table wg.app_user drop column if exists tenant_id;
delete from wg.schema_migrations where name = '0023_tenant_isolation.sql';
-- The role itself is left in place (harmless, no login); drop it with: drop role wg_tenant_app;
