-- Task 144: is the component part of a JJM scheme or a legacy one? Empty means not known.
alter table wg.site_component add column category text check (category in ('jjm', 'legacy'));
