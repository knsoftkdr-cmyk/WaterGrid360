-- Task 088: field testing kits, operator competency and field test results. Limits are the Task 087 ones.
insert into wg.role_permission(role, permission)
select r, 'ftk.test' from unnest(array['operator', 'engineer', 'supervisor', 'lab_technician', 'admin']) r
union all select r, 'ftk.review' from unnest(array['lab_officer', 'dtu_officer', 'admin']) r
on conflict do nothing;

create table wg.ftk_kit (
    scheme_id     uuid not null references wg.scheme(id),
    code          text not null check (length(code) between 1 and 60),
    valid_until   date not null,
    registered_by text not null,
    primary key (scheme_id, code)
);
create table wg.ftk_training (
    scheme_id   uuid not null references wg.scheme(id),
    username    text not null,
    trained_on  date not null,
    valid_until date not null check (valid_until >= trained_on),
    reference   text not null,
    recorded_by text not null check (lower(recorded_by) <> lower(username)),
    primary key (scheme_id, username, trained_on)
);
create sequence wg.ftk_test_number;
create table wg.ftk_test (
    id             uuid primary key default gen_random_uuid(),
    client_id      uuid not null unique,           -- made on the phone, so a repeated upload is stored once
    test_code      text not null unique
                   default 'FTK-' || to_char(now(), 'YYYY') || '-' || lpad(nextval('wg.ftk_test_number')::text, 6, '0'),
    site_id        uuid not null references wg.site(id),
    water_type     text not null check (water_type in ('treated', 'raw', 'source')),
    kit_code       text not null,
    reagent_lot    text not null,
    reagent_expiry date not null,
    lat            double precision not null,
    lon            double precision not null,
    accuracy_m     double precision not null,
    captured_at    timestamptz not null,
    received_at    timestamptz not null default now(),
    tested_by      text not null,
    note           text,
    status         text not null default 'pending' check (status in ('pending', 'approved', 'rejected')),
    reviewed_by    text,
    reviewed_at    timestamptz,
    review_note    text,
    check (reviewed_by is null or lower(reviewed_by) <> lower(tested_by))
);
create table wg.ftk_result (
    test_id   uuid not null references wg.ftk_test(id) on delete cascade,
    parameter text not null references wg.lab_limit(parameter),
    value     numeric not null check (value >= 0),
    unit      text not null,
    min_value numeric,
    max_value numeric,
    outcome   text not null check (outcome in ('pass', 'fail', 'not_assessed')),
    primary key (test_id, parameter)
);
create table wg.ftk_photo (
    id      uuid primary key default gen_random_uuid(),
    test_id uuid not null references wg.ftk_test(id) on delete cascade,
    data    bytea not null
);

do $$ declare t text; begin
  foreach t in array array['ftk_kit', 'ftk_training'] loop
    execute format('alter table wg.%I enable row level security', t);
    execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (scheme_id in '
                   '(select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme))', t);
  end loop;
  foreach t in array array['ftk_result', 'ftk_photo'] loop
    execute format('alter table wg.%I enable row level security', t);
    execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (test_id in '
                   '(select id from wg.ftk_test)) with check (test_id in (select id from wg.ftk_test))', t);
  end loop;
end $$;
alter table wg.ftk_test enable row level security;
create policy tenant_isolation on wg.ftk_test to wg_tenant_app
    using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site));
revoke all on wg.ftk_kit, wg.ftk_training, wg.ftk_test, wg.ftk_result, wg.ftk_photo from wg_tenant_app;
grant select, insert, update on wg.ftk_kit, wg.ftk_training, wg.ftk_test to wg_tenant_app;
grant select, insert on wg.ftk_result, wg.ftk_photo to wg_tenant_app;
grant usage on sequence wg.ftk_test_number to wg_tenant_app;
