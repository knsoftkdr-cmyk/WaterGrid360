from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..services.auth import AuthError, AuthRepo, User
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


@router.get("/auth/me")
def me(user: User = Depends(current_user)) -> dict:
    return user.public()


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
