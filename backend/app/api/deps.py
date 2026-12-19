from collections.abc import Iterator

from fastapi import Depends, HTTPException, Request

from ..db import DatabaseNotConfigured, get_pool
from ..services.auth import AuthRepo, User
from ..services.registry_repo import RegistryRepo
from ..services.telemetry_repo import TelemetryRepo


def _conn():
    try:
        pool = get_pool()
    except DatabaseNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return pool.connection()


def get_registry_repo() -> Iterator[RegistryRepo]:
    with _conn() as conn:
        yield RegistryRepo(conn)


def get_telemetry_repo() -> Iterator[TelemetryRepo]:
    with _conn() as conn:
        yield TelemetryRepo(conn)


def get_quality_repo():
    from ..services.quality_repo import QualityRepo

    with _conn() as conn:
        yield QualityRepo(conn)


def get_incident_repo():
    from ..services.incident_repo import IncidentRepo

    with _conn() as conn:
        yield IncidentRepo(conn)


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


def get_analytics_repo():
    from ..services.analytics import AnalyticsRepo

    with _conn() as conn:
        yield AnalyticsRepo(conn)


def get_alert_repo():
    from ..services.alerts import AlertRepo

    with _conn() as conn:
        yield AlertRepo(conn)


def get_certificate_repo():
    from ..services.certificate_repo import CertificateRepo

    with _conn() as conn:
        yield CertificateRepo(conn)
