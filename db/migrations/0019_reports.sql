-- Generated reports (like Mirrant's "View Generated Reports"): who made which report with which settings, and the
-- file itself so anyone with access can download it again. Files are kept 90 days (see ReportRepo.purge).
create table wg.report_run (
    id            uuid primary key default gen_random_uuid(),
    kind          text not null check (kind in ('readings', 'operations', 'alerts_incidents')),
    title         text not null,
    params        jsonb not null,
    status        text not null check (status in ('done', 'failed')),
    error         text,
    rows          integer,
    file_name     text,
    content_type  text,
    size_bytes    integer,
    data          bytea,
    created_by    text not null,
    created_at    timestamptz not null default now()
);
create index report_run_created_idx on wg.report_run(created_at desc);
