"""Pipeline network records. Connections are only what a survey or an officer states; nothing is inferred from distance."""

import json

from psycopg import errors

TYPES = {"LineString": "pipeline", "Point": "valve", "Polygon": "service_area", "MultiPolygon": "service_area"}


class NetworkError(ValueError):
    pass


def _positions(coords):
    if coords and isinstance(coords[0], (int, float)):
        yield coords
    else:
        for c in coords:
            yield from _positions(c)


def check_geometry(geometry: dict) -> str:
    """Return the feature kind, or raise. Coordinates must be WGS84 longitude, latitude."""
    kind = TYPES.get((geometry or {}).get("type"))
    if not kind:
        raise NetworkError("Geometry must be a LineString, Point, Polygon or MultiPolygon")
    try:
        points = [(float(p[0]), float(p[1])) for p in _positions(geometry["coordinates"])]
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise NetworkError("Bad coordinates") from exc
    if not points or any(not (-180 <= x <= 180 and -90 <= y <= 90) for x, y in points):
        raise NetworkError("Coordinates must be WGS84 longitude and latitude")
    if kind == "pipeline" and len(set(points)) < 2:
        raise NetworkError("A pipeline needs at least two different points")
    return kind


class NetworkRepo:
    def __init__(self, conn):
        self.conn = conn

    def features(self, include_unverified: bool) -> list[dict]:
        rows = self.conn.execute(
            """select f.id::text, f.kind, f.code, f.name, extensions.st_asgeojson(f.geom) as geometry,
                      round(f.length_m::numeric, 1)::float8 as length_m, a.name as from_name, b.name as to_name,
                      c.name as served_by, p.code as pipe_code, r.code as area_code, r.name as area_name,
                      case when f.kind = 'pipeline' then
                        (select array(select distinct v from unnest(f.villages || coalesce(r.villages, '{}')) v order by v))
                        else f.villages end as villages,
                      f.material, f.diameter_mm, f.source, f.source_ref, f.note, f.status, f.created_by,
                      round(extensions.st_distance(extensions.st_startpoint(f.geom)::extensions.geography, a.location)::numeric)::int as from_gap_m,
                      round(extensions.st_distance(extensions.st_endpoint(f.geom)::extensions.geography, b.location)::numeric)::int as to_gap_m,
                      (select array_agg(v.code order by v.code) from wg.network_feature v
                        where v.pipe_id = f.id and v.status = 'verified') as valves
               from wg.network_feature f
               left join wg.site a on a.id = f.from_site_id left join wg.site b on b.id = f.to_site_id
               left join wg.site c on c.id = f.site_id
               left join wg.network_feature p on p.id = f.pipe_id
               left join wg.network_feature r on r.id = f.area_id and r.status = 'verified'
               where f.status = 'verified' or (%s and f.status = 'pending')
               order by f.kind, f.code""", (include_unverified,)).fetchall()
        for r in rows:
            r["geometry"] = json.loads(r["geometry"])
        return rows

    def _site(self, code, scheme_id):
        if not code:
            return None
        row = self.conn.execute("select id from wg.site where code = %s and scheme_id = %s", (code, scheme_id)).fetchone()
        if not row:
            raise NetworkError(f"No site with code {code}")
        return row["id"]

    def _feature(self, code, kind, scheme_id):
        if not code:
            return None
        row = self.conn.execute("select id from wg.network_feature where code = %s and kind = %s and scheme_id = %s "
                                "and status in ('pending','verified')", (code, kind, scheme_id)).fetchone()
        if not row:
            raise NetworkError(f"No {kind.replace('_', ' ')} with code {code}")
        return row["id"]

    def _scheme(self, props: dict):
        """The scheme of the named sites, else the only scheme the user can see."""
        codes = [c for c in (props.get("from_code"), props.get("to_code"), props.get("site_code")) if c]
        rows = (self.conn.execute("select distinct scheme_id as id from wg.site where code = any(%s)", (codes,)) if codes
                else self.conn.execute("select id from wg.scheme")).fetchall()
        if len(rows) != 1:
            raise NetworkError("Cannot tell which scheme this belongs to: give a site code from one scheme")
        return rows[0]["id"]

    def add(self, actor: str, geometry: dict, props: dict, source: str, source_ref: str) -> bool:
        """Insert one pending feature. False when the same code already exists (no duplicates)."""
        kind = check_geometry(geometry)
        code = str(props.get("code") or "").strip()
        if not code or len(code) > 60:
            raise NetworkError("Every feature needs a code of up to 60 characters")
        scheme = self._scheme(props)
        if self.conn.execute("select 1 from wg.network_feature where scheme_id = %s and kind = %s and code = %s "
                             "and status in ('pending','verified')", (scheme, kind, code)).fetchone():
            return False
        villages = props.get("villages") or []
        if isinstance(villages, str):
            villages = villages.split(",")
        diameter = props.get("diameter_mm") or None
        try:
            diameter = None if diameter is None else int(diameter)
            if diameter is not None and diameter <= 0:
                raise ValueError
            row = self.conn.execute(
                """insert into wg.network_feature(scheme_id, kind, code, name, geom, from_site_id, to_site_id, site_id,
                     pipe_id, area_id, villages, material, diameter_mm, source, source_ref, note, created_by)
                   values (%s,%s,%s,%s, extensions.st_setsrid(extensions.st_geomfromgeojson(%s),4326),
                     %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
                (scheme, kind, code, props.get("name"), json.dumps(geometry),
                 self._site(props.get("from_code"), scheme), self._site(props.get("to_code"), scheme),
                 self._site(props.get("site_code"), scheme),
                 self._feature(props.get("on_pipe"), "pipeline", scheme),
                 self._feature(props.get("service_area"), "service_area", scheme),
                 [str(v).strip() for v in villages if str(v).strip()], props.get("material"), diameter,
                 source, source_ref, props.get("note"), actor)).fetchone()
        except (ValueError, TypeError) as exc:
            raise NetworkError(str(exc) if isinstance(exc, NetworkError) else f"{code}: diameter must be a whole number above 0") from exc
        except errors.DataError as exc:
            raise NetworkError(f"{code}: the geometry cannot be read") from exc
        except errors.CheckViolation as exc:
            raise NetworkError(f"{code}: the shape is not valid (check for a self-crossing boundary)") from exc
        self._audit(actor, "network.add", row["id"])
        return True

    def _audit(self, actor, action, feature_id):
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id) values (%s,%s,'network_feature',%s)",
                          (actor, action, str(feature_id)))

    def import_geojson(self, actor: str, collection: dict, source_ref: str) -> dict:
        """All or nothing: any bad feature rejects the whole file."""
        features = collection.get("features") if collection.get("type") == "FeatureCollection" else None
        if not isinstance(features, list) or not 0 < len(features) <= 2000:
            raise NetworkError("Give a GeoJSON FeatureCollection with 1 to 2000 features")
        crs = json.dumps(collection.get("crs") or "")
        if collection.get("crs") and not ("CRS84" in crs or "4326" in crs):
            raise NetworkError("Export the survey in WGS84 (EPSG:4326)")
        order = {"service_area": 0, "pipeline": 1, "valve": 2}
        items = sorted(((check_geometry(f.get("geometry")), f) for f in features), key=lambda x: order[x[0]])
        added, skipped = 0, []
        with self.conn.transaction():
            for _, f in items:
                props = f.get("properties") or {}
                if self.add(actor, f["geometry"], props, "survey", source_ref):
                    added += 1
                else:
                    skipped.append(str(props.get("code")))
        self.conn.commit()
        return {"added": added, "skipped_existing": skipped}

    def draw(self, actor: str, geometry: dict, props: dict, source_ref: str) -> dict:
        with self.conn.transaction():
            if not self.add(actor, geometry, props, "manual", source_ref):
                raise NetworkError("This code already exists")
        self.conn.commit()
        return {"added": 1}

    def delete(self, actor: str, feature_id: str) -> dict:
        """The creator may remove their own record while it still awaits verification, and never after."""
        with self.conn.transaction():
            row = self.conn.execute("select status, created_by, code from wg.network_feature where id = %s for update",
                                    (feature_id,)).fetchone()
            if not row or row["status"] != "pending":
                raise NetworkError("Only a record awaiting verification can be deleted; reload the map")
            if row["created_by"].lower() != actor.lower():
                raise NetworkError("Only the person who added this record can delete it")
            if self.conn.execute("select 1 from wg.network_feature where pipe_id = %s or area_id = %s limit 1",
                                 (feature_id, feature_id)).fetchone():
                raise NetworkError(f"{row['code']}: other records are linked to this one. Delete them first")
            self.conn.execute("delete from wg.network_feature where id = %s", (feature_id,))
            self._audit(actor, "network.delete", feature_id)
        self.conn.commit()
        return {"deleted": 1}

    def review(self, actor: str, ids: list[str], action: str, note: str | None) -> dict:
        need = "verified" if action == "retire" else "pending"
        status = {"verify": "verified", "reject": "rejected", "retire": "retired"}[action]
        if action != "verify" and len(note or "") < 3:
            raise NetworkError("Write why")
        with self.conn.transaction():
            for i in ids:
                row = self.conn.execute("select status, created_by, code from wg.network_feature where id = %s for update", (i,)).fetchone()
                if not row or row["status"] != need:
                    raise NetworkError("This record is no longer awaiting that action; reload the map")
                if action == "verify" and row["created_by"].lower() == actor.lower():
                    raise NetworkError(f"{row['code']}: another officer must verify what you entered")
                self.conn.execute("update wg.network_feature set status = %s, reviewed_by = %s, reviewed_at = now(), "
                                  "review_note = %s where id = %s", (status, actor, note, i))
                self._audit(actor, f"network.{action}", i)
        self.conn.commit()
        return {"updated": len(ids)}
