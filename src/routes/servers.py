"""Navidrome connection management: source fallback config and server CRUD."""

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from src import config
from src.artist_backfill import (
    apply_artist_backfill,
    count_missing_artist_credits,
    preview_artist_backfill,
)
from src.artist_metadata import ArtistMetadataResolver
from src.client import NavidromeClient
from src.collectors import (
    CollectorApplyError,
    apply_collector_runtime_or_rollback,
    backfill_runner,
)
from src.connection_diagnostics import probe_connection
from src.database import (
    delete_server,
    get_server,
    list_servers,
    save_server,
)
from src.runtime_state import runtime_state
from src.schemas import (
    ArtistBackfillRequest,
    ArtistBackfillRunResponse,
    ArtistBackfillStatusResponse,
    ServerRequest,
    ServerResponse,
    ServerTestResponse,
    SourceConfigResponse,
    SourceConfigUpdate,
    SourceTestRequest,
    SourceTestResponse,
)
from src.server_registry import get_server_raw_password
from src.source_config import (
    credentials_for_source,
    get_saved_source_config,
    has_full_config,
    redacted_view,
    replace_saved_source_config,
    resolve_source_config,
    validate_source_url,
)
from src.stats_service import playback_mutation_lock, server_mutation_lock, stats_service

logger = logging.getLogger(__name__)
router = APIRouter()


def _clean_playlist_id(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


@router.post("/api/servers/{server_id}/backfill/run")
async def api_server_backfill_run(server_id: str):
    """Run one importer sync against the server's configured smart playlist."""
    server = await get_server(server_id)
    if server is None or not server.get("enabled", True):
        raise HTTPException(status_code=404, detail="Server not found")
    if not server.get("backfill_playlist_id"):
        raise HTTPException(
            status_code=409,
            detail="No backfill playlist configured for this server",
        )
    try:
        result = await backfill_runner.run_once(server)
    except Exception as exc:
        logger.error("Manual backfill run failed (type=%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Backfill run failed") from exc
    return result


@router.get("/api/source/config", response_model=SourceConfigResponse)
async def api_source_config_get():
    """Return the effective source configuration without its password."""
    saved = await get_saved_source_config()
    config = resolve_source_config(overrides=None, saved=saved)
    view = redacted_view(config)
    return SourceConfigResponse(**view)


@router.put("/api/source/config", response_model=SourceConfigResponse)
async def api_source_config_put(body: SourceConfigUpdate):
    """Save fallback source settings; environment variables retain priority."""
    if body.url is not None:
        body.url = validate_source_url(body.url)
    if body.username is not None and not body.username.strip():
        raise HTTPException(status_code=422, detail="username must not be empty")

    async with server_mutation_lock():
        saved = await get_saved_source_config()
        new_url = body.url if body.url is not None else saved.get("url")
        new_user = body.username if body.username is not None else saved.get("user")
        if not new_url or not new_user:
            raise HTTPException(status_code=422, detail="url and username are required")
        new_password = body.password or saved.get("password")

        try:
            await replace_saved_source_config(
                url=new_url,
                user=new_user,
                password=new_password,
            )
        except Exception as exc:
            logger.error("Source config persist failed")
            raise HTTPException(
                status_code=503,
                detail="Failed to save source config",
            ) from exc

        updated = await get_saved_source_config()
        config = resolve_source_config(overrides=None, saved=updated)
        try:
            await apply_collector_runtime_or_rollback(
                lambda: replace_saved_source_config(
                    url=saved.get("url"),
                    user=saved.get("user"),
                    password=saved.get("password"),
                )
            )
        except CollectorApplyError as exc:
            raise HTTPException(
                status_code=503,
                detail="Saved configuration could not be applied",
            ) from exc
        view = redacted_view(config)
        return SourceConfigResponse(**view)


@router.post("/api/source/test", response_model=SourceTestResponse)
async def api_source_test(body: SourceTestRequest):
    """Test source connectivity without persisting or echoing credentials."""
    saved = await get_saved_source_config()
    overrides = {
        "url": body.url,
        "user": body.username,
        "password": body.password,
    }
    config = resolve_source_config(overrides=overrides, saved=saved)
    if not has_full_config(config):
        return SourceTestResponse(
            ok=False,
            message="Configuration is incomplete",
            category="incomplete",
        )

    test_client = NavidromeClient(
        url=config["url"],
        user=config["user"],
        password=config["password"],
    )
    try:
        result = await probe_connection(test_client)
    finally:
        try:
            await test_client.close()
        except Exception:
            logger.error("Failed to close test NavidromeClient")
    return SourceTestResponse(
        **result,
        message="Connection succeeded" if result["ok"] else "Connection test failed",
    )


def _server_view(server: dict) -> ServerResponse:
    snapshot = runtime_state.collector_snapshot(server["id"])
    seconds_since_last_poll = None
    seconds_since_last_success = None
    retry_in_seconds = None
    now = datetime.now(timezone.utc)
    if snapshot["last_poll_at"] is not None:
        seconds_since_last_poll = max(
            0,
            int(
                (
                    now - snapshot["last_poll_at"]
                ).total_seconds()
            ),
        )
    if snapshot["last_success_at"] is not None:
        seconds_since_last_success = max(
            0,
            int((now - snapshot["last_success_at"]).total_seconds()),
        )
    if snapshot["retry_at"] is not None:
        retry_in_seconds = max(0, int((snapshot["retry_at"] - now).total_seconds()))
    return ServerResponse(
        id=server["id"], display_name=server["display_name"], url=server["url"],
        username=server["username"],
        password_configured=bool(server.get("password_configured") or server.get("password")),
        enabled=bool(server.get("enabled", True)),
        backfill_playlist_id=server.get("backfill_playlist_id"),
        backfill_summary=snapshot.get("backfill"),
        runtime_status=snapshot["status"],
        last_poll_ok=snapshot["last_poll_ok"],
        seconds_since_last_poll=seconds_since_last_poll,
        seconds_since_last_success=seconds_since_last_success,
        last_error_category=snapshot.get("last_error_category"),
        last_upstream_error_code=snapshot.get("last_upstream_error_code"),
        retry_in_seconds=retry_in_seconds,
        song_history_ready=snapshot.get("song_history"),
    )


@router.get("/api/servers", response_model=list[ServerResponse])
async def api_servers_get():
    return [_server_view(server) for server in await list_servers(include_secrets=False)]


@router.post("/api/servers", response_model=ServerResponse)
async def api_servers_create(body: ServerRequest):
    if not body.display_name.strip() or not body.username.strip():
        raise HTTPException(status_code=422, detail="display_name and username are required")
    url = validate_source_url(body.url)
    if not body.password:
        raise HTTPException(status_code=422, detail="password is required")
    server = {"id": uuid.uuid4().hex, "display_name": body.display_name.strip(), "url": url,
              "username": body.username.strip(), "password": body.password, "enabled": body.enabled,
              "backfill_playlist_id": _clean_playlist_id(body.backfill_playlist_id)}
    async with server_mutation_lock():
        await stats_service.create_server(server)
        try:
            await apply_collector_runtime_or_rollback(
                lambda: delete_server(server["id"])
            )
        except CollectorApplyError as exc:
            raise HTTPException(
                status_code=503,
                detail="Saved configuration could not be applied",
            ) from exc
        return _server_view(server)


@router.put("/api/servers/{server_id}", response_model=ServerResponse)
async def api_servers_update(server_id: str, body: ServerRequest):
    if not body.display_name.strip() or not body.username.strip():
        raise HTTPException(
            status_code=422,
            detail="display_name and username are required",
        )
    url = validate_source_url(body.url)
    async with server_mutation_lock():
        existing = await get_server(server_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Server not found")
        raw_ciphertext = await get_server_raw_password(server_id)
        server = {"id": server_id, "display_name": body.display_name.strip(), "url": url,
                  "username": body.username.strip(), "password": body.password or existing["password"],
                  "enabled": body.enabled,
                  "backfill_playlist_id": _clean_playlist_id(body.backfill_playlist_id)}
        if not body.password and not existing["password"] and raw_ciphertext is not None:
            await save_server(server, raw_password=raw_ciphertext)
            await stats_service.invalidate()
        else:
            await stats_service.update_server(server)
        try:
            await apply_collector_runtime_or_rollback(
                lambda: save_server(existing, raw_password=raw_ciphertext)
                if raw_ciphertext is not None
                else save_server(existing)
            )
        except CollectorApplyError as exc:
            raise HTTPException(
                status_code=503,
                detail="Saved configuration could not be applied",
            ) from exc
        return _server_view(server)


@router.delete("/api/servers/{server_id}")
async def api_servers_delete(server_id: str):
    async with server_mutation_lock():
        existing = await get_server(server_id)
        raw_ciphertext = await get_server_raw_password(server_id) if existing else None
        if not existing or not await stats_service.remove_server(server_id):
            raise HTTPException(status_code=404, detail="Server not found")
        try:
            await apply_collector_runtime_or_rollback(
                lambda: save_server(existing, raw_password=raw_ciphertext)
                if raw_ciphertext is not None
                else save_server(existing)
            )
        except CollectorApplyError as exc:
            raise HTTPException(
                status_code=503,
                detail="Saved configuration could not be applied",
            ) from exc
        return {"status": "ok"}


@router.post("/api/servers/{server_id}/test", response_model=ServerTestResponse)
async def api_servers_test(server_id: str, body: ServerRequest | None = None):
    server = await get_server(server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="Server not found")
    config = body or ServerRequest(
        display_name=server["display_name"],
        url=server["url"],
        username=server["username"],
    )
    if not config.username.strip():
        raise HTTPException(status_code=422, detail="username is required")
    url = validate_source_url(config.url)
    password = config.password or server["password"]
    test_client = NavidromeClient(
        url=url,
        user=config.username.strip(),
        password=password,
    )
    try:
        result = await probe_connection(test_client)
    finally:
        try:
            await test_client.close()
        except Exception:
            logger.error("Failed to close test NavidromeClient")
    return ServerTestResponse(
        **result,
        message="Connection succeeded" if result["ok"] else "Connection test failed",
    )


@router.get(
    "/api/servers/{server_id}/artist-backfill",
    response_model=ArtistBackfillStatusResponse,
)
async def api_server_artist_backfill_status(server_id: str):
    """Count tracks and rows for a server still missing structured artist credits."""
    if server_id != "legacy":
        server = await get_server(server_id, include_secrets=False)
        if server is None:
            raise HTTPException(status_code=404, detail="Server not found")
    return await count_missing_artist_credits(config.DATABASE_PATH, server_id)


@router.post(
    "/api/servers/{server_id}/artist-backfill",
    response_model=ArtistBackfillRunResponse,
)
async def api_server_artist_backfill_run(
    server_id: str,
    body: ArtistBackfillRequest,
):
    """Preview or apply missing structured artist credits online without stopping the app."""
    if server_id == "legacy":
        creds = await credentials_for_source("legacy")
        if creds is None:
            raise HTTPException(
                status_code=409,
                detail="Incomplete credentials for legacy source",
            )
    else:
        server = await get_server(server_id, include_secrets=True)
        if server is None:
            raise HTTPException(status_code=404, detail="Server not found")
        if not all((server.get("url"), server.get("username"), server.get("password"))):
            raise HTTPException(
                status_code=409,
                detail="Incomplete credentials for this server",
            )
        creds = {
            "url": server["url"],
            "user": server["username"],
            "password": server["password"],
        }

    client = NavidromeClient(
        url=creds["url"],
        user=creds["user"],
        password=creds["password"],
    )
    try:
        preview = await preview_artist_backfill(
            config.DATABASE_PATH,
            server_id,
            ArtistMetadataResolver(client),
            limit=body.limit,
            after_track_id=body.after_track_id,
        )
        updated: dict[str, int] | None = None
        if body.apply:
            if preview["changes"]:
                async with playback_mutation_lock():
                    updated = await apply_artist_backfill(config.DATABASE_PATH, preview)
                await stats_service.invalidate()
            else:
                updated = {"history_rows": 0, "attempt_rows": 0}
        return {
            **preview,
            "mode": "apply" if body.apply else "preview",
            "updated": updated,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Online artist backfill failed (type=%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Artist backfill failed") from exc
    finally:
        try:
            await client.close()
        except Exception:
            logger.error("Failed to close artist backfill NavidromeClient")
