"""Offline Ed25519 Supporter Key verification, encrypted SQLite storage, and masking.

Uses ``cryptography``'s OpenSSL-backed Ed25519 verification so supporter
recognition remains 100% offline with zero outbound requests.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import logging
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Sequence

import aiosqlite
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_pem_public_key,
)

from src import config
from src.schema import set_meta_value
from src.secretbox import (
    SecretBoxError,
    decrypt,
    encrypt,
    is_encrypted,
    key_path,
    read_key_if_present,
)
from src.sqlite import connect_db

_LOG = logging.getLogger("navidrome-stat")
_WARNED_INVALID_SIGNATURES: set[tuple[str, str]] = set()
_ABOUT_CACHE_GUARD = threading.RLock()
_ABOUT_SUMMARY_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}

Tier = Literal["personal", "patron"]
Origin = Literal["db", "env", "none"]
Status = Literal["active", "inactive", "invalid"]

SUPPORT_URL = "https://navidrome-stat.stepaniah.me/#support"
SUPPORTER_KEY_META_KEY = "supporter_key"
SUPPORTER_SHOW_HEADER_META_KEY = "supporter_show_header"
KEY_PREFIX = "NS1"

_VALID_TIERS = frozenset({"personal", "patron"})
_B64U_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SPKI_ED25519_PREFIX = bytes.fromhex("302a300506032b6570032100")

# Production Ed25519 SPKI public keys (PEM) paired with Cloudflare Pages
# ED25519_PRIVATE_KEY. Supports multiple entries for zero-downtime key rotation.
TRUSTED_PUBLIC_KEYS_PEM: tuple[str, ...] = (
    (
        "-----BEGIN PUBLIC KEY-----\n"
        "MCowBQYDK2VwAyEAACvAsl2aRzVCrCuVzkH7GGxWPvy9FZPtTxAe2/VV4WY=\n"
        "-----END PUBLIC KEY-----"
    ),
)

# All 8 canonical small-order torsion points on Curve25519 (order 1, 2, 4, 8),
# plus the 2 non-canonical sign-bit encodings of y=1 and y=p-1.
_SMALL_ORDER_PUBLIC_KEYS: frozenset[bytes] = frozenset(
    {
        bytes.fromhex("0000000000000000000000000000000000000000000000000000000000000000"),
        bytes.fromhex("0000000000000000000000000000000000000000000000000000000000000080"),
        bytes.fromhex("0100000000000000000000000000000000000000000000000000000000000000"),
        bytes.fromhex("0100000000000000000000000000000000000000000000000000000000000080"),
        bytes.fromhex("ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f"),
        bytes.fromhex("ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"),
        bytes.fromhex("26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05"),
        bytes.fromhex("26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc85"),
        bytes.fromhex("c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a"),
        bytes.fromhex("c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac03fa"),
    }
)


@dataclass(frozen=True)
class SupporterKeyPayload:
    version: int
    tier: Tier
    order_id: str
    issued_at: str


def _path(db_path: str | None = None) -> str:
    return config.DATABASE_PATH if db_path is None else db_path


def _file_stat(path: Path) -> tuple[int, int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size, st.st_mode)


def invalidate_supporter_cache(db_path: str | None = None) -> None:
    """Drop cached ``/api/about`` supporter summaries after state mutations."""
    with _ABOUT_CACHE_GUARD:
        if db_path is None:
            _ABOUT_SUMMARY_CACHE.clear()
        else:
            target = os.path.abspath(db_path)
            for key in [k for k in _ABOUT_SUMMARY_CACHE if k[0] == target]:
                _ABOUT_SUMMARY_CACHE.pop(key, None)


def parse_public_key_pem(pem: str) -> bytes:
    """Parse an Ed25519 SPKI PEM public key into its 32-byte raw form."""
    if not isinstance(pem, str) or not pem.strip():
        raise ValueError("empty public key PEM")
    normalized = pem.strip().replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\r", "\n")
    try:
        key = load_pem_public_key(normalized.encode("ascii"))
    except (UnicodeEncodeError, ValueError, TypeError) as exc:
        raise ValueError("invalid Ed25519 PUBLIC KEY PEM") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("not an Ed25519 SPKI public key")
    raw = key.public_bytes(Encoding.Raw, PublicFormat.Raw)
    if len(raw) != 32 or raw in _SMALL_ORDER_PUBLIC_KEYS:
        raise ValueError("invalid or small-order Ed25519 public key")
    return raw


TRUSTED_PUBLIC_KEYS: tuple[bytes, ...] = tuple(
    parse_public_key_pem(pem) for pem in TRUSTED_PUBLIC_KEYS_PEM
)


def verify_ed25519(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Verify an RFC 8032 Ed25519 signature using ``cryptography``."""
    if not isinstance(public_key, (bytes, bytearray)) or len(public_key) != 32:
        return False
    if not isinstance(signature, (bytes, bytearray)) or len(signature) != 64:
        return False
    if not isinstance(message, (bytes, bytearray)):
        return False
    pub_bytes = bytes(public_key)
    if pub_bytes in _SMALL_ORDER_PUBLIC_KEYS:
        return False
    try:
        Ed25519PublicKey.from_public_bytes(pub_bytes).verify(
            bytes(signature),
            bytes(message),
        )
    except (InvalidSignature, ValueError):
        return False
    return True


def _b64u_decode(segment: str) -> bytes | None:
    if not isinstance(segment, str) or not segment or not _B64U_RE.fullmatch(segment):
        return None
    pad = (4 - (len(segment) % 4)) % 4
    try:
        return base64.urlsafe_b64decode(segment + ("=" * pad))
    except (ValueError, TypeError):
        return None


def parse_supporter_payload(obj: Any) -> SupporterKeyPayload | None:
    """Validate canonical v=1 supporter payload fields; ignore unknown extra keys."""
    if not isinstance(obj, dict):
        return None
    version = obj.get("v")
    if type(version) is not int or version != 1:
        return None
    tier = obj.get("tier")
    if not isinstance(tier, str) or tier not in _VALID_TIERS:
        return None
    oid = obj.get("oid")
    if (
        not isinstance(oid, str)
        or not (1 <= len(oid) <= 128)
        or oid != oid.strip()
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in oid)
    ):
        return None
    iat = obj.get("iat")
    if not isinstance(iat, str) or not _ISO_DATE_RE.fullmatch(iat):
        return None
    try:
        datetime.date.fromisoformat(iat)
    except ValueError:
        return None
    return SupporterKeyPayload(version=1, tier=tier, order_id=oid, issued_at=iat)  # type: ignore[arg-type]


def verify_supporter_key(
    key_string: str,
    *,
    public_keys: Sequence[bytes] | None = None,
) -> SupporterKeyPayload | None:
    """Verify an ``NS1.<payload_b64u>.<sig_b64u>`` Supporter Key completely offline."""
    payload, _ = validate_supporter_key(key_string, public_keys=public_keys)
    return payload


def mask_key(key_string: str) -> str:
    """Return a non-sensitive preview prefix that never includes the signature segment."""
    trimmed = key_string.strip()
    parts = trimmed.split(".", 2)
    head = ".".join(parts[:2]) if len(parts) >= 2 else trimmed
    limit = min(18, len(head))
    return head[:limit] + "…"


def mask_order_id(order_id: str) -> str:
    """Mask an order ID for display while preserving recognizable boundaries."""
    trimmed = order_id.strip()
    if len(trimmed) > 8:
        return f"{trimmed[:4]}•••••{trimmed[-3:]}"
    if len(trimmed) > 3:
        return f"•••••{trimmed[-3:]}"
    return f"•••••{trimmed}"


def validate_supporter_key(
    key_string: Any,
    *,
    public_keys: Sequence[bytes] | None = None,
) -> tuple[SupporterKeyPayload | None, str | None]:
    """Validate format, schema, and Ed25519 signature, returning (payload, error_code)."""
    if not isinstance(key_string, str):
        return None, "supporter_key_format"
    trimmed = key_string.strip()
    if not trimmed or len(trimmed) > 2048:
        return None, "supporter_key_format"
    parts = trimmed.split(".")
    if len(parts) != 3 or parts[0] != KEY_PREFIX:
        return None, "supporter_key_format"
    _, payload_b64u, sig_b64u = parts
    payload_bytes = _b64u_decode(payload_b64u)
    sig_bytes = _b64u_decode(sig_b64u)
    if payload_bytes is None or sig_bytes is None or len(sig_bytes) != 64:
        return None, "supporter_key_format"
    try:
        raw_payload = json.loads(payload_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, "supporter_key_format"
    payload = parse_supporter_payload(raw_payload)
    if payload is None:
        return None, "supporter_key_format"
    keys = TRUSTED_PUBLIC_KEYS if public_keys is None else tuple(public_keys)
    if not keys:
        return None, "supporter_key_invalid"
    signing_input = f"{KEY_PREFIX}.{payload_b64u}".encode("ascii")
    for pub in keys:
        if verify_ed25519(pub, signing_input, sig_bytes):
            return payload, None
    return None, "supporter_key_invalid"


def _warn_invalid_once(origin: str, raw_key: str) -> None:
    digest = hashlib.sha256(raw_key.encode("utf-8", errors="replace")).hexdigest()[:12]
    token = (origin, digest)
    if token in _WARNED_INVALID_SIGNATURES:
        return
    _WARNED_INVALID_SIGNATURES.add(token)
    source_desc = "STATS_SUPPORTER_KEY" if origin == "env" else "stored supporter key"
    _LOG.warning("Ignoring invalid %s (offline Ed25519 verification failed)", source_desc)


def _parse_bool_flag(raw: str | None, *, default: bool) -> bool:
    if raw is None or raw.strip() == "":
        return default
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    return default


async def _read_supporter_meta(db_path: str) -> tuple[str | None, str | None, bool]:
    """Read supporter metadata without creating a missing database or schema."""
    if not Path(db_path).exists():
        return None, None, True
    try:
        async with connect_db(db_path) as db:
            async with db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_meta'"
            ) as cursor:
                if await cursor.fetchone() is None:
                    return None, None, True
            async with db.execute(
                "SELECT key, value FROM schema_meta WHERE key IN (?, ?)",
                (SUPPORTER_KEY_META_KEY, SUPPORTER_SHOW_HEADER_META_KEY),
            ) as cursor:
                rows = dict(await cursor.fetchall())
            return (
                rows.get(SUPPORTER_KEY_META_KEY),
                rows.get(SUPPORTER_SHOW_HEADER_META_KEY),
                True,
            )
    except (aiosqlite.Error, OSError) as exc:
        _LOG.warning("Failed to read supporter state from database (type=%s)", type(exc).__name__)
        return None, None, False


async def save_supporter_key(raw_key: str, *, db_path: str | None = None) -> None:
    """Encrypt and store a validated Supporter Key in ``schema_meta``."""
    path = _path(db_path)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sealed = encrypt(raw_key.strip(), db_path=path)
    async with connect_db(path) as db:
        await set_meta_value(db, SUPPORTER_KEY_META_KEY, sealed)
        await db.commit()
    invalidate_supporter_cache(path)


async def clear_supporter_key(*, db_path: str | None = None) -> None:
    """Remove any stored Supporter Key from ``schema_meta``."""
    path = _path(db_path)
    if not Path(path).exists():
        invalidate_supporter_cache(path)
        return
    async with connect_db(path) as db:
        async with db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_meta'"
        ) as cursor:
            if await cursor.fetchone() is None:
                invalidate_supporter_cache(path)
                return
        await db.execute("DELETE FROM schema_meta WHERE key = ?", (SUPPORTER_KEY_META_KEY,))
        await db.commit()
    invalidate_supporter_cache(path)


async def save_supporter_show_header(show: bool, *, db_path: str | None = None) -> None:
    """Persist the supporter badge visibility preference in ``schema_meta``."""
    path = _path(db_path)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    async with connect_db(path) as db:
        await set_meta_value(db, SUPPORTER_SHOW_HEADER_META_KEY, "true" if show else "false")
        await db.commit()
    invalidate_supporter_cache(path)


async def resolve_supporter_state(
    *,
    db_path: str | None = None,
    public_keys: Sequence[bytes] | None = None,
) -> dict[str, Any]:
    """Resolve current supporter status with saved-DB > environment precedence."""
    path = _path(db_path)
    stored_key, stored_show_header, store_ok = await _read_supporter_meta(path)
    env_show_header = config.env_flag("STATS_SUPPORTER_SHOW_HEADER", default=True)
    show_in_header = _parse_bool_flag(stored_show_header, default=env_show_header)

    env_raw = (os.getenv("STATS_SUPPORTER_KEY") or "").strip() or None
    db_raw: str | None = None
    db_corrupt = False

    if stored_key is not None:
        if is_encrypted(stored_key):
            try:
                secret_key = read_key_if_present(path)
            except SecretBoxError:
                secret_key = None
            if secret_key is None:
                db_corrupt = True
            else:
                try:
                    plain = decrypt(stored_key, secret_key, db_path=path).strip()
                    db_raw = plain or None
                    if db_raw is None:
                        db_corrupt = True
                except SecretBoxError:
                    db_corrupt = True
        elif stored_key.strip():
            db_corrupt = True

    origin: Origin
    active_raw: str | None
    if db_corrupt:
        active_raw = None
        origin = "db"
    elif db_raw is not None:
        active_raw = db_raw
        origin = "db"
    elif env_raw is not None:
        active_raw = env_raw
        origin = "env"
    else:
        active_raw = None
        origin = "none"

    can_edit = True
    can_clear = db_raw is not None or db_corrupt

    if db_corrupt:
        _warn_invalid_once("db", "<corrupt>")
        return {
            "active": False,
            "status": "invalid",
            "tier": None,
            "issued_at": None,
            "key_preview": None,
            "order_preview": None,
            "origin": "db",
            "env_configured": env_raw is not None,
            "can_edit": can_edit,
            "can_clear": can_clear,
            "show_in_header": show_in_header,
            "_store_ok": store_ok,
        }

    if active_raw is None:
        return {
            "active": False,
            "status": "inactive",
            "tier": None,
            "issued_at": None,
            "key_preview": None,
            "order_preview": None,
            "origin": "none",
            "env_configured": env_raw is not None,
            "can_edit": can_edit,
            "can_clear": can_clear,
            "show_in_header": show_in_header,
            "_store_ok": store_ok,
        }

    payload, _err = validate_supporter_key(active_raw, public_keys=public_keys)
    if payload is None:
        _warn_invalid_once(origin, active_raw)
        return {
            "active": False,
            "status": "invalid",
            "tier": None,
            "issued_at": None,
            "key_preview": None,
            "order_preview": None,
            "origin": origin,
            "env_configured": env_raw is not None,
            "can_edit": can_edit,
            "can_clear": can_clear,
            "show_in_header": show_in_header,
            "_store_ok": store_ok,
        }

    return {
        "active": True,
        "status": "active",
        "tier": payload.tier,
        "issued_at": payload.issued_at,
        "key_preview": mask_key(active_raw),
        "order_preview": mask_order_id(payload.order_id),
        "origin": origin,
        "env_configured": env_raw is not None,
        "can_edit": can_edit,
        "can_clear": can_clear,
        "show_in_header": show_in_header,
        "_store_ok": store_ok,
    }


def _public_supporter_document(state: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in state.items() if not k.startswith("_")}


async def about_supporter_summary(
    *,
    db_path: str | None = None,
    public_keys: Sequence[bytes] | None = None,
) -> dict[str, Any]:
    """Minimal non-sensitive supporter summary exposed on GET /api/about."""
    path = _path(db_path)
    abs_path = os.path.abspath(path)
    keys = TRUSTED_PUBLIC_KEYS if public_keys is None else tuple(public_keys)
    cache_key = (
        abs_path,
        os.getenv("STATS_SUPPORTER_KEY"),
        os.getenv("STATS_SUPPORTER_SHOW_HEADER"),
        keys,
        _file_stat(Path(abs_path)),
        _file_stat(Path(abs_path + "-wal")),
        _file_stat(key_path(abs_path)),
    )
    with _ABOUT_CACHE_GUARD:
        cached = _ABOUT_SUMMARY_CACHE.get(cache_key)
        if cached is not None:
            return dict(cached)

    state = await resolve_supporter_state(db_path=path, public_keys=public_keys)
    summary = {
        "active": state["active"],
        "tier": state["tier"],
        "issued_at": state["issued_at"],
        "show_in_header": state["show_in_header"],
    }
    with _ABOUT_CACHE_GUARD:
        if len(_ABOUT_SUMMARY_CACHE) >= 32:
            _ABOUT_SUMMARY_CACHE.clear()
        _ABOUT_SUMMARY_CACHE[cache_key] = dict(summary)
    return summary


async def settings_supporter_document(
    *,
    db_path: str | None = None,
    public_keys: Sequence[bytes] | None = None,
) -> dict[str, Any]:
    """Full masked supporter status exposed on admin supporter endpoints."""
    state = await resolve_supporter_state(db_path=db_path, public_keys=public_keys)
    return _public_supporter_document(state)


async def log_startup_notice(
    *,
    db_path: str | None = None,
    public_keys: Sequence[bytes] | None = None,
) -> bool:
    """Emit one quiet MIT / voluntary support log line at startup when unactivated."""
    state = await resolve_supporter_state(db_path=db_path, public_keys=public_keys)
    if not state.get("_store_ok", True) or state["status"] != "inactive":
        return False
    msg = (
        "Navidrome Stat is free and MIT open source (zero telemetry). "
        f"Support independent maintenance: {SUPPORT_URL}"
    )
    uvicorn_log = logging.getLogger("uvicorn.error")
    uvicorn_parent = logging.getLogger("uvicorn")
    if (uvicorn_log.handlers or uvicorn_parent.handlers) and uvicorn_log.isEnabledFor(logging.INFO):
        uvicorn_log.info(msg)
    else:
        _LOG.info(msg)
    return True
