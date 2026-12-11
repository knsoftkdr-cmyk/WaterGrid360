-- DATA-08: record of each migration reconciliation run (counts, hashes, links, sample values).
create table wg.reconciliation_run (
    id              bigint generated always as identity primary key,
    at              timestamptz not null default now(),
    source          text not null,
    files           integer not null,
    rows_checked    bigint not null,
    mismatches      integer not null,
    passed          boolean not null,
    detail          jsonb not null
);
