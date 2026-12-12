-- Site locations for the GIS map (GIS-01).
-- location_source says how far a position can be trusted:
--   surveyed    : measured on site (GPS pin from field staff)
--   mirrant     : the location stored on the device in Mirrant Cloud (checked as near Tadipatri)
--   approximate : village centre from OpenStreetMap, to be replaced by a surveyed position
-- Mirrant's other device locations are defaults (Mumbai, Delhi, ...) and are not used.

alter table wg.site add column location_source text
    check (location_source in ('surveyed', 'mirrant', 'approximate'));
alter table wg.site add column location_note text;
alter table wg.site add column location_updated_by text;
alter table wg.site add column location_updated_at timestamptz;

insert into wg.role_permission(role, permission) values ('engineer', 'assets.manage'), ('admin', 'assets.manage');

update wg.site s set location = extensions.st_setsrid(extensions.st_makepoint(v.lon, v.lat), 4326)::extensions.geography,
       location_source = v.src, location_note = v.note, location_updated_by = 'system', location_updated_at = now()
from (values
    ('INTAKE',              14.81231, 78.22679, 'mirrant', 'Mirrant device MA263FM_G2'),
    ('WTP-BALAPPAKONA',     14.87723, 78.16254, 'mirrant', 'Mirrant device MA263FM_C2'),
    ('GLBR-BALAPPAKONA',    14.88493, 78.16282, 'mirrant', 'Mirrant device MA263FM_S1'),
    ('GLBR-GVENKATAMPALLI', 15.07042, 77.68456, 'mirrant', 'Mirrant device MA263FM_BE1'),
    ('GLBR-LAKSHMIPALLI',   15.03518, 77.71090, 'mirrant', 'Mirrant device MA263FM_BV1'),
    ('GLBR-YADIKI40KL',     15.05010, 77.87244, 'approximate', 'Yadiki village centre (OpenStreetMap)'),
    ('GLSR-YADIKI',         15.05010, 77.87244, 'approximate', 'Yadiki village centre (OpenStreetMap)'),
    ('PH-YADIKI',           15.05010, 77.87244, 'approximate', 'Yadiki village centre (OpenStreetMap)'),
    ('PH-PEDDAVADUGURU',    15.02102, 77.67374, 'approximate', 'Peddavadugur village centre (OpenStreetMap)'),
    ('PH-YERRAGUNTA',       14.88682, 77.93236, 'approximate', 'Yerraguntapalli village centre (OpenStreetMap)'),
    ('OFF-GANNEVARIPALLI',  14.88528, 78.01148, 'approximate', 'Gannevaripalli village centre (OpenStreetMap)'),
    ('PH-BUGGA',            15.00868, 78.01695, 'approximate', 'Bugga village centre (OpenStreetMap)'),
    ('SUMP-NAGARUR',        14.99661, 77.82746, 'approximate', 'Nagarur village centre (OpenStreetMap)'),
    ('TM-SAJJALADINNE',     14.93258, 78.01880, 'approximate', 'Sajjaladinne village centre (OpenStreetMap)'),
    ('BL-VANGANUR',         14.84783, 78.07880, 'approximate', 'Vanganur village centre (OpenStreetMap)'),
    ('PH-RWSS-OFFICE',      14.90696, 78.00971, 'approximate', 'Tadipatri town centre (OpenStreetMap)'),
    ('HSG-TIDCO',           14.90696, 78.00971, 'approximate', 'Tadipatri town centre (OpenStreetMap)'),
    ('PH-ARAVINDA',         14.90696, 78.00971, 'approximate', 'Tadipatri town centre (OpenStreetMap)'),
    ('IND-ARJAS',           14.90696, 78.00971, 'approximate', 'Tadipatri town centre (OpenStreetMap)'),
    ('IND-SUGUNA',          14.90696, 78.00971, 'approximate', 'Tadipatri town centre (OpenStreetMap)'),
    ('MUN-NANDALAPADU',     14.90696, 78.00971, 'approximate', 'Tadipatri town centre (OpenStreetMap)')
) as v(code, lat, lon, src, note)
where s.code = v.code;
