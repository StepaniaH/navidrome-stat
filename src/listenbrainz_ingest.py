"""Validate ListenBrainz submissions and normalize stored listen events."""

from __future__ import annotations

import hashlib
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from typing import Any, Literal

from src.artist_credits import normalize_artists

LISTENBRAINZ_MAX_PAYLOAD_BYTES = 10_240_000
LISTENBRAINZ_MAX_LISTENS = 1_000
LISTENBRAINZ_MIN_TIMESTAMP = 1_033_430_400
LISTENBRAINZ_MAX_DURATION_SEC = 7 * 86_400
LISTENBRAINZ_PLAYING_NOW_MAX_ENTRIES = 256
LISTENBRAINZ_PLAYING_NOW_MIN_TTL_SEC = 300


@dataclass(frozen=True, slots=True)
class ListenBrainzIngestConfig:
    token: str
    username: str | None
    source_id: str
    source_name: str


@dataclass(frozen=True, slots=True)
class ParsedSubmission:
    listen_type: Literal["single", "import", "playing_now"]
    events: tuple[dict[str, Any], ...]
    playing_now: dict[str, Any] | None = None


class ListenBrainzPlayingNowStore:
    """Bounded in-memory TTL store for ListenBrainz playing_now updates."""

    def __init__(self, max_entries: int = LISTENBRAINZ_PLAYING_NOW_MAX_ENTRIES) -> None:
        self._max_entries = max_entries
        self._entries: OrderedDict[tuple[str, str], tuple[float, dict[str, Any]]] = OrderedDict()
        self._lock = threading.Lock()

    def _purge_expired_locked(self, now: float) -> None:
        expired = [key for key, (expires, _entry) in self._entries.items() if expires <= now]
        for key in expired:
            self._entries.pop(key, None)

    def set(self, entry: dict[str, Any]) -> None:
        source_id = str(entry.get("source_id") or "listenbrainz")
        username = str(entry.get("username") or "")
        if not username:
            return
        duration = entry.get("duration_sec")
        ttl = max(
            (int(duration) + 30) if isinstance(duration, (int, float)) and duration > 0 else 0,
            LISTENBRAINZ_PLAYING_NOW_MIN_TTL_SEC,
        )
        now = time.monotonic()
        key = (source_id, username)
        with self._lock:
            self._purge_expired_locked(now)
            self._entries[key] = (now + ttl, dict(entry))
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def clear(
        self,
        source_id: str,
        username: str,
        *,
        track_id: str | None = None,
        title: str | None = None,
        artist: str | None = None,
        played_at: datetime | None = None,
    ) -> None:
        key = (source_id, username)
        with self._lock:
            existing = self._entries.get(key)
            if existing is None:
                return
            if track_id is None and title is None and artist is None and played_at is None:
                self._entries.pop(key, None)
                return
            _expires, current = existing
            current_track_id = str(current.get("track_id") or "").strip()
            incoming_track_id = str(track_id or "").strip()
            current_explicit = bool(
                current_track_id and not current_track_id.startswith("listenbrainz:")
            )
            incoming_explicit = bool(
                incoming_track_id and not incoming_track_id.startswith("listenbrainz:")
            )
            if current_explicit and incoming_explicit:
                if current_track_id == incoming_track_id:
                    self._entries.pop(key, None)
                    return
                different_recording = True
            else:
                different_recording = False
            if not different_recording:
                same_track = (
                    title is not None
                    and artist is not None
                    and str(current.get("title") or "").strip().casefold() == title.strip().casefold()
                    and str(current.get("artist") or "").strip().casefold() == artist.strip().casefold()
                )
                if same_track:
                    self._entries.pop(key, None)
                    return
            stored_at = current.get("first_seen_at")
            if (
                played_at is not None
                and isinstance(stored_at, datetime)
                and stored_at <= played_at
            ):
                self._entries.pop(key, None)

    def clear_user(self, username: str) -> None:
        with self._lock:
            keys = [key for key in self._entries if key[1] == username]
            for key in keys:
                self._entries.pop(key, None)

    def active(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            self._purge_expired_locked(now)
            return [dict(entry) for _expires, entry in self._entries.values()]

    def reset(self) -> None:
        with self._lock:
            self._entries.clear()


playing_now_store = ListenBrainzPlayingNowStore()


def _env_text(name: str) -> str | None:
    raw = os.getenv(name)
    if raw is None:
        return None
    value = raw.strip()
    return value or None


def load_ingest_config() -> ListenBrainzIngestConfig | None:
    """Load the optional receiver identity; token presence enables the route."""

    token = _env_text("LISTENBRAINZ_INGEST_TOKEN")
    if token is None:
        return None
    username = _env_text("LISTENBRAINZ_INGEST_USERNAME")
    source_id = _env_text("LISTENBRAINZ_INGEST_SOURCE_ID") or "listenbrainz"
    source_name = _env_text("LISTENBRAINZ_INGEST_SOURCE_NAME") or "ListenBrainz receiver"
    if username is not None and len(username) > 128:
        raise RuntimeError("LISTENBRAINZ_INGEST_USERNAME must be at most 128 characters")
    if len(source_id) > 128:
        raise RuntimeError("LISTENBRAINZ_INGEST_SOURCE_ID must be at most 128 characters")
    if len(source_name) > 256:
        raise RuntimeError("LISTENBRAINZ_INGEST_SOURCE_NAME must be at most 256 characters")
    return ListenBrainzIngestConfig(
        token=token,
        username=username,
        source_id=source_id,
        source_name=source_name,
    )


def _required_text(value: Any, field: str, *, max_length: int = 1_024) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    normalized = value.strip()
    if len(normalized) > max_length:
        raise ValueError(f"{field} must be at most {max_length} characters")
    return normalized


def _optional_text(value: Any, *, max_length: int = 1_024) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if not normalized:
        return None
    return normalized[:max_length]


def _resolve_event_username(item: dict[str, Any], config: ListenBrainzIngestConfig) -> str:
    if config.username is not None:
        return config.username
    raw = item.get("user_name")
    if not isinstance(raw, str) or not raw.strip() or len(raw.strip()) > 128:
        raise ValueError("user_name is required when LISTENBRAINZ_INGEST_USERNAME is not set")
    return raw.strip()


def _parse_duration_sec(additional: dict[str, Any]) -> int | None:
    duration_ms = additional.get("duration_ms")
    if (
        not isinstance(duration_ms, bool)
        and isinstance(duration_ms, (int, float))
        and isfinite(duration_ms)
        and duration_ms > 0
    ):
        sec = round(duration_ms / 1000)
        return max(1, min(int(sec), LISTENBRAINZ_MAX_DURATION_SEC))
    duration = additional.get("duration")
    if (
        not isinstance(duration, bool)
        and isinstance(duration, (int, float))
        and isfinite(duration)
        and duration > 0
    ):
        sec = round(duration)
        return max(1, min(int(sec), LISTENBRAINZ_MAX_DURATION_SEC))
    return None


def _track_identity(artist: str, title: str, additional: dict[str, Any]) -> str:
    recording_mbid = _optional_text(additional.get("recording_mbid"), max_length=128)
    if recording_mbid:
        return f"mbid:{recording_mbid}"
    recording_msid = _optional_text(additional.get("recording_msid"), max_length=128)
    if recording_msid:
        return f"msid:{recording_msid}"
    digest = hashlib.sha256(
        f"{artist.casefold()}\0{title.casefold()}".encode("utf-8")
    ).hexdigest()
    return f"listenbrainz:{digest[:32]}"


def _submitted_artists(
    metadata: dict[str, Any],
    additional: dict[str, Any],
) -> list[dict]:
    names = additional.get("artist_names")
    if isinstance(names, list):
        mbids = additional.get("artist_mbids")
        # Pair before filtering so an invalid name cannot shift the remaining IDs.
        paired = isinstance(mbids, list) and len(mbids) == len(names)
        from_names = normalize_artists([
            {"name": name, "id": mbids[index] if paired else None}
            for index, name in enumerate(names[:64])
        ])
        if from_names:
            return from_names

    mbid_mapping = metadata.get("mbid_mapping")
    if isinstance(mbid_mapping, dict):
        mapped = mbid_mapping.get("artists")
        if isinstance(mapped, list):
            return normalize_artists([
                {
                    "name": entry.get("artist_credit_name") or entry.get("name"),
                    "id": entry.get("artist_mbid") or entry.get("id"),
                }
                for entry in mapped[:64]
                if isinstance(entry, dict)
            ])
    return []


def _event_key(
    *,
    config: ListenBrainzIngestConfig,
    username: str,
    listened_at: int,
    artist: str,
    title: str,
    track_id: str,
    album: str | None,
    album_id: str | None,
    version: str = "listenbrainz-v2",
) -> str:
    material = "\0".join(
        (
            version,
            config.source_id,
            username,
            str(listened_at),
            artist.casefold(),
            title.casefold(),
            track_id.casefold(),
            album.casefold() if album else "",
            album_id.casefold() if album_id else "",
        )
    )
    return f"lb:{hashlib.sha256(material.encode('utf-8')).hexdigest()}"


def _parse_event(
    item: Any,
    *,
    config: ListenBrainzIngestConfig,
    now_epoch: int,
) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ValueError("each payload entry must be an object")
    listened_at = item.get("listened_at")
    if isinstance(listened_at, bool) or not isinstance(listened_at, int):
        raise ValueError("listened_at must be an integer Unix timestamp")
    if not LISTENBRAINZ_MIN_TIMESTAMP <= listened_at <= now_epoch + 86_400:
        raise ValueError("listened_at is outside the supported timestamp range")
    username = _resolve_event_username(item, config)
    metadata = item.get("track_metadata")
    if not isinstance(metadata, dict):
        raise ValueError("track_metadata must be an object")
    artist = _required_text(metadata.get("artist_name"), "artist_name")
    title = _required_text(metadata.get("track_name"), "track_name")
    album = _optional_text(metadata.get("release_name"))
    additional = metadata.get("additional_info") or {}
    if not isinstance(additional, dict):
        raise ValueError("additional_info must be an object")
    client_name = _optional_text(
        additional.get("media_player") or additional.get("submission_client"),
        max_length=256,
    )
    artist_mbids = additional.get("artist_mbids")
    artists = _submitted_artists(metadata, additional)
    artist_id = None
    if isinstance(artist_mbids, list) and len(artist_mbids) == 1 and len(artists) <= 1:
        artist_id = _optional_text(artist_mbids[0], max_length=128)
    if artist_id is None and len(artists) == 1:
        artist_id = artists[0].get("id")
    track_id = _track_identity(artist, title, additional)
    album_id = _optional_text(additional.get("release_mbid"), max_length=128)
    duration_sec = _parse_duration_sec(additional)
    played_at = datetime.fromtimestamp(listened_at, tz=timezone.utc).isoformat(
        timespec="seconds"
    )
    event_key = _event_key(
        config=config,
        username=username,
        listened_at=listened_at,
        artist=artist,
        title=title,
        track_id=track_id,
        album=album,
        album_id=album_id,
        version="listenbrainz-v2",
    )
    legacy_v1_folded = _event_key(
        config=config,
        username=username.casefold(),
        listened_at=listened_at,
        artist=artist,
        title=title,
        track_id=track_id,
        album=album,
        album_id=album_id,
        version="listenbrainz-v1",
    )
    legacy_v1_exact = _event_key(
        config=config,
        username=username,
        listened_at=listened_at,
        artist=artist,
        title=title,
        track_id=track_id,
        album=album,
        album_id=album_id,
        version="listenbrainz-v1",
    )
    legacy_keys = (
        (legacy_v1_folded,)
        if legacy_v1_exact == legacy_v1_folded
        else (legacy_v1_folded, legacy_v1_exact)
    )
    event: dict[str, Any] = {
        "external_event_key": event_key,
        "legacy_external_event_key": legacy_v1_folded,
        "legacy_external_event_keys": legacy_keys,
        "played_at": played_at,
        "username": username,
        "client_name": client_name,
        "track_id": track_id,
        "title": title,
        "artist": artist,
        "artist_id": artist_id,
        "artists": artists or None,
        "album": album,
        "album_id": album_id,
        "is_transcoding": None,
        "listen_duration_sec": duration_sec,
        "duration_confidence": "reported" if duration_sec is not None else "unknown",
        "source": "listenbrainz",
        "source_id": config.source_id,
        "source_name": config.source_name,
    }
    return event


def parse_submission(
    payload: Any,
    config: ListenBrainzIngestConfig,
    *,
    now: datetime | None = None,
) -> ParsedSubmission:
    """Validate one protocol payload and normalize permanent listens."""

    if not isinstance(payload, dict):
        raise ValueError("request body must be a JSON object")
    listen_type = payload.get("listen_type")
    if listen_type not in {"single", "import", "playing_now"}:
        raise ValueError("listen_type must be single, import, or playing_now")
    listens = payload.get("payload")
    if not isinstance(listens, list) or not listens:
        raise ValueError("payload must contain at least one listen")
    if len(listens) > LISTENBRAINZ_MAX_LISTENS:
        raise ValueError(f"payload must contain at most {LISTENBRAINZ_MAX_LISTENS} listens")
    if listen_type in {"single", "playing_now"} and len(listens) != 1:
        raise ValueError(f"{listen_type} payload must contain exactly one listen")
    moment = now or datetime.now(timezone.utc)
    if listen_type == "playing_now":
        item = listens[0]
        if not isinstance(item, dict) or not isinstance(item.get("track_metadata"), dict):
            raise ValueError("playing_now track_metadata must be an object")
        if "listened_at" in item:
            raise ValueError("playing_now must not include listened_at")
        username = _resolve_event_username(item, config)
        metadata = item["track_metadata"]
        artist = _required_text(metadata.get("artist_name"), "artist_name")
        title = _required_text(metadata.get("track_name"), "track_name")
        album = _optional_text(metadata.get("release_name"))
        additional = metadata.get("additional_info") or {}
        if not isinstance(additional, dict):
            raise ValueError("additional_info must be an object")
        client_name = _optional_text(
            additional.get("media_player") or additional.get("submission_client"),
            max_length=256,
        )
        track_id = _track_identity(artist, title, additional)
        duration_sec = _parse_duration_sec(additional)
        return ParsedSubmission(
            listen_type="playing_now",
            events=(),
            playing_now={
                "username": username,
                "title": title,
                "artist": artist,
                "album": album,
                "client_name": client_name,
                "track_id": track_id,
                "source_id": config.source_id,
                "source_name": config.source_name,
                "duration_sec": duration_sec,
                "first_seen_at": moment,
            },
        )

    now_epoch = int(moment.timestamp())
    return ParsedSubmission(
        listen_type=listen_type,
        events=tuple(
            _parse_event(item, config=config, now_epoch=now_epoch) for item in listens
        ),
    )
