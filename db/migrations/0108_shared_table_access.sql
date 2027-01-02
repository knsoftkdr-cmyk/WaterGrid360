-- Workflow templates, form templates and rule changes are shared by every tenant. The Supabase SQL editor can switch
-- row-level security on for new tables; without a policy the app then sees them as empty. This states the access openly.
-- What the app may write is still limited by the table grants. Safe to run more than once.
do $$
declare t text;
begin
    foreach t in array array['workflow_template', 'form_template', 'rule_change', 'rule_history'] loop
        execute format('alter table wg.%I enable row level security', t);
        execute format('drop policy if exists shared_access on wg.%I', t);
        execute format('create policy shared_access on wg.%I to wg_tenant_app using (true) with check (true)', t);
    end loop;
end $$;

-- 0100-0107 were run by hand in the SQL editor, which does not record them; without this the migrate command would run them again.
insert into wg.schema_migrations(name) values
    ('0100_evidence_security.sql'), ('0101_quality_continuous.sql'), ('0102_workflow.sql'), ('0103_lineage_reconciliation.sql'),
    ('0104_rule_versions.sql'), ('0105_master_data.sql'), ('0106_forms.sql'), ('0107_documents.sql')
on conflict do nothing;
