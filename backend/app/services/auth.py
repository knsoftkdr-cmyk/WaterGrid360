"""Local login: scrypt password hashes, opaque session tokens, roles and permissions from the database."""

import hashlib
import hmac
import secrets
from dataclasses import dataclass, field

from psycopg.types.json import Jsonb

SESSION_HOURS = 12
MAX_FAILED = 5
LOCK_MINUTES = 15
MIN_PASSWORD = 8
RESET_MINUTES = 30
RESET_PER_HOUR = 3
_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(bytes.fromhex(dk)))
        return hmac.compare_digest(got.hex(), dk)
    except ValueError:
        return False


def password_problem(password: str) -> str | None:
    if len(password) < MIN_PASSWORD:
        return f"Password must be at least {MIN_PASSWORD} characters"
    if password.isalpha() or password.isdigit():
        return "Password must mix letters with numbers or symbols"
    return None


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class User:
    id: str
    username: str
    full_name: str
    role: str
    role_name: str = ""
    must_change_password: bool = False
    permissions: set[str] = field(default_factory=set)

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def public(self) -> dict:
        return {"id": self.id, "username": self.username, "full_name": self.full_name, "role": self.role,
                "role_name": self.role_name, "must_change_password": self.must_change_password,
                "permissions": sorted(self.permissions)}


class AuthError(Exception):
    pass


_USER_SQL = """
select u.id::text, u.username, u.full_name, u.role, r.name as role_name, u.must_change_password,
       coalesce(array_agg(p.permission) filter (where p.permission is not null), '{}') as permissions
from wg.app_user u join wg.app_role r on r.code = u.role
left join wg.role_permission p on p.role = u.role
"""


def _user(row) -> User:
    return User(row["id"], row["username"], row["full_name"], row["role"], row["role_name"],
                row["must_change_password"], set(row["permissions"]))


class AuthRepo:
    def __init__(self, conn):
        self.conn = conn

    def audit(self, actor: str, action: str, entity_id: str | None, detail: dict | None = None) -> None:
        self.conn.execute(
            "insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s, %s, 'user', %s, %s)",
            (actor, action, entity_id, Jsonb(detail or {})))

    # ---- sessions -------------------------------------------------------------------------------
    def login(self, username: str, password: str, user_agent: str | None) -> tuple[str, User]:
        name = username.strip().lower()
        error = None
        with self.conn.transaction():  # committed even when the login fails, so failed attempts are counted
            row = self.conn.execute(
                "select id, password_hash, active, locked_until > now() as locked from wg.app_user "
                "where lower(username) = %s or lower(email) = %s for update", (name, name)).fetchone()
            if row is None or not row["active"]:
                self.audit(name or "?", "login_failed", None, {"reason": "unknown or disabled"})
                error = "Wrong username or password"
            elif row["locked"]:
                self.audit(name, "login_failed", str(row["id"]), {"reason": "locked"})
                error = f"Too many wrong attempts. Try again in {LOCK_MINUTES} minutes"
            elif not verify_password(password, row["password_hash"]):
                self.conn.execute(
                    "update wg.app_user set failed_logins = failed_logins + 1, "
                    "locked_until = case when failed_logins + 1 >= %s then now() + make_interval(mins => %s) end "
                    "where id = %s", (MAX_FAILED, LOCK_MINUTES, row["id"]))
                self.audit(name, "login_failed", str(row["id"]), {"reason": "password"})
                error = "Wrong username or password"
            else:
                token = secrets.token_urlsafe(32)
                self.conn.execute(
                    "insert into wg.app_session(token_hash, user_id, expires_at, user_agent) "
                    "values (%s, %s, now() + make_interval(hours => %s), %s)",
                    (token_hash(token), row["id"], SESSION_HOURS, (user_agent or "")[:300]))
                self.conn.execute(
                    "update wg.app_user set failed_logins = 0, locked_until = null, last_login_at = now() "
                    "where id = %s", (row["id"],))
                self.audit(name, "login", str(row["id"]))
        if error:
            raise AuthError(error)
        return token, self.user_by_id(str(row["id"]))

    def user_for_token(self, token: str) -> User | None:
        row = self.conn.execute(
            _USER_SQL + "join wg.app_session s on s.user_id = u.id "
            "where s.token_hash = %s and s.revoked_at is null and s.expires_at > now() and u.active "
            "group by u.id, r.name", (token_hash(token),)).fetchone()
        return _user(row) if row else None

    def logout(self, token: str, user: User) -> None:
        with self.conn.transaction():
            self.conn.execute("update wg.app_session set revoked_at = now() where token_hash = %s", (token_hash(token),))
            self.audit(user.username, "logout", user.id)

    def change_password(self, user: User, current: str, new: str, token: str) -> None:
        if problem := password_problem(new):
            raise AuthError(problem)
        with self.conn.transaction():
            row = self.conn.execute("select password_hash from wg.app_user where id = %s for update",
                                    (user.id,)).fetchone()
            if not verify_password(current, row["password_hash"]):
                raise AuthError("Current password is wrong")
            if current == new:
                raise AuthError("Choose a different password")
            self.conn.execute("update wg.app_user set password_hash = %s, must_change_password = false, "
                              "updated_at = now() where id = %s", (hash_password(new), user.id))
            # sign out every other session of this user
            self.conn.execute("update wg.app_session set revoked_at = now() where user_id = %s "
                              "and token_hash <> %s and revoked_at is null", (user.id, token_hash(token)))
            self.audit(user.username, "password_change", user.id)

    # ---- forgot password ---------------------------------------------------------------------------
    def start_reset(self, login: str, ip: str | None) -> tuple[str, str, str] | None:
        """Make a one-time reset token for an active user with an e-mail address.

        Returns (token, email, full name) or None. The caller tells the visitor the same thing either way, so the
        page never reveals whether an account or address exists.
        """
        name = login.strip().lower()
        with self.conn.transaction():
            row = self.conn.execute(
                "select id, username, full_name, email from wg.app_user where active and lower(email) = %s",
                (name,)).fetchone()
            if row is None:
                self.audit(name or "?", "password_reset_request", None, {"result": "no active account with this e-mail", "ip": ip})
                return None
            recent = self.conn.execute(
                "select count(*) n from wg.password_reset where user_id = %s and created_at > now() - interval '1 hour'",
                (row["id"],)).fetchone()["n"]
            if recent >= RESET_PER_HOUR:
                self.audit(row["username"], "password_reset_request", str(row["id"]), {"result": "rate limited", "ip": ip})
                return None
            token = secrets.token_urlsafe(32)
            self.conn.execute(
                "insert into wg.password_reset(user_id, token_hash, expires_at, requested_ip) "
                "values (%s, %s, now() + make_interval(mins => %s), %s)", (row["id"], token_hash(token), RESET_MINUTES, ip))
            self.audit(row["username"], "password_reset_request", str(row["id"]), {"result": "link sent", "ip": ip})
        return token, row["email"], row["full_name"]

    def reset_password(self, token: str, new: str) -> str:
        if problem := password_problem(new):
            raise AuthError(problem)
        with self.conn.transaction():
            r = self.conn.execute(
                "select pr.id, pr.user_id, u.username, u.password_hash from wg.password_reset pr "
                "join wg.app_user u on u.id = pr.user_id where pr.token_hash = %s and pr.used_at is null "
                "and pr.expires_at > now() and u.active for update of pr", (token_hash(token),)).fetchone()
            if r is None:
                raise AuthError("This reset link is invalid or has expired. Ask for a new one.")
            if verify_password(new, r["password_hash"]):
                raise AuthError("Choose a different password from your old one")
            self.conn.execute("update wg.app_user set password_hash = %s, must_change_password = false, failed_logins = 0, "
                              "locked_until = null, updated_at = now() where id = %s", (hash_password(new), r["user_id"]))
            # this link and any other open link for the user stop working; every session is signed out
            self.conn.execute("update wg.password_reset set used_at = now() where user_id = %s and used_at is null",
                              (r["user_id"],))
            self.conn.execute("update wg.app_session set revoked_at = now() where user_id = %s and revoked_at is null",
                              (r["user_id"],))
            self.audit(r["username"], "password_reset", str(r["user_id"]))
        return r["username"]

    # ---- users (admin) --------------------------------------------------------------------------
    def user_by_id(self, user_id: str) -> User:
        return _user(self.conn.execute(_USER_SQL + "where u.id = %s group by u.id, r.name", (user_id,)).fetchone())

    def roles(self) -> list[dict]:
        return self.conn.execute(
            "select r.code, r.name, r.description, coalesce(array_agg(p.permission order by p.permission) "
            "filter (where p.permission is not null), '{}') as permissions from wg.app_role r "
            "left join wg.role_permission p on p.role = r.code group by r.code order by r.rank").fetchall()

    def list_users(self) -> list[dict]:
        return self.conn.execute(
            "select id::text, username, full_name, email, phone, role, active, must_change_password, "
            "locked_until > now() as locked, last_login_at, created_by, created_at from wg.app_user "
            "order by active desc, full_name").fetchall()

    def directory(self) -> list[dict]:
        """Who work can be assigned to: active users, for name display and pickers."""
        return self.conn.execute(
            "select username, full_name, role from wg.app_user where active order by full_name").fetchall()

    def create_user(self, *, username: str, full_name: str, role: str, password: str, actor: str,
                    email: str | None = None, phone: str | None = None, must_change: bool = True) -> dict:
        if problem := password_problem(password):
            raise AuthError(problem)
        with self.conn.transaction():
            if self.conn.execute("select 1 from wg.app_user where lower(username) = lower(%s)",
                                 (username,)).fetchone():
                raise AuthError(f"Username '{username}' is already taken")
            if not self.conn.execute("select 1 from wg.app_role where code = %s", (role,)).fetchone():
                raise AuthError(f"Unknown role '{role}'")
            row = self.conn.execute(
                "insert into wg.app_user(username, full_name, email, phone, role, password_hash, "
                "must_change_password, created_by, tenant_id) values (lower(%s), %s, %s, %s, %s, %s, %s, %s, "
                # the creator's tenant; a state-level creator or the CLI falls back to the only tenant, if there is one
                "coalesce((select tenant_id from wg.app_user where lower(username) = lower(%s)), "
                "(select min(id::text)::uuid from wg.tenant having count(*) = 1))) returning id::text",
                (username, full_name, email, phone, role, hash_password(password), must_change, actor, actor)).fetchone()
            self.audit(actor, "user_create", row["id"], {"username": username.lower(), "role": role})
        return next(u for u in self.list_users() if u["id"] == row["id"])

    def update_user(self, user_id: str, actor: User, *, full_name: str | None = None, role: str | None = None,
                    active: bool | None = None, email: str | None = None, phone: str | None = None,
                    password: str | None = None) -> dict | None:
        with self.conn.transaction():
            cur = self.conn.execute("select * from wg.app_user where id = %s for update", (user_id,)).fetchone()
            if cur is None:
                return None
            if user_id == actor.id and (active is False or (role and role != cur["role"])):
                raise AuthError("You cannot disable yourself or change your own role")
            if role and not self.conn.execute("select 1 from wg.app_role where code = %s", (role,)).fetchone():
                raise AuthError(f"Unknown role '{role}'")
            sets, vals, detail = [], [], {}
            for col, val in (("full_name", full_name), ("role", role), ("active", active),
                             ("email", email), ("phone", phone)):
                if val is not None and val != cur[col]:
                    sets.append(f"{col} = %s")
                    vals.append(val)
                    detail[col] = {"from": cur[col], "to": val}
            if password:
                if problem := password_problem(password):
                    raise AuthError(problem)
                sets += ["password_hash = %s", "must_change_password = true", "failed_logins = 0",
                         "locked_until = null"]
                vals.append(hash_password(password))
                detail["password"] = "reset"
            if sets:
                self.conn.execute(f"update wg.app_user set {', '.join(sets)}, updated_at = now() where id = %s",
                                  (*vals, user_id))
                if {"active", "role", "password"} & detail.keys():
                    self.conn.execute("update wg.app_session set revoked_at = now() "
                                      "where user_id = %s and revoked_at is null", (user_id,))
                self.audit(actor.username, "user_update", user_id, detail)
        return next(u for u in self.list_users() if u["id"] == user_id)
