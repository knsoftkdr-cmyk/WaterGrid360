-- Task 156: availability and deployment register. No leave reason is stored (it can be medical).
alter table wg.employee add column skill_level text check (skill_level in ('highly_skilled', 'skilled', 'semi_skilled'));
alter table wg.employee add column retire_on date;
alter table wg.employee_posting add column shift text check (shift in ('general', 'morning', 'evening', 'night'));

create table wg.employee_leave (
    id           uuid primary key default gen_random_uuid(),
    employee_id  uuid not null references wg.employee(id),
    from_date    date not null,
    to_date      date not null check (to_date >= from_date),
    created_by   text not null,
    created_at   timestamptz not null default now()
);
create index employee_leave_idx on wg.employee_leave(employee_id, from_date);

create table wg.vacancy (
    id           uuid primary key default gen_random_uuid(),
    site_id      uuid not null references wg.site(id),
    designation  text not null,
    skill_level  text check (skill_level in ('highly_skilled', 'skilled', 'semi_skilled')),
    posts        integer not null check (posts > 0),
    created_by   text not null,
    created_at   timestamptz not null default now()
);
create unique index vacancy_key on wg.vacancy (site_id, lower(designation));

alter table wg.employee_leave enable row level security;
create policy tenant_isolation on wg.employee_leave to wg_tenant_app
    using (employee_id in (select id from wg.employee)) with check (employee_id in (select id from wg.employee));
alter table wg.vacancy enable row level security;
create policy tenant_isolation on wg.vacancy to wg_tenant_app
    using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site));
revoke all on wg.employee_leave, wg.vacancy from wg_tenant_app;
grant select, insert, delete on wg.employee_leave, wg.vacancy to wg_tenant_app;
