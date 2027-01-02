-- Chain of custody for Task 087 samples: seal, transport, handovers and the check on receipt.
alter table wg.lab_sample drop constraint lab_sample_status_check;
alter table wg.lab_sample add constraint lab_sample_status_check
    check (status in ('collected', 'in_transit', 'received', 'tested', 'approved', 'rejected'));
alter table wg.lab_sample
    add column seal_number text,
    add column holder      text,   -- who has the sample now
    add column condition   text check (condition in ('good', 'damaged', 'unsuitable'));
create unique index lab_sample_seal on wg.lab_sample(lower(seal_number)) where seal_number is not null;
alter table wg.lab_event add column from_holder text, add column to_holder text;
