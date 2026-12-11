from collections.abc import Iterator

from fastapi import HTTPException

from ..db import DatabaseNotConfigured, get_pool
from ..services.registry_repo import RegistryRepo


def get_registry_repo() -> Iterator[RegistryRepo]:
    try:
        pool = get_pool()
    except DatabaseNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    with pool.connection() as conn:
        yield RegistryRepo(conn)
