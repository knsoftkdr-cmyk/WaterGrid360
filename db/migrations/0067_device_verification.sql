-- Task 066: verification of individual devices. Same maker-checker rule as Task 061.
-- The official details live on the existing wg.device row and change only on approval.
alter table wg.device
    add column serial_number      text,
    add column asset_condition    text,
    add column operational_status text,
    add column verified_by        text,
    add column verified_at        timestamptz;

create table wg.device_verification (
    id                 uuid primary key default gen_random_uuid(),
    device_id          uuid not null references wg.device(id),
    serial_number      text check (length(serial_number) <= 100),
    asset_condition    text not null check (asset_condition in ('good', 'fair', 'poor', 'damaged')),
    operational_status text not null check (operational_status in ('working', 'partly_working', 'not_working')),
    note               text check (length(note) <= 500),
    status             text not null default 'pending' check (status in ('pending', 'verified', 'rejected')),
    submitted_by       text not null,
    submitted_at       timestamptz not null default clock_timestamp(),
    reviewed_by        text,
    reviewed_at        timestamptz,
    review_note        text check (length(review_note) <= 500),
    corrections        text check (length(corrections) <= 500),
    corrects           uuid references wg.device_verification(id),
    check ((status = 'pending') = (reviewed_by is null)),
    check (reviewed_by is null or lower(reviewed_by) <> lower(submitted_by))
);
create unique index device_verification_one_pending on wg.device_verification(device_id) where status = 'pending';
create index device_verification_device_idx on wg.device_verification(device_id, submitted_at desc);

create table wg.device_verification_photo (
    id              uuid primary key default gen_random_uuid(),
    verification_id uuid not null references wg.device_verification(id) on delete cascade,
    data            bytea not null
);

alter table wg.device_verification enable row level security;
create policy tenant_isolation on wg.device_verification to wg_tenant_app
    using (device_id in (select id from wg.device)) with check (device_id in (select id from wg.device));
alter table wg.device_verification_photo enable row level security;
create policy tenant_isolation on wg.device_verification_photo to wg_tenant_app
    using (verification_id in (select id from wg.device_verification))
    with check (verification_id in (select id from wg.device_verification));
revoke all on wg.device_verification, wg.device_verification_photo from wg_tenant_app;
grant select, insert on wg.device_verification, wg.device_verification_photo to wg_tenant_app;
grant update (status, reviewed_by, reviewed_at, review_note, corrections) on wg.device_verification to wg_tenant_app;
