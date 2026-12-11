from app.services.registry_seed import device_code, expand_profile, load_seed


def test_seed_file_is_consistent():
    data = load_seed()
    site_codes = {s["code"] for s in data["sites"]}
    assert len(site_codes) == len(data["sites"]), "duplicate site code"
    assert len(data["devices"]) == 30, "Mirrant account lists 30 devices"
    codes = [device_code(d) for d in data["devices"]]
    assert len(codes) == len(set(codes)), "duplicate device code"
    vendor_ids = [d["vendor_id"] for d in data["devices"] if d["vendor_id"]]
    assert len(vendor_ids) == len(set(vendor_ids)), "duplicate Mirrant device id"
    for d in data["devices"]:
        assert d["site"] in site_codes, f"{d['name']} points to unknown site {d['site']}"


def test_every_device_profile_expands_to_unique_tags():
    for d in load_seed()["devices"]:
        tags = expand_profile(d)
        assert tags, d["name"]
        assert len({t.code for t in tags}) == len(tags), f"duplicate tag code in {d['name']}"


def test_pump_house_profile_matches_mirrant_tabs():
    # Pedda Vaduguru: 2 pressure transmitters, 2 flowmeters, 4 pumps, 4 energy meters, D45-D48
    dev = {"profile": "pump_house", "pt": 2, "fm": 2, "pumps": 4, "em": 4, "digital": ["D45", "D46", "D47", "D48"]}
    codes = {t.code for t in expand_profile(dev)}
    assert {"SUMP_LEVEL", "PT1", "PT2", "FM2_FLOW_RATE", "P4_STATUS", "EM4_MONTHLY_KWH", "D48"} <= codes
    assert len(codes) == 1 + 2 + 2 * 3 + 4 * 3 + 4 * 3 + 4


def test_chlorine_range_flags_the_observed_328_mg_per_l():
    tags = {t.code: t for t in expand_profile({"profile": "analyser_clear"})}
    assert tags["CHLORINE"].range_max < 328
