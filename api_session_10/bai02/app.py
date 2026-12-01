from __future__ import annotations

import functools
import hashlib
import hmac
import logging
import os
import secrets
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Callable, Generator, Optional

import jwt
from flask import Flask, g, jsonify, request
from flask_limiter import Limiter
from flask_limiter.errors import RateLimitExceeded
from flask_limiter.util import get_remote_address
from flask_talisman import Talisman
from pydantic import (
    BaseModel,
    ConfigDict,
    StringConstraints,
    ValidationError,
    field_validator,
)
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix


API_PREFIX = "/v1"
APP_ENV = os.getenv("APP_ENV", "development").lower()
DATABASE_PATH = os.getenv("DATABASE_PATH", "social_network.db")
ACCESS_TOKEN_TTL = int(os.getenv("ACCESS_TOKEN_TTL", "900"))
REFRESH_TOKEN_TTL = int(os.getenv("REFRESH_TOKEN_TTL", "2592000"))
FORCE_HTTPS = os.getenv("FORCE_HTTPS", "1") == "1"
TRUST_PROXY_HOPS = int(os.getenv("TRUST_PROXY_HOPS", "0"))
RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")
MAX_BODY_BYTES = 16 * 1024

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "social-network-api"
REQUIRED_POST_SCOPE = "posts:read"

_secret = os.getenv("JWT_SECRET_KEY")
if not _secret:
    if APP_ENV == "production":
        raise RuntimeError("JWT_SECRET_KEY must be set in production")
    _secret = "dev-only-demo-secret-change-me-0123456789abcdef"
    logging.getLogger(__name__).warning("JWT_SECRET_KEY not set - using DEV demo secret")
elif APP_ENV == "production" and len(_secret) < 32:
    raise RuntimeError("JWT_SECRET_KEY must be at least 32 characters")
JWT_SECRET_KEY = _secret

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
security_log = logging.getLogger("security")

app = Flask(__name__)
app.config.update(
    MAX_CONTENT_LENGTH=MAX_BODY_BYTES,  
    JSON_SORT_KEYS=False,
)
if TRUST_PROXY_HOPS > 0:
    app.wsgi_app = ProxyFix( 
        app.wsgi_app, x_for=TRUST_PROXY_HOPS, x_proto=TRUST_PROXY_HOPS
    )


class APIError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        headers: Optional[dict[str, str]] = None,
        details: Optional[list[dict[str, str]]] = None,
    ) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.headers = headers or {}
        self.details = details


def error_response(status: int, code: str, message: str, details=None, headers=None):
    body: dict[str, Any] = {"code": code, "message": message, "request_id": g.get("request_id")}
    if details:
        body["details"] = details
    resp = jsonify(body)
    resp.status_code = status
    for k, v in (headers or {}).items():
        resp.headers[k] = v
    return resp


def unauthorized(code: str = "UNAUTHORIZED", message: str = "Access token thiếu hoặc không hợp lệ.") -> APIError:
    return APIError(401, code, message, headers={"WWW-Authenticate": 'Bearer error="invalid_token"'})


@app.errorhandler(APIError)
def handle_api_error(exc: APIError):
    return error_response(exc.status, exc.code, exc.message, exc.details, exc.headers)


@app.errorhandler(RateLimitExceeded)
def handle_rate_limit(exc: RateLimitExceeded):
    security_log.warning("rate_limited path=%s ip=%s limit=%s", request.path, get_remote_address(), exc.description)
    return error_response(429, "RATE_LIMITED", "Bạn thao tác quá nhanh, hãy thử lại sau.")


_HTTP_CODES = {
    400: ("BAD_REQUEST", "Dữ liệu gửi lên không hợp lệ."),
    404: ("NOT_FOUND", "Không tìm thấy tài nguyên."),
    405: ("METHOD_NOT_ALLOWED", "Phương thức không được hỗ trợ."),
    413: ("PAYLOAD_TOO_LARGE", f"Body vượt quá {MAX_BODY_BYTES} bytes."),
    415: ("UNSUPPORTED_MEDIA_TYPE", "Content-Type phải là application/json."),
}


@app.errorhandler(HTTPException)
def handle_http_exception(exc: HTTPException):
    code, message = _HTTP_CODES.get(exc.code or 500, ("HTTP_ERROR", exc.name))
    return error_response(exc.code or 500, code, message)


@app.errorhandler(Exception)
def handle_unexpected(exc: Exception):
    logging.exception("unhandled error request_id=%s", g.get("request_id"))
    return error_response(500, "INTERNAL_ERROR", "Đã có lỗi xảy ra.")


talisman = Talisman(
    app,
    force_https=FORCE_HTTPS,
    force_https_permanent=True,                
    strict_transport_security=True,
    strict_transport_security_max_age=31536000,  
    strict_transport_security_include_subdomains=True,
    content_security_policy={
        "default-src": "'none'",
        "frame-ancestors": "'none'",
        "base-uri": "'none'",
        "form-action": "'none'",
    },
    frame_options="DENY",
    referrer_policy="no-referrer",
    permissions_policy={"geolocation": "()", "camera": "()", "microphone": "()", "browsing-topics": "()"},
    session_cookie_secure=True,
    session_cookie_http_only=True,
    x_content_type_options=True,
)


@app.before_request
def assign_request_id() -> None:
    incoming = request.headers.get("X-Request-ID", "")
    if 8 <= len(incoming) <= 64 and incoming.replace("-", "").replace("_", "").isalnum():
        g.request_id = incoming
    else:
        g.request_id = f"req_{uuid.uuid4().hex[:12]}"


@app.after_request
def extra_headers(resp):
    resp.headers["X-Request-ID"] = g.get("request_id", "")
    resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    if request.path.startswith(f"{API_PREFIX}/"):
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Pragma"] = "no-cache"
    return resp


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat()


@contextmanager
def get_db() -> Generator[sqlite3.Connection, None, None]:
    conn = sqlite3.connect(DATABASE_PATH, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    with get_db() as db:
        db.executescript(
            """
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                display_name TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                is_verified INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS posts (
                id TEXT PRIMARY KEY,
                author_id TEXT NOT NULL REFERENCES users(id),
                content TEXT NOT NULL,
                visibility TEXT NOT NULL CHECK (visibility IN ('public','friends','private')),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS friendships (
                user_id TEXT NOT NULL REFERENCES users(id),
                friend_id TEXT NOT NULL REFERENCES users(id),
                created_at TEXT NOT NULL,
                PRIMARY KEY (user_id, friend_id),
                CHECK (user_id <> friend_id)
            );
            CREATE TABLE IF NOT EXISTS refresh_sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id),
                revoked INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS refresh_tokens (
                jti TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES refresh_sessions(id),
                expires_at INTEGER NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                revoked INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_posts_author ON posts(author_id);
            CREATE INDEX IF NOT EXISTS idx_refresh_session ON refresh_tokens(session_id);
            """
        )

def login_account_key() -> str:
    data = request.get_json(silent=True)
    email = data.get("email") if isinstance(data, dict) else None
    if isinstance(email, str) and email.strip():
        return "acct:" + hashlib.sha256(email.strip().lower()[:254].encode()).hexdigest()[:32]
    return "ip:" + get_remote_address()


def user_or_ip_key() -> str:
    auth = request.headers.get("Authorization", "")
    if auth[:7].lower() == "bearer ":
        try:
            claims = jwt.decode(
                auth[7:].strip(), JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM],
                issuer=JWT_ISSUER, options={"require": ["sub", "exp"]},
            )
            return "user:" + str(claims["sub"])
        except jwt.PyJWTError:
            pass
    return "ip:" + get_remote_address()


limiter = Limiter(
    key_func=get_remote_address,
    app=app,
    default_limits=["300 per minute"],
    storage_uri=RATELIMIT_STORAGE_URI, 
    strategy="moving-window",
    headers_enabled=True,              
)

LOGIN_IP_LIMIT = os.getenv("LOGIN_IP_LIMIT", "10 per minute")
LOGIN_ACCOUNT_LIMIT = os.getenv("LOGIN_ACCOUNT_LIMIT", "5 per minute;20 per hour")
REFRESH_LIMIT = os.getenv("REFRESH_LIMIT", "20 per minute")
POSTS_LIMIT = os.getenv("POSTS_LIMIT", "120 per minute")

EMAIL_PATTERN = (
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}"
    r"@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)
JWT_PATTERN = r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class LoginRequest(StrictModel):
    email: Annotated[
        str,
        StringConstraints(strip_whitespace=True, to_lower=True, min_length=3, max_length=254, pattern=EMAIL_PATTERN),
    ]
    password: Annotated[str, StringConstraints(min_length=8, max_length=128)]

    @field_validator("password")
    @classmethod
    def no_control_chars(cls, v: str) -> str:
        if any(ord(c) < 32 or ord(c) == 127 for c in v):
            raise ValueError("must not contain control characters")
        return v


class RefreshRequest(StrictModel):
    refresh_token: Annotated[str, StringConstraints(min_length=20, max_length=4096, pattern=JWT_PATTERN)]


def validated_json(model: type[StrictModel]) -> Callable:
    """Decorator: enforce Content-Type, parse JSON, validate against `model`."""

    def decorator(view: Callable) -> Callable:
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            if not request.is_json:
                raise APIError(415, "UNSUPPORTED_MEDIA_TYPE", "Content-Type phải là application/json.")
            data = request.get_json(silent=True) 
            if data is None:
                raise APIError(400, "BAD_REQUEST", "Body không phải JSON hợp lệ.")
            if not isinstance(data, dict):
                raise APIError(400, "BAD_REQUEST", "Body phải là một JSON object.")
            try:
                body = model.model_validate(data)
            except ValidationError as exc:
                details = [
                    {
                        "field": ".".join(str(p) for p in e["loc"]) or "body",
                        "issue": "has an invalid format" if e["type"] == "string_pattern_mismatch" else e["msg"],
                    }
                    for e in exc.errors(include_input=False, include_url=False)
                ]
                raise APIError(400, "BAD_REQUEST", "Dữ liệu gửi lên không hợp lệ.", details=details)
            return view(body, *args, **kwargs)

        return wrapper

    return decorator


def parse_uuid_path(value: str, field: str = "id") -> str:
    try:
        parsed = uuid.UUID(value)
    except ValueError:
        raise APIError(400, "BAD_REQUEST", "Dữ liệu gửi lên không hợp lệ.",
                       details=[{"field": field, "issue": "must be a UUID"}])
    return str(parsed)


_SCRYPT = dict(n=2**14, r=8, p=1)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, salt_hex, digest_hex = encoded.split("$", 2)
        if algorithm != "scrypt":
            return False
        actual = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex), **_SCRYPT)
        return hmac.compare_digest(actual, bytes.fromhex(digest_hex))
    except (ValueError, TypeError):
        return False

_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def encode_token(*, subject: str, token_type: str, expires_at: datetime, session_id: str,
                 scope: Optional[str] = None) -> tuple[str, str]:
    token_id = str(uuid.uuid4())
    payload: dict[str, Any] = {
        "iss": JWT_ISSUER,
        "sub": subject,
        "typ": token_type,
        "sid": session_id,
        "jti": token_id,
        "iat": int(utc_now().timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    if scope is not None:
        payload["scope"] = scope
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM), token_id


def decode_token(token: str, expected_type: str, error_code: str = "INVALID_TOKEN") -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM], issuer=JWT_ISSUER,
            options={"require": ["iss", "sub", "typ", "sid", "jti", "exp", "iat"]},
        )
    except jwt.PyJWTError:
        raise unauthorized(error_code, "Token không hợp lệ hoặc đã hết hạn.")
    if payload.get("typ") != expected_type:
        raise unauthorized(error_code, "Token không hợp lệ hoặc đã hết hạn.")
    return payload


def issue_token_pair(db: sqlite3.Connection, user_id: str, session_id: str) -> dict:
    now = utc_now()
    access_exp = now + timedelta(seconds=ACCESS_TOKEN_TTL)
    refresh_exp = now + timedelta(seconds=REFRESH_TOKEN_TTL)
    access_token, _ = encode_token(subject=user_id, token_type="access", expires_at=access_exp,
                                   session_id=session_id, scope=REQUIRED_POST_SCOPE)
    refresh_token, refresh_jti = encode_token(subject=user_id, token_type="refresh",
                                              expires_at=refresh_exp, session_id=session_id)
    db.execute(
        "INSERT INTO refresh_tokens (jti, session_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (refresh_jti, session_id, int(refresh_exp.timestamp()), iso_now()),
    )
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "Bearer",
        "expires_in": ACCESS_TOKEN_TTL,
        "scope": REQUIRED_POST_SCOPE,
    }


def require_auth(scope: str) -> Callable:
    """Decorator: valid access token + live session/user + required scope."""

    def decorator(view: Callable) -> Callable:
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            header = request.headers.get("Authorization", "")
            scheme, _, token = header.partition(" ")
            if scheme.lower() != "bearer" or not token.strip():
                raise unauthorized()

            payload = decode_token(token.strip(), "access")
            with get_db() as db:
                user = db.execute("SELECT is_active, is_verified FROM users WHERE id = ?",
                                  (payload["sub"],)).fetchone()
                session = db.execute("SELECT revoked FROM refresh_sessions WHERE id = ? AND user_id = ?",
                                     (payload["sid"], payload["sub"])).fetchone()
            if (user is None or not user["is_active"] or not user["is_verified"]
                    or session is None or session["revoked"]):
                raise unauthorized()

            if scope not in str(payload.get("scope", "")).split():
                raise APIError(403, "INSUFFICIENT_SCOPE", f"Token không có scope {scope}.",
                               headers={"WWW-Authenticate": f'Bearer error="insufficient_scope", scope="{scope}"'})
            g.user_id = payload["sub"]
            return view(*args, **kwargs)

        return wrapper

    return decorator



def login_service(email: str, password: str) -> dict:
    with get_db() as db:
        user = db.execute(
            "SELECT id, password_hash, is_active, is_verified FROM users WHERE email = ? COLLATE NOCASE",
            (email,),
        ).fetchone()

        password_ok = verify_password(password, user["password_hash"] if user else _DUMMY_HASH)
        if user is None or not password_ok:
            security_log.info("login_failed ip=%s", get_remote_address())
            raise APIError(401, "INVALID_CREDENTIALS", "Email hoặc mật khẩu không đúng.")
        if not user["is_active"] or not user["is_verified"]:
            raise APIError(403, "ACCOUNT_DISABLED", "Tài khoản không thể đăng nhập.")

        session_id = str(uuid.uuid4())
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("INSERT INTO refresh_sessions (id, user_id, created_at) VALUES (?, ?, ?)",
                       (session_id, user["id"], iso_now()))
            result = issue_token_pair(db, user["id"], session_id)
            db.execute("COMMIT")
            return result
        except Exception:
            db.execute("ROLLBACK")
            raise


def _revoke_session(db: sqlite3.Connection, session_id: str) -> None:
    db.execute("UPDATE refresh_sessions SET revoked = 1 WHERE id = ?", (session_id,))
    db.execute("UPDATE refresh_tokens SET revoked = 1 WHERE session_id = ?", (session_id,))


def refresh_service(raw_refresh_token: str) -> dict:
    payload = decode_token(raw_refresh_token, "refresh", "INVALID_REFRESH_TOKEN")
    session_id, jti, user_id = payload["sid"], payload["jti"], payload["sub"]
    invalid = APIError(401, "INVALID_REFRESH_TOKEN", "Refresh token không hợp lệ hoặc đã hết hạn.")

    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute(
                """
                SELECT rt.used, rt.revoked, rt.expires_at,
                       rs.revoked AS session_revoked, rs.user_id
                FROM refresh_tokens rt JOIN refresh_sessions rs ON rs.id = rt.session_id
                WHERE rt.jti = ? AND rt.session_id = ?
                """,
                (jti, session_id),
            ).fetchone()
            if row is None or row["user_id"] != user_id:
                db.execute("ROLLBACK")
                raise invalid


            if row["used"]:
                _revoke_session(db, session_id)
                db.execute("COMMIT")
                security_log.warning("refresh_token_reuse session=%s user=%s", session_id, user_id)
                raise invalid

            if row["revoked"] or row["session_revoked"] or row["expires_at"] <= int(utc_now().timestamp()):
                db.execute("ROLLBACK")
                raise invalid

            user = db.execute("SELECT is_active, is_verified FROM users WHERE id = ?", (user_id,)).fetchone()
            if user is None or not user["is_active"] or not user["is_verified"]:
                _revoke_session(db, session_id)
                db.execute("COMMIT")
                raise invalid

            db.execute("UPDATE refresh_tokens SET used = 1 WHERE jti = ?", (jti,))
            result = issue_token_pair(db, user_id, session_id)
            db.execute("COMMIT")
            return result
        except Exception:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise


def can_view_post(db: sqlite3.Connection, post: sqlite3.Row, viewer_id: str) -> bool:
    if post["visibility"] == "public" or post["author_id"] == viewer_id:
        return True
    if post["visibility"] == "private":
        return False
    friendship = db.execute(
        """
        SELECT 1 FROM friendships
        WHERE (user_id = ? AND friend_id = ?) OR (user_id = ? AND friend_id = ?)
        LIMIT 1
        """,
        (viewer_id, post["author_id"], post["author_id"], viewer_id),
    ).fetchone()
    return friendship is not None


def get_post_service(post_id: str, viewer_id: str) -> dict:
    with get_db() as db:
        post = db.execute(
            """
            SELECT p.id, p.author_id, p.content, p.visibility, p.created_at, u.display_name
            FROM posts p JOIN users u ON u.id = p.author_id
            WHERE p.id = ?
            """,
            (post_id,),
        ).fetchone()
        if post is None or not can_view_post(db, post, viewer_id):
            raise APIError(404, "POST_NOT_FOUND", "Không tìm thấy bài viết.")
        return {
            "id": post["id"],
            "author": {"id": post["author_id"], "display_name": post["display_name"]},
            "content": post["content"],
            "visibility": post["visibility"],
            "created_at": post["created_at"],
        }



@app.post(f"{API_PREFIX}/auth/login")
@limiter.limit(LOGIN_IP_LIMIT)                                   
@limiter.limit(LOGIN_ACCOUNT_LIMIT, key_func=login_account_key)  
@validated_json(LoginRequest)                                   
def login(body: LoginRequest):
    return jsonify(login_service(body.email, body.password))     


@app.post(f"{API_PREFIX}/auth/refresh")
@limiter.limit(REFRESH_LIMIT)
@validated_json(RefreshRequest)
def refresh_token(body: RefreshRequest):
    return jsonify(refresh_service(body.refresh_token))


@app.get(f"{API_PREFIX}/posts/<string:post_id>")
@limiter.limit(POSTS_LIMIT, key_func=user_or_ip_key)
@require_auth(REQUIRED_POST_SCOPE)
def get_post(post_id: str):
    return jsonify(get_post_service(parse_uuid_path(post_id), g.user_id))


@app.get("/healthz")
@limiter.exempt
@talisman(force_https=False)  
def healthz():
    return jsonify({"status": "ok"})


def create_user(email: str, password: str, display_name: str, *, is_active: bool = True,
                is_verified: bool = True) -> str:
    LoginRequest(email=email, password=password)  # same rules as the API
    user_id = str(uuid.uuid4())
    with get_db() as db:
        db.execute(
            """INSERT INTO users (id, email, password_hash, display_name, is_active, is_verified, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (user_id, email.strip().lower(), hash_password(password), display_name,
             int(is_active), int(is_verified), iso_now()),
        )
    return user_id


def create_post(author_id: str, content: str, visibility: str = "public") -> str:
    if visibility not in {"public", "friends", "private"}:
        raise ValueError("visibility must be public, friends, or private")
    post_id = str(uuid.uuid4())
    with get_db() as db:
        db.execute("INSERT INTO posts (id, author_id, content, visibility, created_at) VALUES (?, ?, ?, ?, ?)",
                   (post_id, author_id, content, visibility, iso_now()))
    return post_id


def add_friendship(user_id: str, friend_id: str) -> None:
    with get_db() as db:
        db.execute("INSERT OR IGNORE INTO friendships (user_id, friend_id, created_at) VALUES (?, ?, ?)",
                   (user_id, friend_id, iso_now()))


init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000)
