-- Task 145: gravity eligibility and division-submitted actual staff for intake/headworks.
alter table wg.site_component
    add column gravity boolean,                              -- empty means not known
    add column actual_staff numeric(7, 3) check (actual_staff >= 0),
    add column override_reason text,
    add constraint site_component_override_check check (actual_staff is null or override_reason is not null);
-- A headworks norm has no JJM/legacy split.
alter table wg.staff_norm drop constraint staff_norm_category_check;
alter table wg.staff_norm add constraint staff_norm_category_check check (category in ('jjm', 'legacy', 'all'));
