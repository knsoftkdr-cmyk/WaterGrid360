-- Task 153: allow distribution networks in the corridor table.
alter table wg.main_corridor drop constraint main_corridor_main_type_check;
alter table wg.main_corridor add constraint main_corridor_main_type_check
    check (main_type in ('raw_main', 'gravity_main', 'rising_main', 'distribution'));
