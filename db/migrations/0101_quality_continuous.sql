-- Task 6, data quality framework: duplicate and future-time rules.
insert into wg.quality_rule(code, name, description, severity, params) values
 ('DUPLICATE_ROW', 'Duplicate rows', 'The same time appears more than once in a source file. Rows that disagree are the real problem.',
  'info', '{}'),
 ('FUTURE_TIMESTAMP', 'Future time', 'The source row carries a time later than the import itself. The row is not loaded.',
  'warning', '{"tolerance_minutes": 10}')
on conflict (code) do nothing;

-- rows_read = accepted + rows_duplicate + rows_bad. Null = imported before this was counted.
alter table wg.import_batch add column rows_duplicate integer check (rows_duplicate >= 0);
alter table wg.import_batch add column rows_conflict integer check (rows_conflict >= 0);   -- duplicates with another value
