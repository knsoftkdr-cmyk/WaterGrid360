-- Task 133, employee master. HR records are separate from sign-in users: many employees never sign in.
-- No identity-document numbers, phone numbers or pay are stored here.

create table wg.employee (
    id               uuid primary key default gen_random_uuid(),
    tenant_id        uuid references wg.tenant(id),
    employee_code    text not null unique check (length(employee_code) between 2 and 30),
    full_name        text not null check (length(full_name) between 2 and 100),
    designation      text not null check (length(designation) between 2 and 80),
    qualification    text check (length(qualification) <= 200),
    employment_type  text not null check (employment_type in ('permanent', 'daily_rated', 'contract')),
    status           text not null default 'active' check (status in ('active', 'long_leave', 'retired', 'left')),
    joined_on        date,
    user_id          uuid unique references wg.app_user(id),   -- only if this person also signs in
    created_by       text not null,
    created_at       timestamptz not null default now(),
    updated_at       timestamptz not null default now()
);
create index employee_tenant_idx on wg.employee(tenant_id);

-- Where each person has been posted. An empty to_date means the posting is current.
create table wg.employee_posting (
    id           uuid primary key default gen_random_uuid(),
    employee_id  uuid not null references wg.employee(id),
    site_id      uuid not null references wg.site(id),
    from_date    date not null,
    to_date      date check (to_date >= from_date),
    fte          numeric(3, 2) not null default 1 check (fte > 0 and fte <= 1),
    created_by   text not null,
    created_at   timestamptz not null default now()
);
create index employee_posting_idx on wg.employee_posting(employee_id, from_date desc);
create unique index employee_posting_current_idx on wg.employee_posting(employee_id, site_id) where to_date is null;

alter table wg.employee enable row level security;
create policy tenant_isolation on wg.employee to wg_tenant_app
    using (wg.tenant_ok(tenant_id)) with check (wg.tenant_ok(tenant_id));
alter table wg.employee_posting enable row level security;
create policy tenant_isolation on wg.employee_posting to wg_tenant_app
    using (employee_id in (select id from wg.employee)) with check (employee_id in (select id from wg.employee));

-- No delete: people who leave are marked, so the history stays.
revoke all on wg.employee, wg.employee_posting from wg_tenant_app;
grant select, insert, update on wg.employee, wg.employee_posting to wg_tenant_app;

-- HR records are personal data: only administrators until the department decides who else needs them.
insert into wg.role_permission(role, permission) values ('admin', 'hr.view'), ('admin', 'hr.manage')
    on conflict do nothing;
