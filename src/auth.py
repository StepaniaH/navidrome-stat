import hashlib
import hmac
import os
import secrets
import time
from collections import OrderedDict, deque
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Literal, Optional

from fastapi import Request

from src.viewer_tokens import (
    ManagedViewerToken,
    get_session_generation,
    hash_viewer_token,
    load_auth_store,
)

SESSION_COOKIE_NAME = "stats_session"
SESSION_MAX_AGE_SEC = 60 * 60 * 24 * 30
_LOGIN_KEY_SALT = secrets.token_bytes(32)
_PROCESS_COOKIE_SECRET = secrets.token_hex(32)
AccessLevel = Literal["admin", "viewer"]
AuthMethod = Literal["none", "bearer", "cookie"]


@dataclass(frozen=True, slots=True)
class AccessContext:
    """Authorization result and any backend-enforced statistics scope."""

    level: AccessLevel
    source_id: str | None = None
    username: str | None = None
    token_id: str | None = None
    auth_method: AuthMethod = "none"


_current_access: ContextVar[AccessContext | None] = ContextVar(
    "current_stats_access",
    default=None,
)


def get_stats_api_token() -> Optional[str]:
    token = os.getenv("STATS_API_TOKEN")
    if token is None:
        return None
    token = token.strip()
    return token or None


def get_stats_read_only_token() -> Optional[str]:
    token = os.getenv("STATS_READ_ONLY_TOKEN")
    if token is None:
        return None
    token = token.strip()
    return token or None


def _scope_value(name: str) -> str | None:
    value = os.getenv(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def read_only_access_scope() -> tuple[str | None, str | None]:
    """Return the optional fixed server and user scope for viewer sessions."""

    return (
        _scope_value("STATS_READ_ONLY_SOURCE_ID"),
        _scope_value("STATS_READ_ONLY_USERNAME"),
    )


def is_auth_enabled() -> bool:
    if get_stats_api_token() is not None or get_stats_read_only_token() is not None:
        return True
    managed_tokens, _ = load_auth_store()
    return len(managed_tokens) > 0


def validate_auth_configuration(ingest_token: str | None = None) -> None:
    """Reject credentials that would grant more than one access level."""

    configured = [
        ("STATS_API_TOKEN", get_stats_api_token()),
        ("STATS_READ_ONLY_TOKEN", get_stats_read_only_token()),
        ("LISTENBRAINZ_INGEST_TOKEN", ingest_token),
    ]
    for index, (left_name, left_value) in enumerate(configured):
        if left_value is None:
            continue
        for right_name, right_value in configured[index + 1 :]:
            if right_value is not None and _constant_time_equal(left_value, right_value):
                raise RuntimeError(f"{left_name} and {right_name} must use different values")


def _constant_time_equal(presented: str, expected: str) -> bool:
    """Compare UTF-8 bytes so non-ASCII input cannot raise TypeError."""
    if not isinstance(presented, str) or not isinstance(expected, str):
        return False
    return hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8"))


def _viewer_cookie_signing_secret(token_hash: str) -> str:
    """Bind managed viewer cookies to a server-side secret not present in DB backups."""
    server_secret = get_stats_api_token() or _PROCESS_COOKIE_SECRET
    return hmac.new(
        server_secret.encode("utf-8"),
        f"vt-cookie|{token_hash}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _sign_v2_cookie(signing_secret: str, kind: str, exp_unix: int, generation: int) -> str:
    payload = f"v2|{kind}|{exp_unix}|{generation}".encode("utf-8")
    return hmac.new(signing_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def _has_bearer_authorization_header(request: Request) -> bool:
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        return False
    scheme, separator, remainder = auth_header.partition(" ")
    return scheme.lower() == "bearer" and (separator == " " or not remainder)


def _presented_bearer_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        return None
    scheme, separator, remainder = auth_header.partition(" ")
    if separator != " " or scheme.lower() != "bearer":
        return None
    presented = remainder.strip()
    return presented or None


def session_cookie_params() -> dict:
    """Return attributes shared by cookie creation and deletion."""
    return {
        "path": "/",
        "httponly": True,
        "samesite": "lax",
        "secure": secure_session_cookie_enabled(),
    }


def _match_managed_token(
    presented: str,
    managed_tokens: tuple[ManagedViewerToken, ...],
) -> AccessContext | None:
    if not managed_tokens or not isinstance(presented, str):
        return None
    ingest_token = (os.getenv("LISTENBRAINZ_INGEST_TOKEN") or "").strip() or None
    if ingest_token is not None and _constant_time_equal(presented, ingest_token):
        return None
    presented_hash = hash_viewer_token(presented)
    for token in managed_tokens:
        if _constant_time_equal(presented_hash, token.token_hash):
            return AccessContext(
                level="viewer",
                source_id=token.source_id,
                username=token.username,
                token_id=token.id,
            )
    return None


def _verify_session_cookie(
    cookie: str,
    *,
    admin_token: str | None,
    viewer_token: str | None,
    managed_tokens: tuple[ManagedViewerToken, ...],
    current_generation: int,
) -> AccessContext | None:
    parts = cookie.split(".")
    if len(parts) != 5 or parts[0] != "v2":
        return None
    _, kind, exp_raw, gen_raw, presented_sig = parts
    try:
        exp_unix = int(exp_raw)
        cookie_generation = int(gen_raw)
    except ValueError:
        return None
    if int(time.time()) > exp_unix:
        return None
    if cookie_generation != current_generation:
        return None

    if kind == "admin":
        if admin_token is None:
            return None
        expected = _sign_v2_cookie(admin_token, kind, exp_unix, cookie_generation)
        if _constant_time_equal(presented_sig, expected):
            return AccessContext(level="admin", auth_method="cookie")
        return None

    if kind == "env_viewer":
        if viewer_token is None:
            return None
        expected = _sign_v2_cookie(viewer_token, kind, exp_unix, cookie_generation)
        if _constant_time_equal(presented_sig, expected):
            source_id, username = read_only_access_scope()
            return AccessContext(
                level="viewer",
                source_id=source_id,
                username=username,
                auth_method="cookie",
            )
        return None

    if kind.startswith("vt:"):
        token_id = kind[3:]
        matched = next((item for item in managed_tokens if item.id == token_id), None)
        if matched is None:
            return None
        expected = _sign_v2_cookie(
            _viewer_cookie_signing_secret(matched.token_hash),
            kind,
            exp_unix,
            cookie_generation,
        )
        if _constant_time_equal(presented_sig, expected):
            return AccessContext(
                level="viewer",
                source_id=matched.source_id,
                username=matched.username,
                token_id=matched.id,
                auth_method="cookie",
            )
        return None

    return None


def authorization_context(request: Request) -> AccessContext | None:
    """Resolve an admin or viewer bearer/cookie credential."""

    admin_token = get_stats_api_token()
    viewer_token = get_stats_read_only_token()
    managed_tokens, current_generation = load_auth_store()
    if admin_token is None and viewer_token is None and not managed_tokens:
        return AccessContext(level="admin")

    if _has_bearer_authorization_header(request):
        presented = _presented_bearer_token(request)
        if presented is not None:
            if admin_token is not None and _constant_time_equal(presented, admin_token):
                return AccessContext(level="admin", auth_method="bearer")
            if viewer_token is not None and _constant_time_equal(presented, viewer_token):
                source_id, username = read_only_access_scope()
                return AccessContext(
                    level="viewer",
                    source_id=source_id,
                    username=username,
                    auth_method="bearer",
                )
            managed_access = _match_managed_token(presented, managed_tokens)
            if managed_access is not None:
                return AccessContext(
                    level=managed_access.level,
                    source_id=managed_access.source_id,
                    username=managed_access.username,
                    token_id=managed_access.token_id,
                    auth_method="bearer",
                )
        return None

    cookie = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie:
        return _verify_session_cookie(
            cookie,
            admin_token=admin_token,
            viewer_token=viewer_token,
            managed_tokens=managed_tokens,
            current_generation=current_generation,
        )

    return None


def is_authorized(request: Request) -> bool:
    return authorization_context(request) is not None


def verify_login_access(presented: str) -> AccessContext | None:
    """Resolve a login token without retaining the presented secret."""

    admin_token = get_stats_api_token()
    if admin_token is not None and _constant_time_equal(presented, admin_token):
        return AccessContext(level="admin")
    viewer_token = get_stats_read_only_token()
    if viewer_token is not None and _constant_time_equal(presented, viewer_token):
        source_id, username = read_only_access_scope()
        return AccessContext(
            level="viewer",
            source_id=source_id,
            username=username,
        )
    managed_tokens, _ = load_auth_store()
    return _match_managed_token(presented, managed_tokens)


def verify_login_token(presented: str) -> bool:
    return verify_login_access(presented) is not None


def session_cookie_value(
    level: AccessLevel = "admin",
    *,
    token_id: str | None = None,
    max_age: int = SESSION_MAX_AGE_SEC,
) -> str:
    exp_unix = int(time.time()) + max_age
    generation = get_session_generation()
    if token_id is not None:
        managed_tokens, generation = load_auth_store()
        matched = next((item for item in managed_tokens if item.id == token_id), None)
        if matched is None:
            raise RuntimeError("Session cookie requires an existing managed viewer token")
        kind = f"vt:{matched.id}"
        signing_secret = _viewer_cookie_signing_secret(matched.token_hash)
    elif level == "admin":
        token = get_stats_api_token()
        if token is None:
            raise RuntimeError("Session cookie requires a configured admin token")
        kind = "admin"
        signing_secret = token
    else:
        token = get_stats_read_only_token()
        if token is None:
            raise RuntimeError("Session cookie requires a configured viewer token")
        kind = "env_viewer"
        signing_secret = token
    sig = _sign_v2_cookie(signing_secret, kind, exp_unix, generation)
    return f"v2.{kind}.{exp_unix}.{generation}.{sig}"


def bind_access_context(context: AccessContext) -> Token:
    """Bind request access so cached result adapters can redact scope metadata."""

    return _current_access.set(context)


def reset_access_context(token: Token) -> None:
    _current_access.reset(token)


def current_access_context() -> AccessContext:
    return _current_access.get() or AccessContext(level="admin")


def enforce_stats_scope(
    source_id: str | None,
    username: str | None,
) -> tuple[str | None, str | None]:
    """Apply viewer scope to a body-based statistics request."""

    access = current_access_context()
    if access.level != "viewer":
        return source_id, username
    if access.source_id is not None and source_id not in (None, access.source_id):
        raise PermissionError("source scope mismatch")
    if access.username is not None and username not in (None, access.username):
        raise PermissionError("user scope mismatch")
    return access.source_id or source_id, access.username or username


def secure_session_cookie_enabled() -> bool:
    return os.getenv("SESSION_COOKIE_SECURE", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


class LoginRateLimiter:
    """Process-local limiter keyed by HMAC-derived client identifiers."""

    def __init__(
        self,
        max_attempts: int = 5,
        window_sec: int = 60,
        *,
        max_keys: int = 4096,
    ):
        self.max_attempts = max_attempts
        self.window_sec = window_sec
        self.max_keys = max(1, max_keys)
        self._attempts: OrderedDict[str, deque[float]] = OrderedDict()

    @staticmethod
    def _key(request: Request) -> str:
        host = request.client.host if request.client else "unknown"
        return hmac.new(_LOGIN_KEY_SALT, host.encode("utf-8"), hashlib.sha256).hexdigest()

    def _prune_key(self, key: str, now: float) -> deque[float] | None:
        attempts = self._attempts.get(key)
        if attempts is None:
            return None
        while attempts and now - attempts[0] >= self.window_sec:
            attempts.popleft()
        if not attempts:
            self._attempts.pop(key, None)
            return None
        return attempts

    def _evict_if_over_capacity(self, now: float) -> None:
        if len(self._attempts) <= self.max_keys:
            return
        expired = [
            key
            for key, attempts in self._attempts.items()
            if not attempts or now - attempts[-1] >= self.window_sec
        ]
        for key in expired:
            self._attempts.pop(key, None)
        while len(self._attempts) > self.max_keys:
            self._attempts.popitem(last=False)

    def check(self, request: Request) -> int | None:
        now = time.monotonic()
        attempts = self._prune_key(self._key(request), now)
        if attempts is None or len(attempts) < self.max_attempts:
            return None
        return max(1, int(self.window_sec - (now - attempts[0])))

    def record_failure(self, request: Request) -> None:
        now = time.monotonic()
        key = self._key(request)
        attempts = self._prune_key(key, now)
        if attempts is None:
            attempts = deque()
            self._attempts[key] = attempts
        else:
            self._attempts.move_to_end(key)
        attempts.append(now)
        self._evict_if_over_capacity(now)

    def clear(self, request: Request) -> None:
        self._attempts.pop(self._key(request), None)

    def reset(self) -> None:
        self._attempts.clear()


login_rate_limiter = LoginRateLimiter()
