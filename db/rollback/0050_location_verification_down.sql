-- Undo 0050_location_verification.sql. THIS DELETES THE VERIFICATION HISTORY AND PHOTOS: take a backup first.
-- Positions already approved stay on wg.site. Restore the previous application code as well.
begin;
drop function if exists wg.location_status(uuid);
drop table if exists wg.location_photo;
drop table if exists wg.location_verification;
delete from wg.role_permission where permission in ('location.capture', 'location.verify');
-- fails on purpose while users still have the DTU Officer role: give them another role first
delete from wg.app_role where code = 'dtu_officer';
delete from wg.schema_migrations where name = '0050_location_verification.sql';
commit;
