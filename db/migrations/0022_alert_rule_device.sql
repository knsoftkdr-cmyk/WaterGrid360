-- Alert rule can be limited to one device (vendor_device_id, e.g. MA263FM_S1).
-- null = applies to all devices, so existing rules do not change.
alter table wg.alert_rule add column device_code text;

-- Task 132: overflow alarm for Balappakona GLBR (MA263FM_S1), level above 2.9 m.
-- Added OFF (enabled = false). Turn on only after lead OK.
insert into wg.alert_rule(code, name, description, kind, quantity, site_types, tag_pattern, device_code,
                          threshold, clear_at, hold_minutes, severity, auto_incident, enabled) values
('GLBR_OVERFLOW_S1', 'Overflow risk: Balappakona GLBR',
 'Level above the Mirrant overflow limit (2.9 m) on MA263FM_S1.',
 'above', 'level', null, null, 'MA263FM_S1', 2.9, 2.8, 15, 'warning', false, false);