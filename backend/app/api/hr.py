"""Task 133, employee master. HR records are personal data: every route needs an hr permission."""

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


@router.get("/components")
def list_components(_user: User = Depends(require("hr.view")), conn=Depends(get_hr_conn)) -> list[dict]:
    return conn.execute(
        "select c.id, s.code as site_code, s.name as site_name, c.component_type, c.skill_level,"
        " c.village_position, c.co_located, c.op_status"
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
        " op_status, updated_by) values (%s, %s, %s, %s, %s, %s, %s)"
        " on conflict (site_id, component_type) do update set skill_level = excluded.skill_level,"
        " village_position = excluded.village_position, co_located = excluded.co_located,"
        " op_status = excluded.op_status, updated_by = excluded.updated_by, updated_at = now() returning id",
        (site["id"], body.component_type, body.skill_level, body.village_position, body.co_located,
         body.op_status, user.username),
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
