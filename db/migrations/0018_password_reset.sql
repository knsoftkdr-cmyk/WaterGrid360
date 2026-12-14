-- Self-service password reset by e-mailed link. Only a SHA-256 of the token is stored; a link works once, for 30 minutes.
create table wg.password_reset (
    id           uuid primary key default gen_random_uuid(),
    user_id      uuid not null references wg.app_user(id) on delete cascade,
    token_hash   text not null unique,
    expires_at   timestamptz not null,
    used_at      timestamptz,
    requested_ip text,
    created_at   timestamptz not null default now()
);
create index password_reset_user_idx on wg.password_reset(user_id, created_at desc);
