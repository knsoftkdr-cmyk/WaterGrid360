-- Per-tag completeness and gap summary, rebuilt by the quality engine on every run (DATA-04, DATA-07).
create table wg.tag_quality_summary (
    tag_id          uuid primary key references wg.tag(id),
    as_of           timestamptz not null,
    first_ts        timestamptz,
    last_ts         timestamptz,
    gaps            integer not null default 0,
    missing_hours   numeric not null default 0,
    completeness    numeric                      -- percent of 30 s slots received, first reading .. as_of
);
