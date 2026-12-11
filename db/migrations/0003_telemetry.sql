-- Telemetry storage (backlog DATA-03, DATA-05, INT-04)
-- Supabase deprecated TimescaleDB on Postgres 17, so we use native range partitioning
-- by month, with a helper that creates partitions ahead of the data.

create table wg.import_batch (
    id              uuid primary key default gen_random_uuid(),
    source          text not null,             -- 'mirrant_csv', later 'iosense_api'
    file_name       text,
    file_sha256     text unique,               -- same file twice = same batch (idempotent)
    tag_id          uuid references wg.tag(id),
    rows_read       integer,
    rows_loaded     integer,
    first_ts        timestamptz,
    last_ts         timestamptz,
    status          text not null default 'running' check (status in ('running', 'done', 'failed')),
    error           text,
    started_at      timestamptz not null default now(),
    finished_at     timestamptz
);

-- One row per tag per timestamp. `quality` is a bitmask filled by the quality engine:
--   0 = not evaluated / good, 1 = out_of_range, 2 = stale, 4 = flatline,
--   8 = step_change, 16 = physics_mismatch, 32 = counter_reset, 64 = gap_before
create table wg.observation (
    tag_id      uuid not null references wg.tag(id),
    ts          timestamptz not null,
    value       double precision,
    quality     smallint not null default 0,
    batch_id    uuid references wg.import_batch(id),
    primary key (tag_id, ts)
) partition by range (ts);

create table wg.observation_default partition of wg.observation default;

-- Create monthly partitions covering [p_from, p_to). Safe to re-run.
create or replace function wg.ensure_observation_partitions(p_from date, p_to date)
returns integer
language plpgsql
as $$
declare
    m       date := date_trunc('month', p_from)::date;
    created integer := 0;
    pname   text;
begin
    while m < p_to loop
        pname := format('observation_%s', to_char(m, 'YYYY_MM'));
        if not exists (
            select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'wg' and c.relname = pname
        ) then
            execute format(
                'create table wg.%I partition of wg.observation for values from (%L) to (%L)',
                pname, m, (m + interval '1 month')::date);
            created := created + 1;
        end if;
        m := (m + interval '1 month')::date;
    end loop;
    return created;
end;
$$;

-- Partitions for the data we already hold (Jan 2026 onward) and the next 12 months.
select wg.ensure_observation_partitions(date '2026-01-01', date '2027-12-01');

create index observation_ts_brin on wg.observation using brin (ts);

-- Latest value per tag, maintained by the importer (fast dashboard reads).
create table wg.tag_latest (
    tag_id      uuid primary key references wg.tag(id),
    ts          timestamptz not null,
    value       double precision,
    quality     smallint not null default 0,
    updated_at  timestamptz not null default now()
);
