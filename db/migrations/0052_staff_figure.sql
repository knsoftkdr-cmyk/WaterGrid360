-- Task 155: annex totals, approved actuals and the officer's choice, kept apart from calculations.
create table wg.staff_figure (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid references wg.tenant(id),
    component_type  text not null,
    category        text not null check (category in ('jjm', 'legacy', 'all')),
    annex_total     numeric(9, 2) check (annex_total >= 0),
    approved_actual numeric(9, 2) check (approved_actual >= 0),
    source          text not null,
    selected        text check (selected in ('calculated', 'annex', 'actual')),
    selected_value  numeric(9, 2),
    justification   text,
    updated_by      text not null,
    updated_at      timestamptz not null default now(),
    check (selected is null or justification is not null)
);
create unique index staff_figure_key on wg.staff_figure (tenant_id, component_type, category) nulls not distinct;
alter table wg.staff_figure enable row level security;
create policy tenant_isolation on wg.staff_figure to wg_tenant_app
    using (wg.tenant_ok(tenant_id)) with check (wg.tenant_ok(tenant_id));
revoke all on wg.staff_figure from wg_tenant_app;
grant select, insert, update, delete on wg.staff_figure to wg_tenant_app;
