-- Water testing calendar: targets entered by officers from official requirements. Nothing is seeded.
-- Due dates and progress are calculated from these rows and the existing laboratory and field test records.
create table wg.test_target (
    id            uuid primary key default gen_random_uuid(),
    site_id       uuid not null references wg.site(id),
    test_type     text not null check (test_type in ('laboratory', 'field')),
    water_type    text not null check (water_type in ('treated', 'raw', 'source')),
    frequency     text not null check (frequency in ('daily', 'weekly', 'monthly', 'quarterly', 'half_yearly', 'yearly')),
    tests_per_period integer not null check (tests_per_period between 1 and 100),
    priority      text not null check (priority in ('high', 'medium', 'low')),
    first_due     date not null,
    reference     text not null check (length(reference) between 3 and 200),
    created_by    text not null,
    created_at    timestamptz not null default now(),
    ended_on      date,
    ended_by      text
);
create unique index test_target_one_active on wg.test_target(site_id, test_type, water_type, frequency)
    where ended_on is null;
alter table wg.test_target enable row level security;
create policy tenant_isolation on wg.test_target to wg_tenant_app
    using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site));
revoke all on wg.test_target from wg_tenant_app;
grant select, insert on wg.test_target to wg_tenant_app;
grant update (ended_on, ended_by) on wg.test_target to wg_tenant_app;
insert into wg.role_permission(role, permission)
select r, 'testing.plan' from unnest(array['lab_officer', 'dtu_officer', 'admin']) r on conflict do nothing;

alter table wg.notification drop constraint notification_kind_check;
alter table wg.notification add constraint notification_kind_check check (kind in
    ('upcoming', 'due', 'overdue', 'submitted', 'approved', 'returned', 'sla_warning', 'sla_overdue', 'escalated',
     'complaint_new', 'complaint_assigned', 'incident_new', 'equipment_request', 'equipment_decision',
     'test_due', 'test_overdue'));
