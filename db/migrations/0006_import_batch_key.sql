-- Different exports can have identical bytes (e.g. unwired channels that report 0.00 all month),
-- and each still belongs to its own tag. A batch is identified by content AND file name.
alter table wg.import_batch drop constraint import_batch_file_sha256_key;
alter table wg.import_batch add constraint import_batch_file_key unique (file_sha256, file_name);
