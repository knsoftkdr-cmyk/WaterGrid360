-- SOP purpose chosen for each version's extraction, and the reason a task needs an engineer's eye.
alter table wg.sop_document add column purpose text not null default 'complete_manual' check (purpose in
    ('installation', 'routine_inspection', 'preventive_maintenance', 'corrective_maintenance', 'operation',
     'storage_preservation', 'safety_procedures', 'complete_manual'));
alter table wg.sop_task add column review_note text;
