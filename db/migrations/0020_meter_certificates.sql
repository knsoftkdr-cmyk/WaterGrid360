-- Item 057: meter calibration certificates (evidence only; does not approve rows in wg.calibration).
create table wg.meter_certificate (
    id                  uuid primary key default gen_random_uuid(),
    device_id           uuid not null references wg.device(id) on delete cascade,
    serial_number       text not null check (length(serial_number) between 1 and 100),
    certificate_number  text not null check (length(certificate_number) between 1 and 100),
    calibration_date    date not null,
    expiry_date         date not null,
    filename            text not null,
    size_bytes          integer not null check (size_bytes between 1 and 8388608),
    sha256              text not null,
    data                bytea not null,
    uploaded_by         text not null,
    uploaded_at         timestamptz not null default now(),
    check (expiry_date > calibration_date),
    unique (device_id, certificate_number)
);
create index meter_certificate_device_idx on wg.meter_certificate(device_id, calibration_date desc);
