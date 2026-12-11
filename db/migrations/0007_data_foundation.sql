-- Data foundation per backlog DATA-01 .. DATA-07 (see docs/DATA_TRACKER.md).

-- ---------------------------------------------------------------- DATA-01 entity model
-- Administrative hierarchy: state > district > mandal > gram panchayat > village > habitation.
create table wg.admin_area (
    id          uuid primary key default gen_random_uuid(),
    parent_id   uuid references wg.admin_area(id),
    level       text not null check (level in ('state', 'district', 'mandal', 'gram_panchayat', 'village', 'habitation')),
    code        text not null unique,
    name        text not null,
    name_te     text,
    lgd_code    text,                                   -- Local Government Directory code, when known
    boundary    extensions.geography(MultiPolygon, 4326),
    created_at  timestamptz not null default now()
);
create index admin_area_parent_idx on wg.admin_area(parent_id);

alter table wg.scheme add column area_id uuid references wg.admin_area(id);
alter table wg.site   add column area_id uuid references wg.admin_area(id);

create table wg.customer_class (
    code        text primary key,
    name        text not null,
    description text
);
insert into wg.customer_class (code, name, description) values
 ('domestic',      'Domestic',      'Village / habitation drinking-water supply'),
 ('municipal',     'Municipal',     'Bulk supply to an urban local body'),
 ('industrial',    'Industrial',    'Bulk supply to industry under agreement'),
 ('institutional', 'Institutional', 'Government offices, housing schemes and institutions');
alter table wg.site add column customer_class text references wg.customer_class(code);

-- ---------------------------------------------------------------- DATA-02 stewardship
alter table wg.site   add column merged_into uuid references wg.site(id);
alter table wg.device add column merged_into uuid references wg.device(id);

-- Identifiers held by other systems (Mirrant device id, GIS id, government asset code).
create table wg.external_ref (
    entity      text not null check (entity in ('site', 'device', 'tag')),
    entity_id   uuid not null,
    system      text not null,
    ref         text not null,
    valid_from  timestamptz not null default now(),
    valid_to    timestamptz,
    primary key (system, ref, valid_from)
);
create index external_ref_entity_idx on wg.external_ref(entity, entity_id);

-- Effective-dated history of master records, kept by trigger.
create table wg.entity_version (
    id          bigint generated always as identity primary key,
    entity      text not null,
    entity_id   uuid not null,
    valid_from  timestamptz not null,
    valid_to    timestamptz,
    data        jsonb not null,
    changed_by  text not null default current_user
);
create index entity_version_idx on wg.entity_version(entity, entity_id, valid_from desc);

create or replace function wg.track_version() returns trigger language plpgsql as $$
begin
    if tg_op = 'UPDATE' and to_jsonb(new) = to_jsonb(old) then
        return new;
    end if;
    update wg.entity_version set valid_to = now()
     where entity = tg_table_name and entity_id = new.id and valid_to is null;
    insert into wg.entity_version(entity, entity_id, valid_from, data)
    values (tg_table_name, new.id, now(), to_jsonb(new));
    return new;
end $$;

create trigger site_version   after insert or update on wg.site   for each row execute function wg.track_version();
create trigger device_version after insert or update on wg.device for each row execute function wg.track_version();
create trigger tag_version    after insert or update on wg.tag    for each row execute function wg.track_version();

-- Baseline version for rows that existed before the trigger.
insert into wg.entity_version(entity, entity_id, valid_from, data)
select 'site', id, created_at, to_jsonb(s) from wg.site s
union all select 'device', id, created_at, to_jsonb(d) from wg.device d
union all select 'tag', id, created_at, to_jsonb(t) from wg.tag t;

-- Existing Mirrant ids become external references.
insert into wg.external_ref(entity, entity_id, system, ref, valid_from)
select 'device', id, 'mirrant', vendor_device_id, created_at from wg.device where vendor_device_id is not null;

-- Merge a duplicate site into the surviving one. Devices move, the old name becomes an alias,
-- the old row stays (inactive, merged_into set) so existing references still resolve.
create or replace function wg.merge_site(p_from uuid, p_into uuid, p_actor text) returns void
language plpgsql as $$
begin
    if p_from = p_into then raise exception 'cannot merge a site into itself'; end if;
    update wg.device set site_id = p_into where site_id = p_from;
    insert into wg.site_alias(site_id, alias, source)
        select p_into, name, 'merge' from wg.site where id = p_from
        on conflict do nothing;
    insert into wg.site_alias(site_id, alias, source)
        select p_into, alias, source from wg.site_alias where site_id = p_from
        on conflict do nothing;
    update wg.site set merged_into = p_into, status = 'inactive' where id = p_from;
    insert into wg.audit_log(actor, action, entity, entity_id, detail)
    values (p_actor, 'merge', 'site', p_from::text, jsonb_build_object('into', p_into));
end $$;

-- ---------------------------------------------------------------- DATA-03 evidence objects
create table wg.evidence (
    id          uuid primary key default gen_random_uuid(),
    entity      text not null,
    entity_id   text not null,
    kind        text not null check (kind in ('source_file', 'photo', 'certificate', 'lab_report', 'document')),
    uri         text not null,                         -- local path today; Supabase Storage later
    sha256      text not null,
    bytes       bigint,
    media_type  text,
    created_by  text not null default 'system',
    created_at  timestamptz not null default now()
);
create index evidence_entity_idx on wg.evidence(entity, entity_id);
alter table wg.import_batch add column evidence_id uuid references wg.evidence(id);

-- ---------------------------------------------------------------- DATA-04 calibration & quality
create extension if not exists btree_gist with schema extensions;

alter table wg.device add column calibration_interval_days integer not null default 365;

create table wg.calibration (
    id              uuid primary key default gen_random_uuid(),
    device_id       uuid not null references wg.device(id),
    certificate_ref text,
    valid_from      date not null,
    valid_to        date,                               -- exclusive; null = interval from device
    state           text not null check (state in ('pending', 'approved', 'failed', 'revoked', 'superseded')),
    source          text not null,                      -- 'mirrant_portal', 'certificate', ...
    evidence_id     uuid references wg.evidence(id),
    notes           text,
    created_at      timestamptz not null default now(),
    constraint calibration_no_overlap exclude using gist (
        device_id with =, daterange(valid_from, coalesce(valid_to, 'infinity'::date)) with &&
    ) where (state = 'approved')
);

-- Mirrant shows a "last calibration" date but no certificate: recorded as pending, not approved.
insert into wg.calibration(device_id, valid_from, valid_to, state, source, notes)
select id, last_calibration_on, (last_calibration_on + calibration_interval_days), 'pending', 'mirrant_portal',
       'Date shown in Mirrant Cloud; certificate not yet received'
from wg.device where last_calibration_on is not null;

-- Rows that could not be loaded, kept verbatim for triage and replay (DATA-07).
create table wg.rejected_row (
    id              bigint generated always as identity primary key,
    batch_id        uuid not null references wg.import_batch(id) on delete cascade,
    row_no          integer not null,
    raw             text not null,
    reason_code     text not null,
    status          text not null default 'open' check (status in ('open', 'corrected', 'ignored')),
    corrected_ts    timestamptz,
    corrected_value double precision,
    resolved_by     text,
    resolved_at     timestamptz,
    note            text,
    unique (batch_id, row_no)
);

-- Rule catalogue aligned to the quality spec's reason codes.
delete from wg.quality_rule;
insert into wg.quality_rule (code, name, description, severity, params) values
 ('COMM_LOSS',   'Communication loss',   'Device or tag has sent nothing for longer than the allowed silence.',          'critical', '{"max_silence_minutes": 60}'),
 ('OUT_OF_RANGE','Out of range',         'Reading outside the instrument''s expected range. Marked BAD.',                'critical', '{}'),
 ('RATE_SPIKE',  'Rate spike',           'Jump between consecutive readings larger than half the range span.',          'warning',  '{"fraction_of_span": 0.5}'),
 ('FLATLINE',    'Flatline',             'Value unchanged for a long time on a signal that should vary.',               'warning',  '{"min_hours": 12}'),
 ('CROSS_SENSOR_MISMATCH', 'Pump / flow mismatch', 'Pump running with zero flow, or flow with every pump stopped.',      'warning',  '{"min_minutes": 30}'),
 ('COUNTER_RESET','Counter decrease',    'Cumulative counter went down outside its expected reset time.',               'warning',  '{}'),
 ('MISSING',     'Missing samples',      'Expected 30-second samples absent; gaps are reported, never filled.',         'info',     '{"min_gap_minutes": 30}'),
 ('CAL_UNKNOWN', 'Calibration unknown',  'No approved calibration certificate covers this device.',                     'info',     '{}'),
 ('CAL_EXPIRED', 'Calibration overdue',  'Last known calibration is older than the device''s calibration interval.',    'warning',  '{}'),
 ('NULL_VALUE',  'Null value in source', 'Source row carried no numeric value (e.g. "N/A").',                           'info',     '{}'),
 ('INVALID_PAYLOAD', 'Invalid source row','Source row could not be parsed (e.g. "Invalid date").',                     'warning',  '{}');

-- Device-level issues (calibration, comm loss) have no tag; fingerprint makes re-runs idempotent.
alter table wg.quality_issue alter column tag_id drop not null;
alter table wg.quality_issue add column device_id uuid references wg.device(id);
alter table wg.quality_issue add column fingerprint text;
alter table wg.quality_issue add column last_evaluated_at timestamptz;
create unique index quality_issue_fingerprint_key on wg.quality_issue(fingerprint);

create table wg.quality_issue_event (
    id          bigint generated always as identity primary key,
    issue_id    uuid not null references wg.quality_issue(id) on delete cascade,
    at          timestamptz not null default now(),
    actor       text not null,
    action      text not null,
    note        text
);

-- ---------------------------------------------------------------- DATA-05 retention
create table wg.retention_policy (
    dataset     text primary key,
    keep_days   integer,                                -- null = keep forever
    description text not null
);
insert into wg.retention_policy values
 ('observation',   1095, 'Change-only telemetry, kept 3 years online (proposed; confirm against RWS record policy)'),
 ('import_batch',  null, 'Import lineage, kept forever'),
 ('rejected_row',  null, 'Rejected source rows, kept forever as evidence'),
 ('audit_log',     null, 'Audit trail, kept forever');

-- Drop whole monthly partitions older than the policy. Returns the dropped partition names.
create or replace function wg.apply_retention(p_dry_run boolean default true) returns setof text
language plpgsql as $$
declare
    keep integer;
    r record;
begin
    select keep_days into keep from wg.retention_policy where dataset = 'observation';
    if keep is null then return; end if;
    for r in
        select c.relname from pg_inherits i
        join pg_class c on c.oid = i.inhrelid join pg_class p on p.oid = i.inhparent
        join pg_namespace n on n.oid = p.relnamespace
        where n.nspname = 'wg' and p.relname = 'observation' and c.relname ~ '^observation_\d{4}_\d{2}$'
          and (to_date(substring(c.relname from '\d{4}_\d{2}'), 'YYYY_MM') + interval '1 month') < now() - make_interval(days => keep)
    loop
        if not p_dry_run then execute format('drop table wg.%I', r.relname); end if;
        return next r.relname;
    end loop;
end $$;

-- ---------------------------------------------------------------- DATA-06 lineage & calculations
alter table wg.import_batch add column parser_version text;
alter table wg.import_batch add column schema_version text;
update wg.import_batch set parser_version = 'mirrant_csv/1',
       schema_version = (select max(name) from wg.schema_migrations);

create table wg.calculation (
    code            text not null,
    version         integer not null,
    name            text not null,
    formula         text not null,
    unit            text not null,
    status          text not null default 'proposed' check (status in ('proposed', 'approved', 'retired')),
    approved_by     text,
    effective_from  date,
    primary key (code, version)
);
insert into wg.calculation (code, version, name, formula, unit) values
 ('SPECIFIC_ENERGY', 1, 'Specific energy', 'sum(daily kWh of station meters) / sum(daily m3 pumped) per site per IST day', 'kWh/m3'),
 ('PUMP_RUNTIME',    1, 'Pump runtime',    'sum of intervals where Pn_STATUS = 1, per IST day',                          'h'),
 ('COMPLETENESS',    1, 'Data completeness','received 30 s slots / expected 30 s slots x 100, gaps from change-only storage', '%'),
 ('NRW_BULK',        1, 'Bulk supply balance','raw inflow m3 - sum(metered bulk offtakes m3) per IST day',              'm3');
