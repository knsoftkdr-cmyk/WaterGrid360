-- WaterGrid 360 – base schema and extensions (Supabase / PostgreSQL 15+)
-- App tables live in the private schema `wg`, not `public`, so Supabase's
-- auto-generated REST API does not expose them. The FastAPI backend is the only gateway.

-- PostGIS is available on Supabase. Supabase installs extensions into the `extensions` schema.
create schema if not exists extensions;
create extension if not exists postgis with schema extensions;

create schema if not exists wg;

-- Keep timestamps in UTC inside the database; the UI converts to IST.
comment on schema wg is 'WaterGrid 360 application schema (private; accessed via FastAPI only)';
