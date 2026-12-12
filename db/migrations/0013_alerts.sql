-- Alerts (MON-02/03/05): rules with thresholds and hysteresis, raised alerts, and optional automatic incidents.
-- Alerts only watch readings. WaterGrid never switches pumps or valves; people act and record it in an incident.

create table wg.alert_rule (
    code            text primary key,
    name            text not null,
    description     text,
    -- below / above: a reading crosses the threshold; state_on: a state tag reads 1;
    -- power_no_flow / energy_per_m3: daily checks from operations analytics.
    kind            text not null check (kind in ('below', 'above', 'state_on', 'power_no_flow', 'energy_per_m3')),
    quantity        text,
    site_types      text[],                 -- null = any site type
    tag_pattern     text,                   -- SQL ILIKE on the tag code, e.g. %TRIP%
    threshold       double precision,
    clear_at        double precision,       -- hysteresis: the reading must come back past this to clear
    hold_minutes    integer not null default 15 check (hold_minutes between 0 and 1440),
    severity        text not null check (severity in ('info', 'warning', 'critical')),
    auto_incident   boolean not null default false,
    assign_to       text,                   -- username that automatic incidents are assigned to
    enabled         boolean not null default true,
    updated_by      text,
    updated_at      timestamptz not null default now()
);

create table wg.alert (
    id                uuid primary key default gen_random_uuid(),
    rule_code         text not null references wg.alert_rule(code),
    fingerprint       text not null,          -- rule + what it is about; one active alert per fingerprint
    tag_id            uuid references wg.tag(id),
    site_id           uuid references wg.site(id),
    device_id         uuid references wg.device(id),
    severity          text not null check (severity in ('info', 'warning', 'critical')),
    status            text not null default 'active' check (status in ('active', 'acknowledged', 'cleared')),
    message           text not null,
    value             double precision,       -- reading that raised it
    worst_value       double precision,       -- furthest past the threshold while active
    started_at        timestamptz not null,   -- when the condition began (reading time)
    raised_at         timestamptz not null default now(),
    cleared_at        timestamptz,            -- reading time the condition ended
    acknowledged_by   text,
    acknowledged_at   timestamptz,
    incident_id       uuid references wg.incident(id),
    detail            jsonb not null default '{}'::jsonb,
    last_evaluated_at timestamptz not null default now()
);
create unique index alert_one_open_uq on wg.alert(fingerprint) where status <> 'cleared';
create index alert_status_idx on wg.alert(status, severity);
create index alert_site_idx on wg.alert(site_id);

create table wg.alert_event (
    id        bigint generated always as identity primary key,
    alert_id  uuid not null references wg.alert(id) on delete cascade,
    at        timestamptz not null default now(),
    actor     text not null,
    action    text not null,
    note      text
);
create index alert_event_idx on wg.alert_event(alert_id, at);

alter table wg.incident add column alert_id uuid references wg.alert(id);
create unique index incident_open_alert_uq on wg.incident(alert_id) where status <> 'closed' and alert_id is not null;

insert into wg.role_permission(role, permission) values
    ('operator', 'alerts.acknowledge'),
    ('engineer', 'alerts.acknowledge'), ('engineer', 'alerts.manage'),
    ('admin', 'alerts.acknowledge'), ('admin', 'alerts.manage');

-- Starting rules. Limits: BIS 10500 drinking water (chlorine 0.2 mg/L minimum, turbidity 5 NTU, pH 6.5–8.5).
-- Engineers can change any limit, the hold time, automatic incidents and the assignee on the Alerts page.
insert into wg.alert_rule(code, name, description, kind, quantity, site_types, tag_pattern, threshold, clear_at,
                          hold_minutes, severity, auto_incident) values
('CHLORINE_LOW', 'Residual chlorine low', 'Treated water chlorine below the BIS minimum.', 'below', 'chlorine', null, null, 0.2, 0.3, 30, 'critical', true),
('CHLORINE_HIGH', 'Residual chlorine high', 'Chlorine dose too high.', 'above', 'chlorine', null, null, 4, 3.5, 30, 'warning', false),
('TURBIDITY_HIGH', 'Turbidity high', 'Treated water turbidity above the BIS limit.', 'above', 'turbidity', null, null, 5, 4, 30, 'critical', true),
('PH_LOW', 'pH low', 'pH below the BIS range.', 'below', 'ph', null, null, 6.5, 6.6, 30, 'warning', false),
('PH_HIGH', 'pH high', 'pH above the BIS range.', 'above', 'ph', null, null, 8.5, 8.4, 30, 'warning', false),
('SUMP_LOW', 'Sump level low', 'Pump house sump nearly empty: pumps may run dry.', 'below', 'level', '{pump_house,sump}', null, 0.3, 0.5, 15, 'warning', false),
('RESERVOIR_LOW', 'Reservoir level low', 'Service reservoir nearly empty: supply to villages may stop.', 'below', 'level', '{glbr,glsr}', null, 0.3, 0.5, 60, 'info', false),
('PUMP_TRIP', 'Pump tripped', 'A pump trip signal is on.', 'state_on', 'state', null, '%TRIP%', null, null, 0, 'critical', true),
('POWER_NO_FLOW', 'Power used, no flow measured', 'Station used energy for the day but its flow meter read zero: check the flow meter or a closed valve.', 'power_no_flow', null, null, null, 50, null, 0, 'warning', true),
('ENERGY_PER_M3_HIGH', 'Energy per m³ high', 'Station used more energy per m³ than the limit for the day.', 'energy_per_m3', null, null, null, 0.6, null, 0, 'warning', false);
