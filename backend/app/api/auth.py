from uuid import UUID

import logging
from html import escape

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..config import get_settings
from ..services import mailer
from ..services.auth import RESET_MINUTES, AuthError, AuthRepo, User
from .deps import active_user, bearer_token, current_user, get_auth_repo, require

router = APIRouter(prefix="/api/v1", tags=["auth"])

Username = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9._-]+$")


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


class NewUser(BaseModel):
    username: str = Username
    full_name: str = Field(min_length=2, max_length=80)
    role: str = Field(pattern="^[a-z_]+$")
    password: str = Field(min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=20)


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=80)
    role: str | None = Field(default=None, pattern="^[a-z_]+$")
    active: bool | None = None
    email: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=20)
    password: str | None = Field(default=None, min_length=1, max_length=200)


@router.post("/auth/login")
def login(body: Login, request: Request, repo: AuthRepo = Depends(get_auth_repo)) -> dict:
    try:
        token, user = repo.login(body.username, body.password, request.headers.get("user-agent"))
    except AuthError as exc:
        raise HTTPException(401, str(exc)) from exc
    return {"token": token, "user": user.public()}


class Forgot(BaseModel):
    login: str = Field(min_length=3, max_length=120, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")  # e-mail address


class Reset(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


FORGOT_REPLY = ("If an account uses this e-mail address, a reset link has been sent to it. "
                "The link works once, for 30 minutes. No e-mail? Ask your administrator.")


def _send_reset(to: str, name: str, link: str) -> None:
    text = (f"Hello {name},\n\nSomeone asked to reset your WaterGrid 360 password. Open this link within "
            f"{RESET_MINUTES} minutes to choose a new one:\n\n{link}\n\nIf you did not ask, ignore this e-mail; "
            "your password stays the same.\n\nWaterGrid 360 · JC Nagi Reddy RWS Scheme")
    html = (f"<p>Hello {escape(name)},</p><p>Someone asked to reset your <b>WaterGrid 360</b> password. "
            f"This link works once, for {RESET_MINUTES} minutes:</p>"
            f'<p><a href="{escape(link)}" style="background:#0F2A44;color:#fff;padding:10px 18px;border-radius:6px;'
            f'text-decoration:none;display:inline-block">Choose a new password</a></p>'
            "<p style=\"color:#64748b;font-size:13px\">If you did not ask, ignore this e-mail; your password stays the same.</p>")
    try:
        mailer.send(to, "Reset your WaterGrid 360 password", text, html)
    except Exception as exc:  # never surfaces to the visitor; logged for the administrator
        logging.getLogger("watergrid.mail").error("Reset e-mail failed: %s", exc.__class__.__name__)


@router.get("/auth/forgot")
def forgot_available() -> dict:
    return {"email_enabled": mailer.configured()}


@router.post("/auth/forgot")
def forgot(body: Forgot, request: Request, tasks: BackgroundTasks, repo: AuthRepo = Depends(get_auth_repo)) -> dict:
    """Send a reset link. The answer is the same whether or not the account exists (no account guessing)."""
    if not mailer.configured():
        raise HTTPException(503, "Password reset by e-mail is not set up. Ask your administrator to reset it.")
    made = repo.start_reset(body.login, request.client.host if request.client else None)
    if made:
        token, email, name = made
        link = f"{get_settings().app_url.rstrip('/')}/reset-password?token={token}"
        tasks.add_task(_send_reset, email, name, link)  # sent after the reply, so timing does not reveal accounts
    return {"message": FORGOT_REPLY}


@router.post("/auth/reset", status_code=204)
def reset(body: Reset, repo: AuthRepo = Depends(get_auth_repo)) -> None:
    try:
        repo.reset_password(body.token, body.new_password)
    except AuthError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/auth/me")
def me(user: User = Depends(current_user)) -> dict:
    return user.public()

@router.get("/auth/profile")
def profile(user: User = Depends(current_user), repo: AuthRepo = Depends(get_auth_repo)) -> dict:
    row = repo.conn.execute("select email, phone from wg.app_user where username = %s",
                            (user.username,)).fetchone()
    return {**user.public(), "email": row["email"], "phone": row["phone"]}

class ProfileChange(BaseModel):
    phone: str = Field(max_length=20, pattern=r"^[0-9+ \-]*$")


@router.put("/auth/profile")
def update_profile(body: ProfileChange, user: User = Depends(current_user),
                   repo: AuthRepo = Depends(get_auth_repo)) -> dict:
    with repo.conn.transaction():
        repo.conn.execute("update wg.app_user set phone = %s, updated_at = now() where username = %s",
                          (body.phone.strip() or None, user.username))
        repo.audit(user.username, "profile_updated", user.id)
    return profile(user, repo)

@router.post("/auth/logout", status_code=204)
def logout(token: str = Depends(bearer_token), user: User = Depends(current_user),
           repo: AuthRepo = Depends(get_auth_repo)) -> None:
    repo.logout(token, user)


@router.post("/auth/password", status_code=204)
def change_password(body: PasswordChange, token: str = Depends(bearer_token), user: User = Depends(current_user),
                    repo: AuthRepo = Depends(get_auth_repo)) -> None:
    try:
        repo.change_password(user, body.current_password, body.new_password, token)
    except AuthError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/users/directory")
def directory(_: User = Depends(active_user), repo: AuthRepo = Depends(get_auth_repo)) -> list[dict]:
    return repo.directory()


@router.get("/roles")
def roles(_: User = Depends(active_user), repo: AuthRepo = Depends(get_auth_repo)) -> list[dict]:
    return repo.roles()


@router.get("/users")
def list_users(_: User = Depends(require("users.manage")), repo: AuthRepo = Depends(get_auth_repo)) -> list[dict]:
    return repo.list_users()


@router.post("/users", status_code=201)
def create_user(body: NewUser, admin: User = Depends(require("users.manage")),
                repo: AuthRepo = Depends(get_auth_repo)) -> dict:
    try:
        return repo.create_user(**body.model_dump(), actor=admin.username)
    except AuthError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.patch("/users/{user_id}")
def update_user(user_id: UUID, body: UserUpdate, admin: User = Depends(require("users.manage")),
                repo: AuthRepo = Depends(get_auth_repo)) -> dict:
    try:
        row = repo.update_user(str(user_id), admin, **body.model_dump())
    except AuthError as exc:
        raise HTTPException(409, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "User not found")
    return row
