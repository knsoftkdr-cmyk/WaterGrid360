from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Depends, HTTPException, Request

from ..config import get_settings
from ..db import DatabaseNotConfigured, get_pool
from ..services.auth import AuthRepo, User, token_hash
from ..services.registry_repo import RegistryRepo
from ..services.telemetry_repo import TelemetryRepo


def _conn():
    """A connection with full access: only for sign-in and system pages. Data pages use tenant_conn."""
    try:
        pool = get_pool()
    except DatabaseNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return pool.connection()


# Task 86, multi-tenant isolation. The user's tenant comes straight from their sign-in token, so it does not depend on
# which FastAPI dependency runs first. '*' = state-level user (every tenant); 'none' = no valid sign-in (sees nothing).
# The role switch is committed so a later rollback in the request cannot undo it; db.reset_session undoes it on return.
_SCOPE_SQL = (
    "select set_config('wg.tenant_id', coalesce((select coalesce(u.tenant_id::text, '*') from wg.app_session s "
    "join wg.app_user u on u.id = s.user_id where s.token_hash = %s and s.revoked_at is null "
    "and s.expires_at > now() and u.active), 'none'), false), set_config('role', 'wg_tenant_app', false)")


def _token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else ""


@contextmanager
def tenant_conn(request: Request):
    """A connection that sees only the signed-in user's tenant (row-level security, migration 0023)."""
    with _conn() as conn:
        if get_settings().tenant_isolation:
            token = _token(request)
            conn.execute(_SCOPE_SQL, (token_hash(token) if token else "",))
            conn.commit()
        yield conn


def get_registry_repo(request: Request) -> Iterator[RegistryRepo]:
    with tenant_conn(request) as conn:
        yield RegistryRepo(conn)


def get_telemetry_repo(request: Request) -> Iterator[TelemetryRepo]:
    with tenant_conn(request) as conn:
        yield TelemetryRepo(conn)


def get_quality_repo(request: Request):
    from ..services.quality_repo import QualityRepo

    with tenant_conn(request) as conn:
        yield QualityRepo(conn)


def get_complaint_service(request: Request):
    from ..services.complaints import ComplaintService

    with tenant_conn(request) as conn:
        yield ComplaintService(conn)


def public_conn():
    """Full-access connection for the public complaint API. It only ever reads one complaint, after the citizen
    has proved the mobile number; see api/public.py."""
    with _conn() as conn:
        yield conn


def get_sla_repo(request: Request):
    from ..services.sla import SlaRepo

    with tenant_conn(request) as conn:
        yield SlaRepo(conn)


def get_maintenance_repo(request: Request):
    from ..services.maintenance import MaintenanceRepo

    with tenant_conn(request) as conn:
        yield MaintenanceRepo(conn)


def get_incident_repo(request: Request):
    from ..services.incident_repo import IncidentRepo

    with tenant_conn(request) as conn:
        yield IncidentRepo(conn)


def get_location_repo(request: Request):
    from ..services.location_verification import LocationRepo

    with tenant_conn(request) as conn:
        yield LocationRepo(conn)


# ---- login -----------------------------------------------------------------------------------------


def get_auth_repo() -> Iterator[AuthRepo]:
    with _conn() as conn:
        yield AuthRepo(conn)


def bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(401, "Please sign in", headers={"WWW-Authenticate": "Bearer"})
    return header[7:].strip()


def current_user(token: str = Depends(bearer_token)) -> User:
    # Borrow a connection only for the lookup and give it back at once: a yield-dependency would hold it for the
    # whole request, so with the data repo's own connection every request needed two and a busy page deadlocked the pool.
    with _conn() as conn:
        user = AuthRepo(conn).user_for_token(token)
    if user is None:
        raise HTTPException(401, "Your session has ended. Please sign in again", headers={"WWW-Authenticate": "Bearer"})
    return user


def active_user(user: User = Depends(current_user)) -> User:
    """A signed-in user who has no pending forced password change."""
    if user.must_change_password:
        raise HTTPException(403, "Change your password before continuing")
    return user


def require(permission: str):
    def check(user: User = Depends(active_user)) -> User:
        if not user.can(permission):
            raise HTTPException(403, f"Your role ({user.role_name}) cannot do this")
        return user

    return check


def get_analytics_repo(request: Request):
    from ..services.analytics import AnalyticsRepo

    with tenant_conn(request) as conn:
        yield AnalyticsRepo(conn)


def get_alert_repo(request: Request):
    from ..services.alerts import AlertRepo

    with tenant_conn(request) as conn:
        yield AlertRepo(conn)


def get_certificate_repo(request: Request):
    from ..services.certificate_repo import CertificateRepo

    with tenant_conn(request) as conn:
        yield CertificateRepo(conn)


def get_source_repo(request: Request):
    from ..services.source_risk import SourceRepo

    with tenant_conn(request) as conn:
        yield SourceRepo(conn)


def get_spatial_risk_repo(request: Request):
    from ..services.spatial_risk import SpatialRiskRepo

    with tenant_conn(request) as conn:
        yield SpatialRiskRepo(conn, get_settings().data_mode)


def get_device_verification_repo(request: Request):
    from ..services.device_verification import DeviceVerificationRepo

    with tenant_conn(request) as conn:
        yield DeviceVerificationRepo(conn)


def get_verification_progress_repo(request: Request):
    from ..services.verification_progress import VerificationProgressRepo

    with tenant_conn(request) as conn:
        yield VerificationProgressRepo(conn)
