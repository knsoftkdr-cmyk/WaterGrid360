from app.migrate import migration_files


def test_migrations_are_ordered_and_unique():
    names = [p.name for p in migration_files()]
    assert names == sorted(names)
    assert names[0].startswith("0001")
    assert len(names) >= 4


def test_app_tables_live_in_private_schema():
    # Supabase exposes `public` through its REST API; our tables must not be there.
    for path in migration_files():
        sql = path.read_text(encoding="utf-8").lower()
        assert "create table public." not in sql
        assert "timescaledb" not in sql or "deprecated" in sql
