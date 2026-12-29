"""Task 133, employee master. HR records are personal data: every route needs an hr permission."""

import math
from datetime import date
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..services.auth import User
from .deps import require, tenant_conn

router = APIRouter(prefix="/api/v1/hr", tags=["hr"])

EmploymentType = Literal["permanent", "daily_rated", "contract"]
Status = Literal["active", "long_leave", "retired", "left"]
_COLUMNS = "id, employee_code, full_name, designation, qualification, employment_type, status, joined_on"


class NewEmployee(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    employee_code: str = Field(min_length=2, max_length=30)
    full_name: str = Field(min_length=2, max_length=100)
    designation: str = Field(min_length=2, max_length=80)
    qualification: str | None = Field(default=None, max_length=200)
    employment_type: EmploymentType
    joined_on: date | None = None


class EmployeeChange(BaseModel):
    """Only the fields that are sent are changed."""

    model_config = ConfigDict(str_strip_whitespace=True)
    designation: str | None = Field(default=None, min_length=2, max_length=80)
    qualification: str | None = Field(default=None, max_length=200)
    employment_type: EmploymentType | None = None
    status: Status | None = None


def get_hr_conn(request: Request):
    with tenant_conn(request) as conn:
        yield conn


@router.get("/employees")
def list_employees(status: Status | None = None, _user: User = Depends(require("hr.view")),
                   conn=Depends(get_hr_conn)) -> list[dict]:
    return conn.execute(
        f"select {_COLUMNS} from wg.employee where (%s::text is null or status = %s) order by full_name",
        (status, status),
    ).fetchall()


@router.post("/employees", status_code=201)
def add_employee(body: NewEmployee, user: User = Depends(require("hr.manage")),
                 conn=Depends(get_hr_conn)) -> dict:
    try:
        row = conn.execute(
            "insert into wg.employee(tenant_id, employee_code, full_name, designation, qualification,"
            " employment_type, joined_on, created_by)"
            " values (nullif(nullif(current_setting('wg.tenant_id', true), '*'), '')::uuid,"
            f" %s, %s, %s, %s, %s, %s, %s) returning {_COLUMNS}",
            (body.employee_code, body.full_name, body.designation, body.qualification or None,
             body.employment_type, body.joined_on, user.username),
        ).fetchone()
    except psycopg.errors.UniqueViolation as exc:
        conn.rollback()
        raise HTTPException(409, "This employee code is already used") from exc
    conn.commit()
    return row


@router.patch("/employees/{employee_id}")
def change_employee(employee_id: UUID, body: EmployeeChange, _user: User = Depends(require("hr.manage")),
                    conn=Depends(get_hr_conn)) -> dict:
    # Column names come from the model above, never from the request text.
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if not changes:
        raise HTTPException(422, "Nothing to change")
    sets = ", ".join(f"{column} = %s" for column in changes)
    row = conn.execute(
        f"update wg.employee set {sets}, updated_at = now() where id = %s returning {_COLUMNS}",
        (*changes.values(), employee_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Employee not found")
    conn.commit()
    return row


# ---- posting history --------------------------------------------------------------------------------

_POSTINGS = ("select p.id, s.code as site_code, s.name as site_name, p.from_date, p.to_date, p.fte::float8 as fte"
             " from wg.employee_posting p join wg.site s on s.id = p.site_id")


class NewPosting(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    site_code: str = Field(min_length=1, max_length=60)
    from_date: date
    fte: float = Field(default=1, ge=0.01, le=1)


class EndPosting(BaseModel):
    to_date: date


@router.get("/employees/{employee_id}/postings")
def list_postings(employee_id: UUID, _user: User = Depends(require("hr.view")),
                  conn=Depends(get_hr_conn)) -> list[dict]:
    return conn.execute(f"{_POSTINGS} where p.employee_id = %s order by p.from_date desc",
                        (employee_id,)).fetchall()


@router.post("/employees/{employee_id}/postings", status_code=201)
def add_posting(employee_id: UUID, body: NewPosting, user: User = Depends(require("hr.manage")),
                conn=Depends(get_hr_conn)) -> dict:
    # Lock the employee so two requests at once cannot both pass the full-time check.
    if conn.execute("select 1 from wg.employee where id = %s for update", (employee_id,)).fetchone() is None:
        raise HTTPException(404, "Employee not found")
    site = conn.execute("select id from wg.site where code = %s", (body.site_code,)).fetchone()
    if site is None:
        raise HTTPException(404, "Site not found")
    used = conn.execute(
        "select coalesce(sum(fte), 0)::float8 as used from wg.employee_posting"
        " where employee_id = %s and (to_date is null or to_date >= %s)",
        (employee_id, body.from_date),
    ).fetchone()["used"]
    if used + body.fte > 1.001:
        raise HTTPException(409, "This would post the employee for more than full time. End the old posting first")
    try:
        new = conn.execute(
            "insert into wg.employee_posting(employee_id, site_id, from_date, fte, created_by)"
            " values (%s, %s, %s, %s, %s) returning id",
            (employee_id, site["id"], body.from_date, body.fte, user.username),
        ).fetchone()
    except psycopg.errors.UniqueViolation as exc:
        conn.rollback()
        raise HTTPException(409, "The employee already has a current posting at this site") from exc
    row = conn.execute(f"{_POSTINGS} where p.id = %s", (new["id"],)).fetchone()
    conn.commit()
    return row


@router.patch("/postings/{posting_id}")
def end_posting(posting_id: UUID, body: EndPosting, _user: User = Depends(require("hr.manage")),
                conn=Depends(get_hr_conn)) -> dict:
    try:
        done = conn.execute(
            "update wg.employee_posting set to_date = %s where id = %s and to_date is null returning id",
            (body.to_date, posting_id),
        ).fetchone()
    except psycopg.errors.CheckViolation as exc:
        conn.rollback()
        raise HTTPException(422, "The end date is before the start date") from exc
    if done is None:
        raise HTTPException(404, "Current posting not found")
    row = conn.execute(f"{_POSTINGS} where p.id = %s", (posting_id,)).fetchone()
    conn.commit()
    return row


# ---- component inventory (task 142) -----------------------------------------------------------------


class Component(BaseModel):
    site_code: str = Field(min_length=1, max_length=60)
    component_type: Literal["intake", "headworks", "pump_station", "rsfp", "ssfp", "oht", "gsr", "raw_main",
                            "gravity_main", "rising_main", "distribution", "not_staffed"]
    skill_level: Literal["highly_skilled", "skilled", "semi_skilled"] | None = None
    village_position: Literal["in_village", "out_village"] | None = None
    co_located: bool = False
    op_status: Literal["operational", "not_operational", "under_construction"] = "operational"
    category: Literal["jjm", "legacy"] | None = None


@router.get("/components")
def list_components(_user: User = Depends(require("hr.view")), conn=Depends(get_hr_conn)) -> list[dict]:
    return conn.execute(
        "select c.id, s.code as site_code, s.name as site_name, c.component_type, c.skill_level,"
        " c.village_position, c.co_located, c.op_status, c.category"
        " from wg.site_component c join wg.site s on s.id = c.site_id order by s.name, c.component_type"
    ).fetchall()


@router.put("/components")
def save_component(body: Component, user: User = Depends(require("hr.manage")), conn=Depends(get_hr_conn)) -> dict:
    """Adds the component, or replaces the details if this site already has this type."""
    site = conn.execute("select id from wg.site where code = %s", (body.site_code,)).fetchone()
    if site is None:
        raise HTTPException(404, "Site not found")
    row = conn.execute(
        "insert into wg.site_component(site_id, component_type, skill_level, village_position, co_located,"
        " op_status, updated_by, category) values (%s, %s, %s, %s, %s, %s, %s, %s)"
        " on conflict (site_id, component_type) do update set skill_level = excluded.skill_level,"
        " village_position = excluded.village_position, co_located = excluded.co_located,"
        " op_status = excluded.op_status, category = excluded.category, updated_by = excluded.updated_by, updated_at = now(),"
        " host_component_id = case when excluded.co_located then site_component.host_component_id end,"
        " sharing_ref = case when excluded.co_located then site_component.sharing_ref end,"
        " safety_ok = excluded.co_located and site_component.safety_ok returning id",
        (site["id"], body.component_type, body.skill_level, body.village_position, body.co_located,
         body.op_status, user.username, body.category),
    ).fetchone()
    conn.commit()
    return row


@router.delete("/components/{component_id}")
def remove_component(component_id: UUID, _user: User = Depends(require("hr.manage")),
                     conn=Depends(get_hr_conn)) -> dict:
    row = conn.execute("delete from wg.site_component where id = %s returning id", (component_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Component not found")
    conn.commit()
    return row


# ---- staffing norm registry (task 143) --------------------------------------------------------------


class NewNorm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    component_type: Literal["intake", "headworks", "pump_station", "rsfp", "ssfp", "oht", "gsr", "raw_main",
                            "gravity_main", "rising_main", "distribution"]
    category: Literal["jjm", "legacy", "all"]
    jurisdiction: str = Field(min_length=2, max_length=80)
    unit: Literal["asset", "km"]
    per_qty: float = Field(gt=0, le=10000)
    staff: float = Field(ge=0, le=1000)
    benchmark_staff: float | None = Field(default=None, ge=0, le=1000)
    min_mld: float | None = Field(default=None, ge=0, le=100000)
    max_mld: float | None = Field(default=None, ge=0, le=100000)
    rounding: Literal["none", "nearest", "up"] = "none"
    source: str = Field(min_length=2, max_length=200)
    note: str | None = Field(default=None, max_length=300)
    effective_from: date


class Approval(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    approval_ref: str = Field(min_length=3, max_length=100)


@router.get("/norms")
def list_norms(_user: User = Depends(require("hr.view")), conn=Depends(get_hr_conn)) -> list[dict]:
    return conn.execute(
        "select id, component_type, category, jurisdiction, unit, per_qty::float8 as per_qty,"
        " staff::float8 as staff, benchmark_staff::float8 as benchmark_staff, min_mld::float8 as min_mld,"
        " max_mld::float8 as max_mld, rounding, source, note, effective_from, approval_ref, approved_by"
        " from wg.staff_norm order by component_type, category, effective_from desc"
    ).fetchall()


@router.post("/norms", status_code=201)
def add_norm(body: NewNorm, user: User = Depends(require("hr.manage")), conn=Depends(get_hr_conn)) -> dict:
    if body.category == "all" and body.component_type != "headworks":
        raise HTTPException(422, "No split is only for headworks")
    if body.min_mld is not None and body.max_mld is not None and body.max_mld < body.min_mld:
        raise HTTPException(422, "Maximum MLD is less than minimum MLD")
    values = body.model_dump()
    values["note"] = values["note"] or None
    row = conn.execute(
        f"insert into wg.staff_norm(tenant_id, created_by, {', '.join(values)})"
        " values (nullif(nullif(current_setting('wg.tenant_id', true), '*'), '')::uuid, %s,"
        f" {', '.join(['%s'] * len(values))}) returning id",
        (user.username, *values.values()),
    ).fetchone()
    conn.commit()
    return row


@router.post("/norms/{norm_id}/approve")
def approve_norm(norm_id: UUID, body: Approval, user: User = Depends(require("hr.manage")),
                 conn=Depends(get_hr_conn)) -> dict:
    row = conn.execute(
        "update wg.staff_norm set approval_ref = %s, approved_by = %s, approved_at = now()"
        " where id = %s and approved_at is null returning id",
        (body.approval_ref, user.username, norm_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Draft norm not found")
    conn.commit()
    return row


@router.delete("/norms/{norm_id}")
def remove_norm(norm_id: UUID, _user: User = Depends(require("hr.manage")), conn=Depends(get_hr_conn)) -> dict:
    row = conn.execute("delete from wg.staff_norm where id = %s and approved_at is null returning id",
                       (norm_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Only draft norms can be removed")
    conn.commit()
    return row


# ---- pump station staffing estimate (task 144) -------------------------------------------------------


@router.get("/pump-estimate")
def pump_estimate(_user: User = Depends(require("hr.view")), conn=Depends(get_hr_conn)) -> dict:
    """Operational pump stations x the newest norm in force. An approved norm wins over a draft."""
    counts = {r["category"]: r["n"] for r in conn.execute(
        "select category, count(*)::int as n from wg.site_component"
        " where component_type = 'pump_station' and op_status = 'operational' group by category").fetchall()}
    rows = []
    for category in ("jjm", "legacy"):
        norm = conn.execute(
            "select staff::float8 as staff, per_qty::float8 as per_qty, benchmark_staff::float8 as benchmark,"
            " rounding, jurisdiction, approved_at is not null as approved from wg.staff_norm"
            " where component_type = 'pump_station' and category = %s and unit = 'asset'"
            " and effective_from <= current_date"
            " order by (approved_at is not null) desc, effective_from desc, created_at desc limit 1",
            (category,)).fetchone()
        count = counts.get(category, 0)
        raw = count / norm["per_qty"] * norm["staff"] if norm else None
        fte = raw
        if norm and norm["rounding"] == "up":
            fte = math.ceil(round(raw, 6))
        elif norm and norm["rounding"] == "nearest":
            fte = math.floor(raw + 0.5)
        benchmark = None
        if norm and norm["benchmark"] is not None:
            benchmark = count / norm["per_qty"] * norm["benchmark"]
        rows.append({"category": category, "count": count, "norm": norm, "raw": raw, "fte": fte,
                     "benchmark": benchmark})
    return {"rows": rows, "unknown": counts.get(None, 0)}


# ---- intake / headworks staffing (task 145) ----------------------------------------------------------


class Headworks(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    gravity: bool | None = None
    actual_staff: float | None = Field(default=None, ge=0, le=1000)
    override_reason: str | None = Field(default=None, max_length=300)


@router.get("/headworks-estimate")
def headworks_estimate(_user: User = Depends(require("hr.view")), conn=Depends(get_hr_conn)) -> dict:
    items = conn.execute(
        "select c.id, s.name as site_name, c.component_type, c.op_status, c.gravity,"
        " c.actual_staff::float8 as actual_staff, c.override_reason, c.co_located,"
        " coalesce(c.co_located and c.safety_ok and c.sharing_ref is not null and h.op_status = 'operational',"
        " false) as approved_share from wg.site_component c join wg.site s on s.id = c.site_id"
        " left join wg.site_component h on h.id = c.host_component_id"
        " where c.component_type in ('intake', 'headworks') order by s.name"
    ).fetchall()
    norm = conn.execute(
        "select staff::float8 as staff, per_qty::float8 as per_qty, jurisdiction,"
        " approved_at is not null as approved from wg.staff_norm"
        " where component_type = 'headworks' and category = 'all' and unit = 'asset'"
        " and effective_from <= current_date"
        " order by (approved_at is not null) desc, effective_from desc, created_at desc limit 1").fetchone()
    return {"items": items, "norm": norm}


@router.put("/components/{component_id}/headworks")
def save_headworks(component_id: UUID, body: Headworks, user: User = Depends(require("hr.manage")),
                   conn=Depends(get_hr_conn)) -> dict:
    reason = body.override_reason or None
    if body.actual_staff is not None and reason is None:
        raise HTTPException(422, "Give a reason for the actual staff figure")
    row = conn.execute(
        "update wg.site_component set gravity = %s, actual_staff = %s, override_reason = %s,"
        " updated_by = %s, updated_at = now()"
        " where id = %s and component_type in ('intake', 'headworks') returning id",
        (body.gravity, body.actual_staff, reason if body.actual_staff is not None else None,
         user.username, component_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Intake or headworks not found")
    conn.commit()
    return row


# ---- RSFP, SSFP, standalone OHT and GSR estimates (tasks 146-149) ------------------------------------

_ESTIMATE_TYPES = ("rsfp", "ssfp", "oht", "gsr")


@router.get("/type-estimates")
def type_estimates(_user: User = Depends(require("hr.view")), conn=Depends(get_hr_conn)) -> list[dict]:
    """Each type uses only its own norm. A co-located OHT or GSR adds no staff only when a host crew,
    a sharing order and safety cover are all recorded. Otherwise it is still counted."""
    result = []
    for kind in _ESTIMATE_TYPES:
        standalone_only = kind in ("oht", "gsr")
        found = conn.execute(
            "select c.category, c.co_located, coalesce(c.co_located and c.safety_ok and c.sharing_ref is not null"
            " and h.op_status = 'operational', false) as approved_share, count(*)::int as n"
            " from wg.site_component c left join wg.site_component h on h.id = c.host_component_id"
            " where c.component_type = %s and c.op_status = 'operational' group by 1, 2, 3",
            (kind,)).fetchall()
        used = [r for r in found if not (standalone_only and r["approved_share"])]
        rows = []
        for category in ("jjm", "legacy"):
            norm = conn.execute(
                "select staff::float8 as staff, per_qty::float8 as per_qty, rounding, jurisdiction,"
                " approved_at is not null as approved from wg.staff_norm"
                " where component_type = %s and category = %s and unit = 'asset' and effective_from <= current_date"
                " order by (approved_at is not null) desc, effective_from desc, created_at desc limit 1",
                (kind, category)).fetchone()
            count = sum(r["n"] for r in used if r["category"] == category)
            raw = count / norm["per_qty"] * norm["staff"] if norm else None
            fte = raw
            if norm and norm["rounding"] == "up":
                fte = math.ceil(round(raw, 6))
            elif norm and norm["rounding"] == "nearest":
                fte = math.floor(raw + 0.5)
            rows.append({"category": category, "count": count, "norm": norm, "raw": raw, "fte": fte})
        result.append({"type": kind, "rows": rows,
                       "unknown": sum(r["n"] for r in used if r["category"] is None),
                       "shared": sum(r["n"] for r in found) - sum(r["n"] for r in used),
                       "unapproved": sum(r["n"] for r in used if standalone_only and r["co_located"])})
    return result


# ---- co-located storage and shared crews (task 150) --------------------------------------------------


class Sharing(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    host_id: UUID | None = None
    sharing_ref: str | None = Field(default=None, max_length=100)
    safety_ok: bool = False


@router.get("/shared-crews")
def shared_crews(_user: User = Depends(require("hr.view")), conn=Depends(get_hr_conn)) -> dict:
    items = conn.execute(
        "select c.id, s.name as site_name, c.component_type, c.host_component_id as host_id, c.sharing_ref,"
        " c.safety_ok from wg.site_component c join wg.site s on s.id = c.site_id"
        " where c.co_located and c.component_type in ('oht', 'gsr', 'intake', 'headworks') order by s.name, c.component_type").fetchall()
    hosts = conn.execute(
        "select c.id, s.name as site_name, c.component_type from wg.site_component c"
        " join wg.site s on s.id = c.site_id where c.component_type in ('pump_station', 'rsfp', 'ssfp')"
        " and c.op_status = 'operational' order by s.name, c.component_type").fetchall()
    return {"items": items, "hosts": hosts}


@router.put("/components/{component_id}/sharing")
def save_sharing(component_id: UUID, body: Sharing, user: User = Depends(require("hr.manage")),
                 conn=Depends(get_hr_conn)) -> dict:
    if body.host_id is not None and conn.execute(
            "select 1 from wg.site_component where id = %s and component_type in ('pump_station', 'rsfp', 'ssfp')"
            " and op_status = 'operational'", (body.host_id,)).fetchone() is None:
        raise HTTPException(422, "Choose an operational pump station or filter plant as host")
    row = conn.execute(
        "update wg.site_component set host_component_id = %s, sharing_ref = %s, safety_ok = %s,"
        " updated_by = %s, updated_at = now()"
        " where id = %s and co_located and component_type in ('oht', 'gsr', 'intake', 'headworks') returning id",
        (body.host_id, body.sharing_ref or None, body.safety_ok, user.username, component_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Co-located storage or intake not found")
    conn.commit()
    return row


# ---- raw and gravity main staffing (task 151) --------------------------------------------------------


class Corridor(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=120)
    main_type: Literal["raw_main", "gravity_main", "rising_main", "distribution"]
    category: Literal["jjm", "legacy"] | None = None
    length_km: float = Field(gt=0, le=10000)
    overlap_km: float = Field(default=0, ge=0, le=10000)
    verified: bool = False
    difficulty: Literal["normal", "difficult"] = "normal"
    rate_staff: float | None = Field(default=None, gt=0, le=1000)
    rate_km: float | None = Field(default=None, gt=0, le=10000)
    rate_reason: str | None = Field(default=None, max_length=300)
    shared_with: str | None = Field(default=None, max_length=200)


@router.get("/main-estimate")
def main_estimate(_user: User = Depends(require("hr.view")), conn=Depends(get_hr_conn)) -> dict:
    """Each physical corridor is one row, so it is counted once. Only verified lengths are counted."""
    items = conn.execute(
        "select id, name, main_type, category, length_km::float8 as length_km, overlap_km::float8 as overlap_km,"
        " verified, difficulty, rate_staff::float8 as rate_staff, rate_km::float8 as rate_km, rate_reason,"
        " shared_with from wg.main_corridor order by main_type, name").fetchall()
    rows = []
    for main_type in ("raw_main", "gravity_main", "rising_main", "distribution"):
        for category in ("jjm", "legacy"):
            used = [i for i in items if i["verified"] and i["main_type"] == main_type and i["category"] == category]
            if not used:
                continue
            norm = conn.execute(
                "select staff::float8 as staff, per_qty::float8 as per_qty, rounding, jurisdiction,"
                " approved_at is not null as approved from wg.staff_norm"
                " where component_type = %s and category = %s and unit = 'km' and effective_from <= current_date"
                " order by (approved_at is not null) desc, effective_from desc, created_at desc limit 1",
                (main_type, category)).fetchone()
            km, raw, missing = 0.0, 0.0, 0
            for item in used:
                net = item["length_km"] - item["overlap_km"]
                km += net
                if item["rate_staff"] is not None:
                    raw += net / item["rate_km"] * item["rate_staff"]
                elif norm:
                    raw += net / norm["per_qty"] * norm["staff"]
                else:
                    missing += 1
            fte = raw
            if norm and norm["rounding"] == "up":
                fte = math.ceil(round(raw, 6))
            elif norm and norm["rounding"] == "nearest":
                fte = math.floor(raw + 0.5)
            rows.append({"main_type": main_type, "category": category, "km": km, "raw": raw, "fte": fte,
                         "missing": missing, "norm": norm})
    return {"items": items, "rows": rows,
            "unverified": sum(1 for i in items if not i["verified"]),
            "unknown": sum(1 for i in items if i["verified"] and i["category"] is None)}


@router.post("/main-corridors", status_code=201)
def add_corridor(body: Corridor, user: User = Depends(require("hr.manage")), conn=Depends(get_hr_conn)) -> dict:
    if body.overlap_km > body.length_km:
        raise HTTPException(422, "Overlap is more than the length")
    if (body.rate_staff is None) != (body.rate_km is None):
        raise HTTPException(422, "Give both staff and km for a special rate")
    if body.rate_staff is not None and not body.rate_reason:
        raise HTTPException(422, "Give a reason for the special rate")
    values = body.model_dump()
    values["rate_reason"] = values["rate_reason"] or None
    values["shared_with"] = values["shared_with"] or None
    try:
        row = conn.execute(
            f"insert into wg.main_corridor(tenant_id, created_by, {', '.join(values)})"
            " values (nullif(nullif(current_setting('wg.tenant_id', true), '*'), '')::uuid, %s,"
            f" {', '.join(['%s'] * len(values))}) returning id",
            (user.username, *values.values()),
        ).fetchone()
    except psycopg.errors.UniqueViolation as exc:
        conn.rollback()
        raise HTTPException(409, "This corridor is already entered. Add the other scheme in 'Shared with'") from exc
    conn.commit()
    return row


@router.delete("/main-corridors/{corridor_id}")
def remove_corridor(corridor_id: UUID, _user: User = Depends(require("hr.manage")),
                    conn=Depends(get_hr_conn)) -> dict:
    row = conn.execute("delete from wg.main_corridor where id = %s returning id", (corridor_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Corridor not found")
    conn.commit()
    return row


# ---- shared infrastructure allocation (task 154) -----------------------------------------------------


class AssetShare(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: Literal["component", "corridor"]
    asset_id: UUID
    scheme: str = Field(min_length=2, max_length=120)
    share_pct: float = Field(gt=0, le=100)
    is_host: bool = False
    rationale: str = Field(min_length=3, max_length=300)
    duties: str = Field(min_length=3, max_length=300)


def _asset_fte(conn, kind: str, category, unit: str, qty: float, rate_staff=None, rate_km=None):
    """FTE of one physical asset from the newest norm. An approved norm wins over a draft."""
    norm = conn.execute(
        "select staff::float8 as staff, per_qty::float8 as per_qty, rounding from wg.staff_norm"
        " where component_type = %s and category = %s and unit = %s and effective_from <= current_date"
        " order by (approved_at is not null) desc, effective_from desc, created_at desc limit 1",
        (kind, category, unit)).fetchone()
    if rate_staff is not None:
        raw = qty / rate_km * rate_staff
    elif norm:
        raw = qty / norm["per_qty"] * norm["staff"]
    else:
        return None
    if norm and norm["rounding"] == "up":
        return math.ceil(round(raw, 6))
    if norm and norm["rounding"] == "nearest":
        return math.floor(raw + 0.5)
    return raw


@router.get("/shared-assets")
def shared_assets(_user: User = Depends(require("hr.view")), conn=Depends(get_hr_conn)) -> dict:
    assets = []
    for c in conn.execute(
            "select c.id, s.name as site_name, c.component_type, c.category from wg.site_component c"
            " join wg.site s on s.id = c.site_id where c.op_status = 'operational'"
            " and c.component_type in ('pump_station', 'rsfp', 'ssfp', 'oht', 'gsr')"
            " and not coalesce(c.co_located and c.safety_ok and c.sharing_ref is not null"
            " and c.host_component_id is not null, false) order by s.name, c.component_type").fetchall():
        assets.append({"kind": "component", "id": c["id"], "name": c["site_name"], "type": c["component_type"],
                       "fte": _asset_fte(conn, c["component_type"], c["category"], "asset", 1)})
    for m in conn.execute(
            "select id, name, main_type, category, (length_km - overlap_km)::float8 as km,"
            " rate_staff::float8 as rate_staff, rate_km::float8 as rate_km from wg.main_corridor"
            " where verified order by name").fetchall():
        assets.append({"kind": "corridor", "id": m["id"], "name": m["name"], "type": m["main_type"],
                       "fte": _asset_fte(conn, m["main_type"], m["category"], "km", m["km"],
                                         m["rate_staff"], m["rate_km"])})
    shares = conn.execute(
        "select id, coalesce(component_id, corridor_id) as asset_id, scheme, share_pct::float8 as share_pct,"
        " is_host, rationale, duties from wg.asset_share order by is_host desc, scheme").fetchall()
    return {"assets": assets, "shares": shares}


@router.post("/asset-shares", status_code=201)
def add_share(body: AssetShare, user: User = Depends(require("hr.manage")), conn=Depends(get_hr_conn)) -> dict:
    column, table = (("component_id", "wg.site_component") if body.kind == "component"
                     else ("corridor_id", "wg.main_corridor"))
    # One at a time per asset, so two requests cannot together pass 100%.
    conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (str(body.asset_id),))
    if conn.execute(f"select 1 from {table} where id = %s", (body.asset_id,)).fetchone() is None:
        raise HTTPException(404, "Asset not found")
    used = conn.execute(f"select coalesce(sum(share_pct), 0)::float8 as used from wg.asset_share"
                        f" where {column} = %s", (body.asset_id,)).fetchone()["used"]
    if used + body.share_pct > 100.001:
        raise HTTPException(409, f"Total share would be more than 100%. Already used: {used}%")
    try:
        row = conn.execute(
            f"insert into wg.asset_share(tenant_id, {column}, scheme, share_pct, is_host, rationale, duties,"
            " created_by) values (nullif(nullif(current_setting('wg.tenant_id', true), '*'), '')::uuid,"
            " %s, %s, %s, %s, %s, %s, %s) returning id",
            (body.asset_id, body.scheme, body.share_pct, body.is_host, body.rationale, body.duties,
             user.username)).fetchone()
    except psycopg.errors.UniqueViolation as exc:
        conn.rollback()
        raise HTTPException(409, "This scheme is already added, or the asset already has a host scheme") from exc
    conn.commit()
    return row


@router.delete("/asset-shares/{share_id}")
def remove_share(share_id: UUID, _user: User = Depends(require("hr.manage")), conn=Depends(get_hr_conn)) -> dict:
    row = conn.execute("delete from wg.asset_share where id = %s returning id", (share_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Share not found")
    conn.commit()
    return row


# ---- staffing discrepancies and overrides (task 155) -------------------------------------------------

_FIGURE_TYPES = ("pump_station", "headworks", "rsfp", "ssfp", "oht", "gsr", "raw_main", "gravity_main",
                 "rising_main", "distribution")


class Figure(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    component_type: Literal["pump_station", "headworks", "rsfp", "ssfp", "oht", "gsr", "raw_main",
                            "gravity_main", "rising_main", "distribution"]
    category: Literal["jjm", "legacy", "all"]
    annex_total: float | None = Field(default=None, ge=0, le=100000)
    approved_actual: float | None = Field(default=None, ge=0, le=100000)
    source: str = Field(min_length=3, max_length=200)
    selected: Literal["calculated", "annex", "actual"] | None = None
    justification: str | None = Field(default=None, max_length=300)


def _calculated(user, conn) -> dict:
    """The figures the other boxes already show. Nothing is changed here."""
    out = {("pump_station", r["category"]): r["fte"] for r in pump_estimate(user, conn)["rows"]}
    for group in type_estimates(user, conn):
        out.update({(group["type"], r["category"]): r["fte"] for r in group["rows"]})
    for r in main_estimate(user, conn)["rows"]:
        out[(r["main_type"], r["category"])] = None if r["missing"] else r["fte"]
    return out


@router.get("/staff-figures")
def staff_figures(user: User = Depends(require("hr.view")), conn=Depends(get_hr_conn)) -> list[dict]:
    calc = _calculated(user, conn)
    saved = {(r["component_type"], r["category"]): r for r in conn.execute(
        "select component_type, category, annex_total::float8 as annex_total,"
        " approved_actual::float8 as approved_actual, source, selected,"
        " selected_value::float8 as selected_value, justification from wg.staff_figure").fetchall()}
    keys = [(t, c) for t in _FIGURE_TYPES for c in (("all",) if t == "headworks" else ("jjm", "legacy"))]
    return [{"component_type": t, "category": c, "calculated": calc.get((t, c)), "saved": saved.get((t, c))}
            for t, c in keys]


@router.put("/staff-figures")
def save_figure(body: Figure, user: User = Depends(require("hr.manage")), conn=Depends(get_hr_conn)) -> dict:
    if (body.category == "all") != (body.component_type == "headworks"):
        raise HTTPException(422, "No split is only for headworks")
    value = None
    if body.selected is not None:
        if not body.justification:
            raise HTTPException(422, "Engineer justification is needed")
        value = {"annex": body.annex_total, "actual": body.approved_actual,
                 "calculated": _calculated(user, conn).get((body.component_type, body.category))}[body.selected]
        if value is None:
            raise HTTPException(422, "The selected figure is empty")
    row = conn.execute(
        "insert into wg.staff_figure(tenant_id, component_type, category, annex_total, approved_actual, source,"
        " selected, selected_value, justification, updated_by)"
        " values (nullif(nullif(current_setting('wg.tenant_id', true), '*'), '')::uuid,"
        " %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " on conflict (tenant_id, component_type, category) do update set annex_total = excluded.annex_total,"
        " approved_actual = excluded.approved_actual, source = excluded.source, selected = excluded.selected,"
        " selected_value = excluded.selected_value, justification = excluded.justification,"
        " updated_by = excluded.updated_by, updated_at = now() returning id",
        (body.component_type, body.category, body.annex_total, body.approved_actual, body.source,
         body.selected, value, body.justification or None, user.username)).fetchone()
    conn.commit()
    return row


# ---- availability and deployment register (task 156) -------------------------------------------------


class RegisterDetails(BaseModel):
    skill_level: Literal["highly_skilled", "skilled", "semi_skilled"] | None = None
    retire_on: date | None = None


class Leave(BaseModel):
    from_date: date
    to_date: date


class Shift(BaseModel):
    shift: Literal["general", "morning", "evening", "night"] | None = None


class Vacancy(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    site_code: str = Field(min_length=1, max_length=60)
    designation: str = Field(min_length=2, max_length=80)
    skill_level: Literal["highly_skilled", "skilled", "semi_skilled"] | None = None
    posts: int = Field(ge=1, le=1000)


def _done(conn, row, missing: str) -> dict:
    if row is None:
        raise HTTPException(404, missing)
    conn.commit()
    return row


@router.get("/deployment")
def deployment(_user: User = Depends(require("hr.view")), conn=Depends(get_hr_conn)) -> dict:
    """One row per person, so nobody is counted twice. Leave, retired and left staff add no FTE."""
    people = conn.execute(
        "select e.id, e.employee_code, e.full_name, e.employment_type, e.status, e.skill_level, e.retire_on,"
        " (e.status = 'long_leave' or exists (select 1 from wg.employee_leave l where l.employee_id = e.id"
        " and current_date between l.from_date and l.to_date)) as on_leave,"
        " coalesce(e.retire_on <= current_date, false) as past_retirement,"
        " coalesce(e.retire_on between current_date + 1 and current_date + 365, false) as retiring_soon"
        " from wg.employee e where e.status in ('active', 'long_leave') order by e.full_name").fetchall()
    postings = conn.execute(
        "select p.id, p.employee_id, s.name as site_name, p.fte::float8 as fte, p.shift"
        " from wg.employee_posting p join wg.site s on s.id = p.site_id"
        " where p.from_date <= current_date and (p.to_date is null or p.to_date >= current_date)"
        " order by s.name").fetchall()
    leaves = conn.execute("select id, employee_id, from_date, to_date from wg.employee_leave"
                          " where to_date >= current_date order by from_date").fetchall()
    vacancies = conn.execute(
        "select v.id, s.name as site_name, v.designation, v.skill_level, v.posts from wg.vacancy v"
        " join wg.site s on s.id = v.site_id order by s.name, v.designation").fetchall()
    for person in people:
        person["postings"] = [p for p in postings if p["employee_id"] == person["id"]]
        person["leaves"] = [l for l in leaves if l["employee_id"] == person["id"]]
        available = not (person["on_leave"] or person["past_retirement"])
        person["deployed_fte"] = sum(p["fte"] for p in person["postings"]) if available else 0
    summary = {
        "employees": len(people),
        "on_leave": sum(1 for p in people if p["on_leave"]),
        "past_retirement": sum(1 for p in people if p["past_retirement"]),
        "retiring_soon": sum(1 for p in people if p["retiring_soon"]),
        "deployed_fte": round(sum(p["deployed_fte"] for p in people), 2),
        "not_posted": sum(1 for p in people if not p["postings"]),
        "vacant_posts": sum(v["posts"] for v in vacancies),
    }
    return {"people": people, "vacancies": vacancies, "summary": summary}


@router.put("/employees/{employee_id}/register")
def save_register(employee_id: UUID, body: RegisterDetails, _user: User = Depends(require("hr.manage")),
                  conn=Depends(get_hr_conn)) -> dict:
    return _done(conn, conn.execute(
        "update wg.employee set skill_level = %s, retire_on = %s, updated_at = now() where id = %s returning id",
        (body.skill_level, body.retire_on, employee_id)).fetchone(), "Employee not found")


@router.post("/employees/{employee_id}/leave", status_code=201)
def add_leave(employee_id: UUID, body: Leave, user: User = Depends(require("hr.manage")),
              conn=Depends(get_hr_conn)) -> dict:
    if body.to_date < body.from_date:
        raise HTTPException(422, "Leave ends before it starts")
    if conn.execute("select 1 from wg.employee where id = %s for update", (employee_id,)).fetchone() is None:
        raise HTTPException(404, "Employee not found")
    if conn.execute("select 1 from wg.employee_leave where employee_id = %s and from_date <= %s and to_date >= %s",
                    (employee_id, body.to_date, body.from_date)).fetchone():
        raise HTTPException(409, "Leave is already entered for some of these days")
    return _done(conn, conn.execute(
        "insert into wg.employee_leave(employee_id, from_date, to_date, created_by)"
        " values (%s, %s, %s, %s) returning id",
        (employee_id, body.from_date, body.to_date, user.username)).fetchone(), "Employee not found")


@router.delete("/leave/{leave_id}")
def remove_leave(leave_id: UUID, _user: User = Depends(require("hr.manage")), conn=Depends(get_hr_conn)) -> dict:
    return _done(conn, conn.execute("delete from wg.employee_leave where id = %s returning id",
                                    (leave_id,)).fetchone(), "Leave not found")


@router.put("/postings/{posting_id}/shift")
def save_shift(posting_id: UUID, body: Shift, _user: User = Depends(require("hr.manage")),
               conn=Depends(get_hr_conn)) -> dict:
    return _done(conn, conn.execute("update wg.employee_posting set shift = %s where id = %s returning id",
                                    (body.shift, posting_id)).fetchone(), "Posting not found")


@router.post("/vacancies", status_code=201)
def save_vacancy(body: Vacancy, user: User = Depends(require("hr.manage")), conn=Depends(get_hr_conn)) -> dict:
    site = conn.execute("select id from wg.site where code = %s", (body.site_code,)).fetchone()
    if site is None:
        raise HTTPException(404, "Site not found")
    try:
        row = conn.execute(
            "insert into wg.vacancy(site_id, designation, skill_level, posts, created_by)"
            " values (%s, %s, %s, %s, %s) returning id",
            (site["id"], body.designation, body.skill_level, body.posts, user.username)).fetchone()
    except psycopg.errors.UniqueViolation as exc:
        conn.rollback()
        raise HTTPException(409, "This vacancy is already entered. Remove it first to change it") from exc
    return _done(conn, row, "Site not found")


@router.delete("/vacancies/{vacancy_id}")
def remove_vacancy(vacancy_id: UUID, _user: User = Depends(require("hr.manage")),
                   conn=Depends(get_hr_conn)) -> dict:
    return _done(conn, conn.execute("delete from wg.vacancy where id = %s returning id",
                                    (vacancy_id,)).fetchone(), "Vacancy not found")


# ---- gross deficit, surplus and net gap (task 157) ---------------------------------------------------


class DivisionFigure(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    division: str = Field(min_length=2, max_length=120)
    required: float = Field(ge=0, le=1000000)
    available: float = Field(ge=0, le=1000000)
    source: str = Field(min_length=3, max_length=200)


@router.get("/staff-gap")
def staff_gap(user: User = Depends(require("hr.view")), conn=Depends(get_hr_conn)) -> dict:
    """Surplus in one division never reduces another division's deficit in the gross figures."""
    rows = conn.execute(
        "select id, division, required::float8 as required, available::float8 as available, source"
        " from wg.division_gap order by lower(division)").fetchall()
    for r in rows:
        r["deficit"] = round(max(r["required"] - r["available"], 0), 2)
        r["surplus"] = round(max(r["available"] - r["required"], 0), 2)
    totals = {k: round(sum(r[k] for r in rows), 2) for k in ("required", "available", "deficit", "surplus")}
    totals["net"] = round(totals["required"] - totals["available"], 2)
    calculated = sum(v or 0 for v in _calculated(user, conn).values())
    live = {"required": round(calculated, 2), "available": deployment(user, conn)["summary"]["deployed_fte"]}
    return {"rows": rows, "totals": totals, "live": live}


@router.put("/staff-gap")
def save_division(body: DivisionFigure, user: User = Depends(require("hr.manage")),
                  conn=Depends(get_hr_conn)) -> dict:
    return _done(conn, conn.execute(
        "insert into wg.division_gap(tenant_id, division, required, available, source, updated_by)"
        " values (nullif(nullif(current_setting('wg.tenant_id', true), '*'), '')::uuid, %s, %s, %s, %s, %s)"
        " on conflict (tenant_id, lower(division)) do update set required = excluded.required,"
        " available = excluded.available, source = excluded.source, updated_by = excluded.updated_by,"
        " updated_at = now() returning id",
        (body.division, body.required, body.available, body.source, user.username)).fetchone(), "Not saved")


@router.delete("/staff-gap/{gap_id}")
def remove_division(gap_id: UUID, _user: User = Depends(require("hr.manage")), conn=Depends(get_hr_conn)) -> dict:
    return _done(conn, conn.execute("delete from wg.division_gap where id = %s returning id",
                                    (gap_id,)).fetchone(), "Division not found")
