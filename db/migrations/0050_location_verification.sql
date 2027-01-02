-- Task 061, geotagging: field officers capture a site's GPS position, a DTU officer approves or rejects it.
-- wg.site.location changes only on approval. Rows here are the verification history and are never deleted.
-- (0049 is left free for the source automation change that is waiting to be merged.)

insert into wg.app_role(code, name, description, rank) values
 ('dtu_officer', 'DTU Officer', 'Reviews, approves or rejects site location verifications.', 3)
on conflict (code) do nothing;

insert into wg.role_permission(role, permission)
select r, 'location.capture' from unnest(array['operator', 'engineer', 'supervisor', 'admin']) r
on conflict do nothing;
insert into wg.role_permission(role, permission)
values ('dtu_officer', 'location.verify'), ('admin', 'location.verify')
on conflict do nothing;

create table wg.location_verification (
    id             uuid primary key default gen_random_uuid(),
    client_id      uuid not null unique,              -- made on the phone, so a repeated upload is stored once
    site_id        uuid not null references wg.site(id),
    lat            double precision not null check (lat between -90 and 90),
    lon            double precision not null check (lon between -180 and 180),
    accuracy_m     double precision not null check (accuracy_m >= 0),
    captured_at    timestamptz not null,              -- time of the GPS fix on the device
    received_at    timestamptz not null default now(),
    submitted_by   text not null,
    note           text check (length(note) <= 500),
    status         text not null default 'pending' check (status in ('pending', 'verified', 'rejected')),
    reviewed_by    text,
    reviewed_at    timestamptz,
    review_note    text check (length(review_note) <= 500),
    replaced_lat   double precision,                  -- the position the approval replaced
    replaced_lon   double precision,
    replaced_source text,
    check ((status = 'pending') = (reviewed_by is null)),
    check (reviewed_by is null or lower(reviewed_by) <> lower(submitted_by))
);
create index location_verification_site_idx on wg.location_verification(site_id, received_at desc);

create table wg.location_photo (
    id              uuid primary key default gen_random_uuid(),
    verification_id uuid not null references wg.location_verification(id) on delete cascade,
    size_bytes      integer not null check (size_bytes > 0),
    sha256          text not null,
    data            bytea not null,                   -- re-encoded JPEG, see services/complaints.reencode_photo
    unique (verification_id, sha256)
);

-- not_verified | pending | verified | rejected. A position edited by hand after an approval is no longer "verified".
create function wg.location_status(p_site uuid) returns text
language sql stable as $$
    select case
        when exists (select 1 from wg.location_verification v where v.site_id = p_site and v.status = 'pending')
            then 'pending'
        when exists (select 1 from wg.location_verification v join wg.site s on s.id = v.site_id
                      where v.site_id = p_site and v.status = 'verified'
                        and abs(extensions.st_y(s.location::extensions.geometry) - v.lat) < 0.0000001
                        and abs(extensions.st_x(s.location::extensions.geometry) - v.lon) < 0.0000001)
            then 'verified'
        when (select v.status from wg.location_verification v where v.site_id = p_site
               order by v.reviewed_at desc limit 1) = 'rejected'
            then 'rejected'
        else 'not_verified'
    end
$$;

-- access for signed-in requests (see 0023): only the sites of the user's tenant
alter table wg.location_verification enable row level security;
create policy tenant_isolation on wg.location_verification to wg_tenant_app
    using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site));
alter table wg.location_photo enable row level security;
create policy tenant_isolation on wg.location_photo to wg_tenant_app
    using (verification_id in (select id from wg.location_verification))
    with check (verification_id in (select id from wg.location_verification));
revoke all on wg.location_verification, wg.location_photo from wg_tenant_app;
grant select, insert on wg.location_verification, wg.location_photo to wg_tenant_app;
grant update (status, reviewed_by, reviewed_at, review_note, replaced_lat, replaced_lon, replaced_source)
    on wg.location_verification to wg_tenant_app;
grant execute on function wg.location_status(uuid) to wg_tenant_app;
