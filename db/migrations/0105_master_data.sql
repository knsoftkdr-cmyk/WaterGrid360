-- Task 4, master data: one government code, one area.
alter table wg.admin_area add constraint admin_area_lgd_format check (lgd_code ~ '^[0-9]{1,10}$');
create unique index admin_area_lgd_unique on wg.admin_area(level, lgd_code) where lgd_code is not null;
alter table wg.admin_area add column updated_by text;
alter table wg.admin_area add column updated_at timestamptz not null default now();
create trigger admin_area_version after insert or update on wg.admin_area
    for each row execute function wg.track_version();
