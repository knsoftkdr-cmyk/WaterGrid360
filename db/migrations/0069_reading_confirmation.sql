-- Task 086: an officer's confirmation that a flagged analyser reading is genuine, so it is not flagged again.
create table wg.reading_confirmation (
    tag_num      int not null references wg.tag(num),
    ts           timestamptz not null,
    confirmed_by text not null,
    note         text not null,
    created_at   timestamptz not null default now(),
    primary key (tag_num, ts)
);
alter table wg.reading_confirmation enable row level security;
create policy tenant_isolation on wg.reading_confirmation to wg_tenant_app
    using (tag_num in (select num from wg.tag)) with check (tag_num in (select num from wg.tag));
