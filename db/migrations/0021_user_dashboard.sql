-- Register 142: each user's saved dashboards (boards = list of {name, tiles}).
-- New table only. Nothing existing is changed.
create table wg.user_dashboard (
    username    text primary key,
    boards      jsonb not null default '[]'::jsonb,
    updated_at  timestamptz not null default now()
);