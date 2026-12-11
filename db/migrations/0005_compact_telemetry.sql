-- Compact telemetry storage for Supabase (free tier: 500 MB).
--
-- Mirrant samples every 30 s, and most signals sit at the same value for hours
-- (pump status, tank levels). We store a reading only when the value changes, plus a
-- heartbeat at least every 15 minutes. A stored value holds until the next row, so the
-- original 30 s series can be reconstructed exactly, and gaps longer than 15 min stay visible.
-- On the real exports this keeps ~26% of rows (1.39 M of 5.32 M).
--
-- Rows reference tags by a small integer and carry no per-row batch id; lineage lives in
-- wg.import_batch (file SHA-256, tag, time range, row counts).

alter table wg.tag add column num integer generated always as identity;
alter table wg.tag add constraint tag_num_key unique (num);

alter table wg.tag drop constraint tag_kind_check;
alter table wg.tag add constraint tag_kind_check check (kind in (
    'instant', 'counter', 'daily_counter', 'monthly_counter', 'state', 'digital',
    'hourly_total', 'daily_total'));

drop table wg.observation cascade;   -- empty at this point; drops all partitions

create table wg.observation (
    tag_num  integer not null references wg.tag(num),
    ts       timestamptz not null,
    value    double precision,
    quality  smallint not null default 0,
    primary key (tag_num, ts)
) partition by range (ts);

create table wg.observation_default partition of wg.observation default;

comment on table wg.observation is
    'Change-only telemetry with 15-minute heartbeat. A value holds until the next row for the same tag.';

select wg.ensure_observation_partitions(date '2026-01-01', date '2027-12-01');

alter table wg.import_batch add column rows_bad integer;
alter table wg.import_batch add column skipped_reason text;
alter table wg.import_batch drop constraint import_batch_status_check;
alter table wg.import_batch add constraint import_batch_status_check
    check (status in ('running', 'done', 'failed', 'skipped'));
