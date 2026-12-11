-- Login and roles (IAM-01 pilot step, IAM-03 separation of duties).
-- Local named users with hashed passwords; SSO/OIDC replaces the password part later.
-- Roles and their permissions live in tables so the department's role matrix can change them without code.

create table wg.app_role (
    code        text primary key,
    name        text not null,
    description text not null,
    rank        int  not null
);

create table wg.role_permission (
    role        text not null references wg.app_role(code) on delete cascade,
    permission  text not null,
    primary key (role, permission)
);

create table wg.app_user (
    id                    uuid primary key default gen_random_uuid(),
    username              text not null check (username ~ '^[a-z0-9._-]{3,40}$'),
    full_name             text not null,
    email                 text,
    phone                 text,
    role                  text not null references wg.app_role(code),
    password_hash         text not null,
    must_change_password  boolean not null default true,
    active                boolean not null default true,
    failed_logins         int not null default 0,
    locked_until          timestamptz,
    last_login_at         timestamptz,
    created_by            text,
    created_at            timestamptz not null default now(),
    updated_at            timestamptz not null default now()
);
create unique index app_user_username_uq on wg.app_user (lower(username));

-- Opaque session tokens; only a SHA-256 of the token is stored, so a database copy cannot be used to log in.
create table wg.app_session (
    token_hash  text primary key,
    user_id     uuid not null references wg.app_user(id) on delete cascade,
    created_at  timestamptz not null default now(),
    expires_at  timestamptz not null,
    revoked_at  timestamptz,
    user_agent  text
);
create index app_session_user_idx on wg.app_session (user_id);

insert into wg.app_role (code, name, description, rank) values
 ('viewer',   'Official (view only)', 'RWS officials and inspection: see every page, change nothing.', 1),
 ('operator', 'Operator',             'Plant and IPS shift operators: raise incidents and work on the ones assigned to them.', 2),
 ('engineer', 'Engineer',             'AE / DEE: assign work, approve or send back fixes, resolve data quality issues.', 3),
 ('admin',    'Administrator',        'KNSOFT / EE: everything, plus users and roles.', 4);

insert into wg.role_permission (role, permission)
select r, p from (values
 ('operator', 'incident.create'), ('operator', 'incident.work'), ('operator', 'quality.acknowledge'),
 ('engineer', 'incident.create'), ('engineer', 'incident.work'), ('engineer', 'quality.acknowledge'),
 ('engineer', 'incident.assign'), ('engineer', 'incident.approve'), ('engineer', 'quality.manage'),
 ('admin',    'incident.create'), ('admin',    'incident.work'), ('admin',    'quality.acknowledge'),
 ('admin',    'incident.assign'), ('admin',    'incident.approve'), ('admin',    'quality.manage'),
 ('admin',    'users.manage')
) as v(r, p);
