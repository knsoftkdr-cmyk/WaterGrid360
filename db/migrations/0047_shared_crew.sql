-- Task 150: host crew for a co-located OHT or GSR. Adds columns only.
alter table wg.site_component
    add column if not exists host_component_id uuid references wg.site_component(id) on delete set null,
    add column if not exists sharing_ref text,
    add column if not exists safety_ok boolean not null default false;
