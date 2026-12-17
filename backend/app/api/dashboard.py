"""Register 142: each signed-in user's saved dashboards. Stored per user in wg.user_dashboard."""
from fastapi import APIRouter, Depends
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from ..services.alerts import AlertRepo
from ..services.auth import User
from .deps import active_user, get_alert_repo

router = APIRouter(prefix="/api/v1", tags=["dashboard"])


class Board(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    tiles: list[str] = Field(max_length=100)


class Boards(BaseModel):
    boards: list[Board] = Field(min_length=1, max_length=20)


@router.get("/my-dashboard")
def get_dashboard(user: User = Depends(active_user), repo: AlertRepo = Depends(get_alert_repo)) -> dict:
    row = repo.conn.execute("select boards from wg.user_dashboard where username = %s", (user.username,)).fetchone()
    return {"boards": row["boards"] if row else None}


@router.put("/my-dashboard")
def save_dashboard(body: Boards, user: User = Depends(active_user), repo: AlertRepo = Depends(get_alert_repo)) -> dict:
    boards = [b.model_dump() for b in body.boards]
    with repo.conn.transaction():
        repo.conn.execute(
            "insert into wg.user_dashboard(username, boards) values (%s, %s) "
            "on conflict (username) do update set boards = excluded.boards, updated_at = now()",
            (user.username, Jsonb(boards)))
    return {"boards": boards}