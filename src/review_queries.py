"""Calendar-year and calendar-month listening review queries.

Window predicates come from :mod:`src.windows`; top lists reuse the ranking
queries in :mod:`src.stats_queries` so review and dashboard rankings share
one metric implementation.
"""

import time
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone

import aiosqlite

from src import config
from src.artist_credits import artist_query_source
from src.core_types import (
    DurationQuality,
    combine_duration_qualities,
)
from src.review_highlights import review_highlights
from src.runtime_state import runtime_state
from src.schema import LEGACY_SOURCE_ID
from src.sqlite import connect_db, read_snapshot
from src.stats_queries import get_top_albums, get_top_artists, get_top_tracks
from src.stats_query_overview import (
    compute_separate_top5_artist_share_pct,
    compute_top5_artist_share_pct,
    count_short_plays,
    count_unique_albums,
    count_unique_artists,
)
from src.stats_query_rankings import (
    _ALBUM_UNIQUE_TRACKS_SQL,
    _ARTIST_UNIQUE_TRACKS_SQL,
    _album_match_sql,
    _artist_provenance_expr,
    _artist_provenance_sql,
    _source_match_sql,
    _unpack_artist_provenance,
)
from src.stats_read_repository import QUERY_BUDGET_SECONDS
from src.windows import (
    TIMEZONE_DEFAULT,
    _date_window_bounds,
    _played_at_to_local_datetime,
    _source_predicate,
    _username_predicate,
    _utc_epoch,
    _window_predicate,
    bucket_straddles_offset_transition,
    resolve_timezone,
    whole_hour_bucket_seconds,
)

_QUALITY_BY_CODE: tuple[DurationQuality, ...] = (
    "unknown",
    "lower_bound",
    "estimated",
    "reported",
)


def _path(db_path: str | None = None) -> str:
    return config.DATABASE_PATH if db_path is None else db_path


def current_review_year(timezone_name: str = TIMEZONE_DEFAULT) -> int:
    """Return the current local calendar year clamped to supported review bounds."""
    tz = resolve_timezone(timezone_name)
    return max(1970, min(2075, datetime.now(tz).year))


async def _recorded_years(
    db: aiosqlite.Connection,
    identity_pred: str,
    identity_params: list,
    *,
    tz,
) -> list[int]:
    """Return distinct local calendar years with >= 1 play in scoped history, descending."""
    years: set[int] = set()
    tz_obj = timezone.utc if getattr(tz, "key", None) == "UTC" else tz
    async with db.execute(
        f"""
        SELECT
            (SELECT MIN(played_at_epoch)
             FROM play_history
             WHERE ({identity_pred}) AND played_at_epoch IS NOT NULL),
            (SELECT MAX(played_at_epoch)
             FROM play_history
             WHERE ({identity_pred}) AND played_at_epoch IS NOT NULL)
        """,
        identity_params * 2,
    ) as cursor:
        min_epoch, max_epoch = await cursor.fetchone()
    if min_epoch is not None and max_epoch is not None:
        try:
            min_year = datetime.fromtimestamp(int(min_epoch), tz_obj).year
            max_year = datetime.fromtimestamp(int(max_epoch), tz_obj).year
        except (OSError, OverflowError, ValueError):
            min_year = max_year = None
        if min_year is not None and max_year is not None:
            years.add(min_year)
            years.add(max_year)
            for cand_year in range(min_year + 1, max_year):
                if cand_year in years:
                    continue
                try:
                    y_start_str, y_end_str = _date_window_bounds(
                        date(cand_year, 1, 1),
                        date(cand_year, 12, 31),
                        tz,
                    )
                except (OverflowError, ValueError):
                    continue
                y_start = _utc_epoch(y_start_str)
                y_end = _utc_epoch(y_end_str)
                async with db.execute(
                    f"""
                    SELECT 1 FROM play_history
                    WHERE ({identity_pred})
                      AND played_at_epoch >= ?
                      AND played_at_epoch < ?
                    LIMIT 1
                    """,
                    [*identity_params, y_start, y_end],
                ) as cursor:
                    if await cursor.fetchone() is not None:
                        years.add(cand_year)
    async with db.execute(
        f"""
        SELECT played_at
        FROM play_history
        WHERE ({identity_pred}) AND played_at_epoch IS NULL
        """,
        identity_params,
    ) as cursor:
        for (played_at,) in await cursor.fetchall():
            if played_at is not None:
                local = _played_at_to_local_datetime(played_at, tz)
                if local is not None:
                    years.add(local.year)
    return sorted(years, reverse=True)


_ALBUM_RUN_MAX_GAP_SEC = 2700
_ALBUM_RUN_MIN_PLAYS = 3


async def _scan_review_albums(
    db: aiosqlite.Connection,
    pred: str,
    params: list,
    *,
    username: str | None,
    metric: str,
    limit: int = 10,
) -> tuple[int, bool, bool, list[dict] | None]:
    """Single covering-index scan for unique_albums, alias/run flags, and plays top_albums."""
    if username is not None:
        return await count_unique_albums(db, pred, params, username=username), True, True, None

    async with db.execute(
        f"""
        SELECT source_id, album_id, album, artist,
               COUNT(*) AS play_count,
               MAX(played_at_epoch) AS latest_played_at_epoch,
               album_run_candidate(played_at_epoch) AS has_run_candidate
        FROM play_history INDEXED BY idx_play_history_source_album_id_epoch
        WHERE album IS NOT NULL AND album != '' AND ({pred})
        GROUP BY source_id, album_id, album, artist
        """,
        params,
    ) as cursor:
        raw_rows = await cursor.fetchall()

    aggregated: dict[tuple[str, str, str, str], list[int]] = {}
    has_alias = False
    has_run_candidate = False
    for s_id, aid, alb, art, play_count, latest_ep, run_cand in raw_rows:
        if run_cand:
            has_run_candidate = True
        norm_src = s_id if s_id else LEGACY_SOURCE_ID
        norm_aid = aid or ""
        if norm_aid:
            key = (norm_src, norm_aid, "", "")
        else:
            key = (norm_src, "", alb, art or "")
        cnt = int(play_count or 0)
        ep = int(latest_ep) if latest_ep is not None else -10**18
        existing = aggregated.get(key)
        if existing is None:
            aggregated[key] = [cnt, ep]
        else:
            # Multiple raw index groups collapsed into one album identity
            # (e.g. renamed album_id or legacy NULL vs '' album_id/artist/source_id).
            has_alias = True
            existing[0] += cnt
            if ep > existing[1]:
                existing[1] = ep

    unique_albums = len(aggregated)
    if metric != "plays":
        return unique_albums, has_alias, has_run_candidate, None
    if not aggregated:
        return 0, has_alias, has_run_candidate, []

    ranked_counts = sorted((val[0] for val in aggregated.values()), reverse=True)
    min_val = ranked_counts[min(limit, len(ranked_counts)) - 1]
    candidates = [
        (key, val[0], val[1])
        for key, val in aggregated.items()
        if len(aggregated) < limit or val[0] >= min_val
    ]

    all_legacy_candidates = all(key[1] == "" for key, _, _ in candidates)
    if all_legacy_candidates:
        candidates.sort(key=lambda item: (-item[1], item[0][2], item[0][3], item[0][0]))
        chosen = candidates[:limit]
        resolved_winners = []
        for (norm_src, aid_key, alb_key, art_key), count, latest_ep in chosen:
            src_sql, src_params = _source_match_sql(norm_src)
            album_sql, album_params = _album_match_sql(aid_key, alb_key, art_key)
            ep_param = None if latest_ep == -10**18 else latest_ep
            async with db.execute(
                f"""
                SELECT album, artist, NULLIF(album_id, '')
                FROM play_history
                WHERE played_at_epoch IS ? AND {src_sql} AND {album_sql}
                ORDER BY id DESC
                LIMIT 1
                """,
                [ep_param, *src_params, *album_params],
            ) as cursor:
                meta_row = await cursor.fetchone()
            alb_name = meta_row[0] if meta_row else alb_key
            art_name = meta_row[1] if meta_row else (art_key or None)
            alb_id = meta_row[2] if meta_row else None
            resolved_winners.append((
                alb_name, art_name, alb_id, norm_src, aid_key, alb_key, art_key, count,
            ))
    elif len(candidates) <= 50:
        resolved_all = []
        for (norm_src, aid_key, alb_key, art_key), count, latest_ep in candidates:
            src_sql, src_params = _source_match_sql(norm_src)
            album_sql, album_params = _album_match_sql(aid_key, alb_key, art_key)
            ep_param = None if latest_ep == -10**18 else latest_ep
            async with db.execute(
                f"""
                SELECT album, artist, NULLIF(album_id, '')
                FROM play_history
                WHERE played_at_epoch IS ? AND {src_sql} AND {album_sql}
                ORDER BY id DESC
                LIMIT 1
                """,
                [ep_param, *src_params, *album_params],
            ) as cursor:
                meta_row = await cursor.fetchone()
            if meta_row is None:
                continue
            resolved_all.append((
                meta_row[0], meta_row[1], meta_row[2], norm_src, aid_key, alb_key, art_key, count,
            ))
        resolved_all.sort(key=lambda item: (-item[7], item[0], item[1] or "", item[3]))
        resolved_winners = resolved_all[:limit]
    else:
        return unique_albums, has_alias, has_run_candidate, None

    top_albums = []
    for alb_name, art_name, alb_id, norm_src, aid_key, alb_key, art_key, count in resolved_winners:
        src_sql, src_params = _source_match_sql(norm_src)
        album_sql, album_params = _album_match_sql(aid_key, alb_key, art_key)
        async with db.execute(
            f"""
            SELECT COALESCE(SUM(listen_duration_sec), 0), {_ALBUM_UNIQUE_TRACKS_SQL}
            FROM play_history
            WHERE {src_sql} AND {album_sql} AND ({pred})
            """,
            [*src_params, *album_params, *params],
        ) as cursor:
            detail_row = await cursor.fetchone()
        top_albums.append({
            "album": alb_name,
            "name": alb_name,
            "artist": art_name,
            "album_id": alb_id,
            "cover_art_id": alb_id,
            "source_id": norm_src,
            "count": count,
            "total_listen_sec": int(detail_row[0] or 0),
            "value": count,
            "unique_tracks": int(detail_row[1] or 0),
        })
    return unique_albums, has_alias, has_run_candidate, top_albums


async def _count_album_session_runs(
    db: aiosqlite.Connection,
    pred: str,
    params: list,
    *,
    total_plays: int,
    username: str | None,
    has_album_id_alias: bool,
    has_run_candidate: bool,
) -> int:
    """Count distinct runs of >= 3 consecutive plays of one non-empty album (gap <= 45m)."""
    if total_plays < _ALBUM_RUN_MIN_PLAYS:
        return 0
    async with db.execute(
        """
        SELECT
            EXISTS(SELECT 1 FROM play_history WHERE source_id IS NULL LIMIT 1),
            EXISTS(SELECT 1 FROM play_history WHERE username IS NULL LIMIT 1)
        """
    ) as cursor:
        null_src, null_user = await cursor.fetchone()
    has_null_identity = bool(null_src or null_user)

    if username is None and not has_album_id_alias and not has_null_identity and not has_run_candidate:
        return 0

    if not has_null_identity and username is None:
        order_from = (
            "FROM play_history INDEXED BY idx_play_history_source_user_epoch "
            f"WHERE ({pred}) AND played_at_epoch IS NOT NULL "
            "ORDER BY source_id, username, played_at_epoch DESC"
        )
    elif not has_null_identity:
        order_from = (
            "FROM play_history "
            f"WHERE ({pred}) AND played_at_epoch IS NOT NULL "
            "ORDER BY source_id, username, played_at_epoch DESC"
        )
    else:
        order_from = (
            "FROM play_history "
            f"WHERE ({pred}) AND played_at_epoch IS NOT NULL "
            "ORDER BY COALESCE(source_id, 'legacy'), COALESCE(username, ''), played_at_epoch DESC"
        )

    runs = 0
    prev_stream: tuple[str, str] | None = None
    prev_album: tuple[str, ...] | None = None
    prev_ep = 0
    run_len = 0
    async with db.execute(
        f"SELECT source_id, username, played_at_epoch, album_id, album, artist {order_from}",
        params,
    ) as cursor:
        while True:
            batch = await cursor.fetchmany(8192)
            if not batch:
                break
            for s_id, uname, ep, aid, alb, art in batch:
                stream = (s_id or LEGACY_SOURCE_ID, uname or "")
                if not alb:
                    prev_stream = stream
                    prev_album = None
                    prev_ep = ep
                    run_len = 0
                    continue
                akey = ("id", aid) if aid else ("leg", alb, art or "")
                if (
                    stream == prev_stream
                    and akey == prev_album
                    and (prev_ep - ep) <= _ALBUM_RUN_MAX_GAP_SEC
                ):
                    run_len += 1
                    if run_len == _ALBUM_RUN_MIN_PLAYS:
                        runs += 1
                else:
                    run_len = 1
                prev_stream = stream
                prev_album = akey
                prev_ep = ep
    return runs


async def _yearly_monthly_leaders_and_unique_artists(
    db: aiosqlite.Connection,
    pred: str,
    params: list,
    *,
    year: int,
    tz,
    active_months: list[int],
    monthly_counts: list[int],
    monthly_listen_sec: list[int],
    metric: str,
    artist_mode: str,
    username: str | None,
    source_id: str | None,
    saw_null_epoch: bool,
) -> tuple[list[dict], int, list[dict] | None]:
    """Compute active-month #1 artists, distinct artist count, and plays top_artists."""
    if not active_months:
        return [], 0, []

    month_bounds: list[tuple[int, int, int]] = []
    for m in active_months:
        m_start_str, m_end_str = _date_window_bounds(
            date(year, m, 1),
            date(year, m, monthrange(year, m)[1]),
            tz,
        )
        month_bounds.append((m, _utc_epoch(m_start_str), _utc_epoch(m_end_str)))

    if (
        artist_mode == "combined"
        and metric == "plays"
        and username is None
        and not saw_null_epoch
    ):
        month_cols = ", ".join(
            "COUNT(*) FILTER (WHERE played_at_epoch >= ? AND played_at_epoch < ?)"
            for _ in month_bounds
        )
        bound_params = [val for _, s_ep, e_ep in month_bounds for val in (s_ep, e_ep)]
        async with db.execute(
            f"""
            SELECT source_id, artist, COUNT(*), {month_cols}
            FROM play_history INDEXED BY idx_play_history_source_artist_epoch
            WHERE artist IS NOT NULL AND artist != '' AND ({pred})
            GROUP BY source_id, artist
            """,
            [*bound_params, *params],
        ) as cursor:
            raw_rows = await cursor.fetchall()

        month_count = len(month_bounds)
        artist_counts: dict[str, list[int]] = {}
        yearly_counts: dict[str, int] = {}
        distinct_sids: set[str | None] = set()
        for row in raw_rows:
            distinct_sids.add(row[0])
            name = row[1]
            yearly_counts[name] = yearly_counts.get(name, 0) + int(row[2] or 0)
            totals = artist_counts.get(name)
            if totals is None:
                artist_counts[name] = [int(row[3 + i] or 0) for i in range(month_count)]
            else:
                for i in range(month_count):
                    totals[i] += int(row[3 + i] or 0)

        unique_artists = len(artist_counts)
        if not artist_counts:
            return [], 0, []

        winners_by_idx: dict[int, tuple[str, int]] = {}
        for i in range(month_count):
            best_name: str | None = None
            best_count = 0
            for name, counts in artist_counts.items():
                cnt = counts[i]
                if cnt > best_count or (
                    cnt == best_count and cnt > 0 and (best_name is None or name < best_name)
                ):
                    best_name = name
                    best_count = cnt
            if best_name is not None and best_count > 0:
                winners_by_idx[i] = (best_name, best_count)

        top10_artists = sorted(
            yearly_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )[:10]
        top10_names = [name for name, _ in top10_artists]
        top10_name_set = set(top10_names)
        if source_id is None and distinct_sids and None not in distinct_sids:
            sids = sorted(s for s in distinct_sids if s is not None)
            seek_sql = f"source_id IN ({','.join('?' for _ in sids)}) AND "
            seek_params: list = sids
        else:
            seek_sql = ""
            seek_params = []

        single_source = len(distinct_sids) <= 1 and None not in distinct_sids
        top10_details: dict[str, tuple[str | None, str | None, str | None, int, int]] = {}
        winner_month_meta: dict[tuple[int, str], tuple[str | None, str | None, str | None, int]] = {}
        if top10_names:
            placeholders = ",".join("?" for _ in top10_names)
            top10_won_indices = (
                [
                    i for i, (name, _) in winners_by_idx.items() if name in top10_name_set
                ]
                if single_source
                else []
            )
            listen_cols_sql = ""
            listen_bound_params: list = []
            if top10_won_indices:
                listen_cols_sql = ", " + ", ".join(
                    "COALESCE(SUM(CASE WHEN played_at_epoch >= ? AND played_at_epoch < ? "
                    "THEN listen_duration_sec ELSE 0 END), 0)"
                    for _ in top10_won_indices
                )
                listen_bound_params = [
                    val
                    for idx in top10_won_indices
                    for val in (month_bounds[idx][1], month_bounds[idx][2])
                ]
            if distinct_sids and all(distinct_sids):
                # Every source_id is non-empty: stream GROUP BY source_id, artist in
                # idx_play_history_source_artist_epoch order with no temp B-Tree sort
                # and no per-row provenance string concatenation.
                async with db.execute(
                    f"""
                    SELECT
                        source_id,
                        artist,
                        MAX(NULLIF(artist_id, '')),
                        MAX(NULLIF(album_id, '')),
                        COALESCE(SUM(listen_duration_sec), 0),
                        COUNT(DISTINCT (
                            CASE
                                WHEN track_id IS NOT NULL AND track_id != '' THEN 'id:' || track_id
                                ELSE 'legacy:' || COALESCE(title, '') || char(31)
                                     || COALESCE(artist, '') || char(31) || COALESCE(album, '')
                            END
                        ))
                        {listen_cols_sql}
                    FROM play_history
                    WHERE {seek_sql}artist IN ({placeholders}) AND ({pred})
                    GROUP BY source_id, artist
                    """,
                    [
                        *listen_bound_params,
                        *seek_params,
                        *top10_names,
                        *params,
                    ],
                ) as cursor:
                    per_artist_best: dict[str, tuple[int, str, str]] = {}
                    per_artist_totals: dict[str, list[int]] = {}
                    per_artist_won: dict[str, list[int]] = {}
                    for row in await cursor.fetchall():
                        norm_src = row[0] or LEGACY_SOURCE_ID
                        name = row[1]
                        max_art_id = row[2]
                        max_alb_id = row[3]
                        if max_art_id:
                            cand = (2, max_art_id, norm_src)
                        elif max_alb_id:
                            cand = (1, max_alb_id, norm_src)
                        else:
                            cand = (0, "", norm_src)
                        prev_cand = per_artist_best.get(name)
                        if prev_cand is None or cand > prev_cand:
                            per_artist_best[name] = cand
                        totals = per_artist_totals.get(name)
                        if totals is None:
                            per_artist_totals[name] = [int(row[4] or 0), int(row[5] or 0)]
                        else:
                            totals[0] += int(row[4] or 0)
                            totals[1] += int(row[5] or 0)
                        if top10_won_indices:
                            won_list = per_artist_won.get(name)
                            if won_list is None:
                                per_artist_won[name] = [
                                    int(row[6 + pos] or 0) for pos in range(len(top10_won_indices))
                                ]
                            else:
                                for pos in range(len(top10_won_indices)):
                                    won_list[pos] += int(row[6 + pos] or 0)
                    for name, (tier, art_or_alb, resolved_src) in per_artist_best.items():
                        art_id = art_or_alb if tier == 2 else None
                        cover_id = art_or_alb if tier in (1, 2) else None
                        lsec, utracks = per_artist_totals[name]
                        top10_details[name] = (art_id, cover_id, resolved_src, lsec, utracks)
                        if top10_won_indices:
                            won_list = per_artist_won[name]
                            for pos, idx in enumerate(top10_won_indices):
                                if winners_by_idx[idx][0] == name:
                                    winner_month_meta[(idx, name)] = (
                                        art_id,
                                        cover_id,
                                        resolved_src,
                                        won_list[pos],
                                    )
            else:
                async with db.execute(
                    f"""
                    SELECT
                        artist,
                        {_artist_provenance_sql("artist_id")},
                        COALESCE(SUM(listen_duration_sec), 0),
                        {_ARTIST_UNIQUE_TRACKS_SQL}
                        {listen_cols_sql}
                    FROM play_history
                    WHERE {seek_sql}artist IN ({placeholders}) AND ({pred})
                    GROUP BY artist
                    """,
                    [
                        LEGACY_SOURCE_ID,
                        LEGACY_SOURCE_ID,
                        LEGACY_SOURCE_ID,
                        LEGACY_SOURCE_ID,
                        *listen_bound_params,
                        *seek_params,
                        *top10_names,
                        *params,
                    ],
                ) as cursor:
                    for row in await cursor.fetchall():
                        art_id, cover_id, resolved_src = _unpack_artist_provenance(row[1])
                        top10_details[row[0]] = (
                            art_id,
                            cover_id,
                            resolved_src,
                            int(row[2] or 0),
                            int(row[3] or 0),
                        )
                        if top10_won_indices:
                            for pos, idx in enumerate(top10_won_indices):
                                if winners_by_idx[idx][0] == row[0]:
                                    winner_month_meta[(idx, row[0])] = (
                                        art_id,
                                        cover_id,
                                        resolved_src,
                                        int(row[4 + pos] or 0),
                                    )

        for idx, (name, _) in winners_by_idx.items():
            if (idx, name) in winner_month_meta:
                continue
            _, s_ep, e_ep = month_bounds[idx]
            async with db.execute(
                f"""
                SELECT
                    {_artist_provenance_sql("artist_id")},
                    COALESCE(SUM(listen_duration_sec), 0)
                FROM play_history
                WHERE {seek_sql}artist = ?
                  AND played_at_epoch >= ? AND played_at_epoch < ?
                  AND ({pred})
                """,
                [
                    LEGACY_SOURCE_ID,
                    LEGACY_SOURCE_ID,
                    LEGACY_SOURCE_ID,
                    *seek_params,
                    name,
                    s_ep,
                    e_ep,
                    *params,
                ],
            ) as cursor:
                mrow = await cursor.fetchone()
            m_art_id, m_cover_id, m_src_id = _unpack_artist_provenance(
                mrow[0] if mrow else None
            )
            winner_month_meta[(idx, name)] = (
                m_art_id,
                m_cover_id,
                m_src_id,
                int(mrow[1] or 0) if mrow else 0,
            )

        leaders: list[dict] = []
        for i, (m, _, _) in enumerate(month_bounds):
            winner = winners_by_idx.get(i)
            if winner is None:
                continue
            name, cnt = winner
            artist_id, cover_art_id, resolved_src, listen_sec = winner_month_meta.get(
                (i, name), (None, None, None, 0)
            )
            m_plays = monthly_counts[m - 1]
            m_listen = monthly_listen_sec[m - 1]
            share_pct = min(100.0, round(cnt / m_plays * 100, 1)) if m_plays > 0 else 0.0
            leaders.append(
                {
                    "month": f"{year:04d}-{m:02d}",
                    "artist": name,
                    "artist_id": artist_id,
                    "cover_art_id": cover_art_id,
                    "source_id": resolved_src,
                    "count": cnt,
                    "total_listen_sec": listen_sec,
                    "month_total_plays": m_plays,
                    "month_total_listen_sec": m_listen,
                    "share_pct": share_pct,
                }
            )
        top_artists = []
        for name, cnt in top10_artists:
            detail = top10_details.get(name)
            art_id, cover_id, resolved_src, lsec, utracks = (
                detail if detail is not None else (None, None, None, 0, 0)
            )
            top_artists.append({
                "artist": name,
                "name": name,
                "artist_id": art_id,
                "cover_art_id": cover_id,
                "source_id": resolved_src,
                "count": cnt,
                "total_listen_sec": lsec,
                "value": cnt,
                "unique_tracks": utracks,
            })
        return leaders, unique_artists, top_artists

    # General single-pass path for listen_time, username filter, separate credits, or null epochs.
    source, name_column, id_column = artist_query_source(artist_mode)
    prov_expr = _artist_provenance_expr(id_column)
    count_cols = ", ".join(
        "SUM(CASE WHEN played_at_epoch >= ? AND played_at_epoch < ? THEN 1 ELSE 0 END)"
        for _ in month_bounds
    )
    listen_cols = ", ".join(
        "COALESCE(SUM(CASE WHEN played_at_epoch >= ? AND played_at_epoch < ? "
        "THEN listen_duration_sec ELSE 0 END), 0)"
        for _ in month_bounds
    )
    prov_cols = ", ".join(
        f"MAX(CASE WHEN played_at_epoch >= ? AND played_at_epoch < ? THEN {prov_expr} END)"
        for _ in month_bounds
    )
    bound_params = [val for _, s_ep, e_ep in month_bounds for val in (s_ep, e_ep)]
    prov_bound_params = [
        val
        for _, s_ep, e_ep in month_bounds
        for val in (s_ep, e_ep, LEGACY_SOURCE_ID, LEGACY_SOURCE_ID, LEGACY_SOURCE_ID)
    ]
    async with db.execute(
        f"""
        SELECT
            {name_column} AS name,
            {count_cols},
            {listen_cols},
            {prov_cols}
        FROM {source}
        WHERE {name_column} IS NOT NULL AND {name_column} != '' AND ({pred})
        GROUP BY {name_column}
        """,
        [*bound_params, *bound_params, *prov_bound_params, *params],
    ) as cursor:
        rows = await cursor.fetchall()

    month_count = len(month_bounds)
    artist_data: dict[str, tuple[list[int], list[int], list[str | None]]] = {}
    for row in rows:
        name = row[0]
        counts = [int(row[1 + i] or 0) for i in range(month_count)]
        listens = [int(row[1 + month_count + i] or 0) for i in range(month_count)]
        provs = [row[1 + 2 * month_count + i] for i in range(month_count)]
        artist_data[name] = (counts, listens, provs)

    if saw_null_epoch:
        month_to_idx = {m: idx for idx, (m, _, _) in enumerate(month_bounds)}
        async with db.execute(
            f"""
            SELECT {name_column}, {prov_expr}, played_at, COALESCE(listen_duration_sec, 0)
            FROM {source}
            WHERE {name_column} IS NOT NULL AND {name_column} != ''
              AND ({pred}) AND played_at_epoch IS NULL
            """,
            [LEGACY_SOURCE_ID, LEGACY_SOURCE_ID, LEGACY_SOURCE_ID, *params],
        ) as cursor:
            for name, prov, played_at, listen_sec in await cursor.fetchall():
                local = _played_at_to_local_datetime(played_at, tz)
                if local is None or local.month not in month_to_idx:
                    continue
                idx = month_to_idx[local.month]
                existing = artist_data.get(name)
                if existing is None:
                    counts = [0] * month_count
                    listens = [0] * month_count
                    provs: list[str | None] = [None] * month_count
                    counts[idx] = 1
                    listens[idx] = int(listen_sec or 0)
                    provs[idx] = prov
                    artist_data[name] = (counts, listens, provs)
                else:
                    counts, listens, provs = existing
                    counts[idx] += 1
                    listens[idx] += int(listen_sec or 0)
                    if prov is not None and (provs[idx] is None or prov > provs[idx]):
                        provs[idx] = prov

    unique_artists = len(artist_data)
    leaders = []
    for i, (m, _, _) in enumerate(month_bounds):
        best_name: str | None = None
        best_val = 0
        best_cnt = 0
        best_listen = 0
        best_prov: str | None = None
        for name, (counts, listens, provs) in artist_data.items():
            cnt = counts[i]
            lsec = listens[i]
            val = lsec if metric == "listen_time" else cnt
            if val <= 0 and cnt <= 0:
                continue
            if (
                best_name is None
                or val > best_val
                or (val == best_val and name < best_name)
            ):
                best_name = name
                best_val = val
                best_cnt = cnt
                best_listen = lsec
                best_prov = provs[i]
        if best_name is None:
            continue
        best_id, best_cover_id, best_src_id = _unpack_artist_provenance(best_prov)
        m_plays = monthly_counts[m - 1]
        m_listen = monthly_listen_sec[m - 1]
        denom = m_listen if metric == "listen_time" else m_plays
        num = best_listen if metric == "listen_time" else best_cnt
        share_pct = min(100.0, round(num / denom * 100, 1)) if denom > 0 else 0.0
        leaders.append(
            {
                "month": f"{year:04d}-{m:02d}",
                "artist": best_name,
                "artist_id": best_id,
                "cover_art_id": best_cover_id,
                "source_id": best_src_id,
                "count": best_cnt,
                "total_listen_sec": best_listen,
                "month_total_plays": m_plays,
                "month_total_listen_sec": m_listen,
                "share_pct": share_pct,
            }
        )
    return leaders, unique_artists, None


async def get_review_summary(
    year: int | None = None,
    timezone_name: str = TIMEZONE_DEFAULT,
    db_path: str | None = None,
    source_id: str | None = None,
    username: str | None = None,
    artist_mode: str = "combined",
    month: int | None = None,
    metric: str = "plays",
):
    """Aggregate one local calendar year or month for the review page.

    All subqueries execute inside one SQLite read snapshot; time distributions
    pre-aggregate by aligned 900-second UTC epoch buckets before local conversion.
    """
    tz = resolve_timezone(timezone_name)
    if metric not in ("plays", "listen_time"):
        raise ValueError(f"unknown ranking metric: {metric!r}")
    if month is not None and not 1 <= month <= 12:
        raise ValueError("month must be between 1 and 12")
    if year is not None and not 1970 <= year <= 2075:
        raise ValueError("year must be between 1970 and 2075")
    identity_pred, identity_params = _source_predicate("1=1", [], source_id)
    identity_pred, identity_params = _username_predicate(
        identity_pred,
        identity_params,
        username,
    )

    path = _path(db_path)
    hourly_counts = [0] * 24
    hourly_listen_sec = [0] * 24
    weekday_counts = [0] * 7
    weekday_listen_sec = [0] * 7
    weekday_hourly_counts = [[0] * 24 for _ in range(7)]
    weekday_hourly_listen_sec = [[0] * 24 for _ in range(7)]
    monthly_counts = [0] * 12
    monthly_listen_sec = [0] * 12
    daily_counts: dict[date, int] = {}
    daily_listen_sec: dict[date, int] = {}
    active_dates: set[date] = set()
    total_plays = 0
    total_listen_sec = 0
    direct_plays = 0
    transcoded_plays = 0
    saw_null_epoch = False
    duration_quality_counts: dict[DurationQuality, int] = {
        "reported": 0,
        "estimated": 0,
        "lower_bound": 0,
        "unknown": 0,
    }
    play_source_counts: dict[str, int] = {}
    unique_tracks = 0
    unique_artists = 0
    unique_albums = 0
    short_play_count = 0
    album_session_runs = 0
    monthly_leaders: list[dict] = []
    precomputed_top_artists: list[dict] | None = None
    precomputed_top_albums: list[dict] | None = None
    first_local: datetime | None = None
    last_local: datetime | None = None
    is_utc = getattr(tz, "key", None) == "UTC"
    tz_obj = timezone.utc if is_utc else tz
    quality_code_sql = """
        CASE
            WHEN listen_duration_sec IS NULL THEN 0
            WHEN duration_confidence = 'lower_bound' THEN 1
            WHEN source IS NULL OR source = 'poller' THEN
                CASE
                    WHEN session_id IS NULL OR session_id = '' OR finalized = 0 THEN 1
                    ELSE 2
                END
            WHEN duration_confidence = 'reported' THEN 3
            ELSE 2
        END
    """

    started = time.perf_counter()
    prefer_table_scan = False
    top5_artist_share_pct: float | None = None
    try:
        async with read_snapshot(path):
            async with connect_db(path) as db:
                recorded_years = await _recorded_years(
                    db,
                    identity_pred,
                    identity_params,
                    tz=tz,
                )
                now_year = max(1970, min(2075, datetime.now(tz).year))
                if year is None:
                    if month is not None or now_year in recorded_years or not recorded_years:
                        resolved_year = now_year
                    else:
                        resolved_year = max(1970, min(2075, recorded_years[0]))
                else:
                    resolved_year = year
                available_years = sorted(
                    set(recorded_years) | {resolved_year, now_year},
                    reverse=True,
                )

                if month is None:
                    start = date(resolved_year, 1, 1)
                    end = date(resolved_year, 12, 31)
                    previous_start = date(resolved_year - 1, 1, 1)
                    previous_end = date(resolved_year - 1, 12, 31)
                else:
                    start = date(resolved_year, month, 1)
                    end = date(resolved_year, month, monthrange(resolved_year, month)[1])
                    previous_end = start - timedelta(days=1)
                    previous_start = date(previous_end.year, previous_end.month, 1)
                _, window_params = _window_predicate(0, timezone_name, start, end)
                pred, params = _window_predicate(0, timezone_name, start, end)
                pred, params = _source_predicate(pred, params, source_id)
                pred, params = _username_predicate(pred, params, username)

                previous_pred, previous_params = _window_predicate(
                    0,
                    timezone_name,
                    previous_start,
                    previous_end,
                )
                previous_pred, previous_params = _source_predicate(
                    previous_pred,
                    previous_params,
                    source_id,
                )
                previous_pred, previous_params = _username_predicate(
                    previous_pred,
                    previous_params,
                    username,
                )

                bucket_seconds = whole_hour_bucket_seconds(tz, start, end)
                epoch_bucket = (
                    f"played_at_epoch - ((played_at_epoch % {bucket_seconds} + {bucket_seconds}) "
                    f"% {bucket_seconds})"
                )

                if source_id is None and username is None and len(window_params) == 2:
                    async with db.execute(
                        """
                        SELECT
                            (SELECT MIN(played_at_epoch) FROM play_history
                             WHERE played_at_epoch IS NOT NULL),
                            (SELECT MAX(played_at_epoch) FROM play_history
                             WHERE played_at_epoch IS NOT NULL)
                        """
                    ) as cursor:
                        db_min_ep, db_max_ep = await cursor.fetchone()
                    if db_min_ep is not None and db_max_ep is not None:
                        db_span = max(1, int(db_max_ep) - int(db_min_ep))
                        win_start_ep, win_end_ep = int(window_params[0]), int(window_params[1])
                        overlap = min(int(db_max_ep), win_end_ep) - max(
                            int(db_min_ep), win_start_ep
                        )
                        prefer_table_scan = overlap >= db_span * 0.5

                q1_scan_hint = " NOT INDEXED" if prefer_table_scan else ""
                # 1. Single-pass time buckets, totals, duration quality, and provenance.
                async with db.execute(
                    f"""
                    SELECT
                        {epoch_bucket} AS bucket_epoch,
                        NULL AS played_at,
                        COALESCE(source, 'poller') AS play_source,
                        {quality_code_sql} AS quality_code,
                        COUNT(*) AS play_count,
                        COALESCE(SUM(listen_duration_sec), 0) AS listen_sec,
                        COALESCE(SUM(CASE WHEN is_transcoding = 0 THEN 1 ELSE 0 END), 0)
                            AS direct_plays,
                        COALESCE(SUM(CASE WHEN is_transcoding = 1 THEN 1 ELSE 0 END), 0)
                            AS transcoded_plays
                    FROM play_history{q1_scan_hint}
                    WHERE ({pred}) AND played_at_epoch IS NOT NULL
                    GROUP BY 1, 3, 4
                    UNION ALL
                    SELECT
                        NULL AS bucket_epoch,
                        played_at,
                        COALESCE(source, 'poller') AS play_source,
                        {quality_code_sql} AS quality_code,
                        1 AS play_count,
                        COALESCE(listen_duration_sec, 0) AS listen_sec,
                        CASE WHEN is_transcoding = 0 THEN 1 ELSE 0 END AS direct_plays,
                        CASE WHEN is_transcoding = 1 THEN 1 ELSE 0 END AS transcoded_plays
                    FROM play_history
                    WHERE ({pred}) AND played_at_epoch IS NULL
                    """,
                    params * 2,
                ) as cursor:
                    bucket_rows = await cursor.fetchall()
                bucket_local_cache: dict[int, datetime | None] = {}
                straddling_buckets: set[int] = set()
                for (
                    bucket_epoch,
                    played_at,
                    play_source,
                    quality_code,
                    play_count,
                    listen_sec,
                    row_direct_plays,
                    row_transcoded_plays,
                ) in bucket_rows:
                    count = int(play_count or 0)
                    seconds = int(listen_sec or 0)
                    total_plays += count
                    total_listen_sec += seconds
                    direct_plays += int(row_direct_plays or 0)
                    transcoded_plays += int(row_transcoded_plays or 0)
                    duration_quality_counts[_QUALITY_BY_CODE[int(quality_code)]] += count
                    source_key = str(play_source or "poller")
                    play_source_counts[source_key] = (
                        play_source_counts.get(source_key, 0) + count
                    )
                    if bucket_epoch is not None:
                        epoch_key = int(bucket_epoch)
                        if epoch_key in straddling_buckets:
                            continue
                        if epoch_key not in bucket_local_cache:
                            try:
                                local = datetime.fromtimestamp(epoch_key, tz_obj)
                            except (OSError, OverflowError, ValueError):
                                local = None
                            if local is not None and bucket_straddles_offset_transition(
                                epoch_key, bucket_seconds, tz_obj, start_dt=local
                            ):
                                straddling_buckets.add(epoch_key)
                                continue
                            bucket_local_cache[epoch_key] = local
                        else:
                            local = bucket_local_cache[epoch_key]
                    else:
                        saw_null_epoch = True
                        local = _played_at_to_local_datetime(played_at, tz)
                    if local is None:
                        continue
                    hour = local.hour
                    weekday = local.weekday()
                    hourly_counts[hour] += count
                    hourly_listen_sec[hour] += seconds
                    weekday_counts[weekday] += count
                    weekday_listen_sec[weekday] += seconds
                    weekday_hourly_counts[weekday][hour] += count
                    weekday_hourly_listen_sec[weekday][hour] += seconds
                    monthly_counts[local.month - 1] += count
                    monthly_listen_sec[local.month - 1] += seconds
                    local_day = local.date()
                    daily_counts[local_day] = daily_counts.get(local_day, 0) + count
                    daily_listen_sec[local_day] = (
                        daily_listen_sec.get(local_day, 0) + seconds
                    )
                    active_dates.add(local_day)

                for ep in sorted(straddling_buckets):
                    async with db.execute(
                        f"""
                        SELECT played_at_epoch, COALESCE(listen_duration_sec, 0)
                        FROM play_history
                        WHERE ({pred})
                          AND played_at_epoch >= ?
                          AND played_at_epoch < ?
                        """,
                        [*params, ep, ep + bucket_seconds],
                    ) as cursor:
                        for exact_ep, row_sec in await cursor.fetchall():
                            try:
                                local = datetime.fromtimestamp(int(exact_ep), tz_obj)
                            except (OSError, OverflowError, ValueError):
                                continue
                            seconds = int(row_sec or 0)
                            hour = local.hour
                            weekday = local.weekday()
                            hourly_counts[hour] += 1
                            hourly_listen_sec[hour] += seconds
                            weekday_counts[weekday] += 1
                            weekday_listen_sec[weekday] += seconds
                            weekday_hourly_counts[weekday][hour] += 1
                            weekday_hourly_listen_sec[weekday][hour] += seconds
                            monthly_counts[local.month - 1] += 1
                            monthly_listen_sec[local.month - 1] += seconds
                            local_day = local.date()
                            daily_counts[local_day] = daily_counts.get(local_day, 0) + 1
                            daily_listen_sec[local_day] = (
                                daily_listen_sec.get(local_day, 0) + seconds
                            )
                            active_dates.add(local_day)

                short_play_count = await count_short_plays(db, pred, params)

                # 2. Albums/artists/runs/leaders and exact endpoints.
                if total_plays:
                    (
                        unique_albums,
                        has_album_id_alias,
                        has_run_candidate,
                        precomputed_top_albums,
                    ) = await _scan_review_albums(
                        db,
                        pred,
                        params,
                        username=username,
                        metric=metric,
                    )
                    if month is None:
                        active_months = [
                            m for m in range(1, 13) if monthly_counts[m - 1] > 0
                        ]
                        (
                            monthly_leaders,
                            unique_artists,
                            precomputed_top_artists,
                        ) = await _yearly_monthly_leaders_and_unique_artists(
                            db,
                            pred,
                            params,
                            year=resolved_year,
                            tz=tz,
                            active_months=active_months,
                            monthly_counts=monthly_counts,
                            monthly_listen_sec=monthly_listen_sec,
                            metric=metric,
                            artist_mode=artist_mode,
                            username=username,
                            source_id=source_id,
                            saw_null_epoch=saw_null_epoch,
                        )
                    else:
                        unique_artists = await count_unique_artists(
                            db,
                            pred,
                            params,
                            artist_mode=artist_mode,
                            username=username,
                        )
                    album_session_runs = await _count_album_session_runs(
                        db,
                        pred,
                        params,
                        total_plays=total_plays,
                        username=username,
                        has_album_id_alias=has_album_id_alias,
                        has_run_candidate=has_run_candidate,
                    )

                    async with db.execute(
                        f"""
                        SELECT
                            (SELECT MIN(played_at_epoch) FROM play_history WHERE {pred}),
                            (SELECT MAX(played_at_epoch) FROM play_history WHERE {pred})
                        """,
                        params * 2,
                    ) as cursor:
                        min_epoch, max_epoch = await cursor.fetchone()
                    if min_epoch is not None:
                        async with db.execute(
                            f"SELECT played_at FROM play_history WHERE ({pred}) AND played_at_epoch = ?",
                            [*params, min_epoch],
                        ) as cursor:
                            for (played_at,) in await cursor.fetchall():
                                local = _played_at_to_local_datetime(played_at, tz)
                                if local is not None:
                                    if first_local is None or local < first_local:
                                        first_local = local
                                    if max_epoch == min_epoch and (
                                        last_local is None or local > last_local
                                    ):
                                        last_local = local
                    if max_epoch is not None and max_epoch != min_epoch:
                        async with db.execute(
                            f"SELECT played_at FROM play_history WHERE ({pred}) AND played_at_epoch = ?",
                            [*params, max_epoch],
                        ) as cursor:
                            for (played_at,) in await cursor.fetchall():
                                local = _played_at_to_local_datetime(played_at, tz)
                                if local is not None and (last_local is None or local > last_local):
                                    last_local = local

                async with db.execute(
                    f"SELECT COUNT(*) FROM play_history WHERE {previous_pred}",
                    previous_params,
                ) as cursor:
                    previous_total_plays = int((await cursor.fetchone())[0] or 0)

            if precomputed_top_artists is not None:
                top_artists = precomputed_top_artists
            elif total_plays == 0:
                top_artists = []
            else:
                raw_artists = await get_top_artists(
                    artist_mode=artist_mode,
                    limit=10,
                    days=0,
                    timezone_name=timezone_name,
                    metric=metric,
                    db_path=path,
                    source_id=source_id,
                    username=username,
                    start_date=start,
                    end_date=end,
                )
                top_artists = [{**entry, "name": entry.get("artist")} for entry in raw_artists]
            if artist_mode == "separate" and top_artists:
                async with connect_db(path) as db:
                    top5_artist_share_pct = await compute_separate_top5_artist_share_pct(
                        db,
                        pred,
                        params,
                        top_artists,
                        total_plays=total_plays,
                        total_listen_sec=total_listen_sec,
                        metric=metric,
                    )
            else:
                top5_artist_share_pct = compute_top5_artist_share_pct(
                    top_artists,
                    total_plays=total_plays,
                    total_listen_sec=total_listen_sec,
                    metric=metric,
                )
            if precomputed_top_albums is not None:
                top_albums = precomputed_top_albums
            elif total_plays == 0:
                top_albums = []
            else:
                raw_albums = await get_top_albums(
                    limit=10,
                    days=0,
                    timezone_name=timezone_name,
                    metric=metric,
                    db_path=path,
                    source_id=source_id,
                    username=username,
                    start_date=start,
                    end_date=end,
                )
                top_albums = [
                    {
                        **entry,
                        "name": entry.get("album"),
                        "cover_art_id": entry.get("album_id"),
                    }
                    for entry in raw_albums
                ]
            track_meta: dict = {}
            if total_plays == 0:
                raw_tracks = []
            else:
                raw_tracks = await get_top_tracks(
                    limit=10,
                    days=0,
                    timezone_name=timezone_name,
                    metric=metric,
                    db_path=path,
                    source_id=source_id,
                    username=username,
                    start_date=start,
                    end_date=end,
                    _out_meta=track_meta,
                    _prefer_table_scan=prefer_table_scan,
                )
            if total_plays:
                if "unique_tracks" in track_meta:
                    unique_tracks = track_meta["unique_tracks"]
                else:
                    async with connect_db(path) as db:
                        track_index_hint = (
                            " INDEXED BY idx_play_history_source_track_id_epoch"
                            if username is None
                            else ""
                        )
                        async with db.execute(
                            f"""
                            WITH raw_tracks AS MATERIALIZED (
                                SELECT source_id, track_id
                                FROM play_history{track_index_hint}
                                WHERE ({pred}) AND track_id IS NOT NULL AND track_id != ''
                                GROUP BY source_id, track_id
                            )
                            SELECT COUNT(*) FROM (
                                SELECT 1 FROM raw_tracks
                                GROUP BY COALESCE(source_id, 'legacy'), track_id
                            )
                            """,
                            params,
                        ) as cursor:
                            unique_tracks = int((await cursor.fetchone())[0] or 0)
                        async with db.execute(
                            f"""
                            SELECT COUNT(*) FROM (
                                SELECT 1 FROM play_history
                                WHERE ({pred}) AND (track_id IS NULL OR track_id = '')
                                GROUP BY COALESCE(source_id, 'legacy'),
                                         COALESCE(title, ''),
                                         COALESCE(artist, ''),
                                         COALESCE(album, '')
                            )
                            """,
                            params,
                        ) as cursor:
                            unique_tracks += int((await cursor.fetchone())[0] or 0)
            top_tracks = [
                {
                    "name": entry.get("title") or "-",
                    "track_id": entry.get("track_id"),
                    "artist": entry.get("artist"),
                    "album": entry.get("album"),
                    "album_id": entry.get("album_id"),
                    "cover_art_id": entry.get("cover_art_id"),
                    "source_id": entry.get("source_id"),
                    "count": entry["count"],
                    "total_listen_sec": entry["total_listen_sec"],
                    "value": entry["value"],
                }
                for entry in raw_tracks
            ]

            highlights = await review_highlights(
                path,
                identity_pred,
                identity_params,
                window_params,
                previous_pred,
                previous_params,
                top_artists,
                artist_mode,
                metric=metric,
            )
    finally:
        runtime_state.record_stats_query(
            "review",
            time.perf_counter() - started,
            budget_seconds=QUERY_BUDGET_SECONDS,
        )

    if not previous_total_plays:
        highlights["rising_artist"] = None

    if month is not None and top_artists and monthly_counts[month - 1] > 0:
        leader = top_artists[0]
        m_plays = monthly_counts[month - 1]
        m_listen = monthly_listen_sec[month - 1]
        leader_plays = int(leader.get("count") or 0)
        leader_listen = int(leader.get("total_listen_sec") or 0)
        denom = m_listen if metric == "listen_time" else m_plays
        num = leader_listen if metric == "listen_time" else leader_plays
        monthly_leaders = [
            {
                "month": f"{resolved_year:04d}-{month:02d}",
                "artist": str(leader.get("artist") or leader.get("name") or ""),
                "artist_id": leader.get("artist_id"),
                "cover_art_id": leader.get("cover_art_id"),
                "source_id": leader.get("source_id"),
                "count": leader_plays,
                "total_listen_sec": leader_listen,
                "month_total_plays": m_plays,
                "month_total_listen_sec": m_listen,
                "share_pct": (
                    min(100.0, round(num / denom * 100, 1)) if denom > 0 else 0.0
                ),
            }
        ]

    longest_streak = 0
    current_streak = 0
    previous_date: date | None = None
    for active_date in sorted(active_dates):
        if previous_date is not None and (active_date - previous_date).days == 1:
            current_streak += 1
        else:
            current_streak = 1
        longest_streak = max(longest_streak, current_streak)
        previous_date = active_date

    biggest_month = None
    if total_plays:
        if metric == "listen_time" and max(monthly_listen_sec) > 0:
            peak_idx = max(
                range(12),
                key=lambda i: (monthly_listen_sec[i], monthly_counts[i], -i),
            )
            biggest_month = f"{resolved_year:04d}-{peak_idx + 1:02d}"
        else:
            peak = max(monthly_counts)
            if peak > 0:
                biggest_month = f"{resolved_year:04d}-{monthly_counts.index(peak) + 1:02d}"

    duration_count = total_plays - duration_quality_counts["unknown"]
    duration_coverage_pct = (
        round(duration_count / total_plays * 100, 2) if total_plays else 0.0
    )
    duration_quality = combine_duration_qualities(
        quality
        for quality, count in duration_quality_counts.items()
        if count > 0
    )

    calendar_daily = [
        {
            "date": active_day.isoformat(),
            "count": daily_counts[active_day],
            "total_listen_sec": daily_listen_sec.get(active_day, 0),
        }
        for active_day in sorted(daily_counts)
    ]
    weekday_hourly = [
        {
            "weekday": weekday,
            "hour": hour,
            "count": weekday_hourly_counts[weekday][hour],
            "total_listen_sec": weekday_hourly_listen_sec[weekday][hour],
        }
        for weekday in range(7)
        for hour in range(24)
    ]
    peak_window: dict | None = None
    if total_plays:
        best_cell = max(
            weekday_hourly,
            key=lambda cell: (
                cell["total_listen_sec"] if metric == "listen_time" else cell["count"],
                cell["count"],
                cell["total_listen_sec"],
                -cell["weekday"],
                -cell["hour"],
            ),
        )
        if best_cell["count"] > 0:
            peak_window = dict(best_cell)

    known_transcoding = direct_plays + transcoded_plays
    direct_play_pct = (
        round(direct_plays / known_transcoding * 100, 1)
        if known_transcoding > 0
        else None
    )
    attempts_total = total_plays + short_play_count
    completion_rate_pct = (
        round(total_plays / attempts_total * 100, 1) if attempts_total > 0 else None
    )

    return {
        "period": "month" if month is not None else "year",
        "year": resolved_year,
        "month": month,
        "metric": metric,
        "available_years": available_years,
        "recorded_years": recorded_years,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "timezone": timezone_name,
        "source_id": source_id,
        "username": username,
        "total_plays": total_plays,
        "previous_total_plays": previous_total_plays,
        "plays_change_pct": (
            round((total_plays - previous_total_plays) / previous_total_plays * 100, 1)
            if previous_total_plays
            else None
        ),
        "total_listen_sec": total_listen_sec,
        "duration_quality": duration_quality,
        "duration_coverage_pct": duration_coverage_pct,
        "duration_quality_counts": duration_quality_counts,
        "play_source_counts": play_source_counts,
        "unique_tracks": unique_tracks,
        **highlights,
        "active_days": len(active_dates),
        "longest_streak_days": longest_streak,
        "first_played_at": first_local.isoformat() if first_local else None,
        "last_played_at": last_local.isoformat() if last_local else None,
        "biggest_month": biggest_month,
        "monthly": [
            {
                "month": f"{resolved_year:04d}-{m:02d}",
                "count": monthly_counts[m - 1],
                "total_listen_sec": monthly_listen_sec[m - 1],
            }
            for m in range(1, 13)
        ],
        "daily": [] if month is None else [
            {
                "date": cursor_date.isoformat(),
                "count": daily_counts.get(cursor_date, 0),
                "total_listen_sec": daily_listen_sec.get(cursor_date, 0),
            }
            for day_offset in range((end - start).days + 1)
            for cursor_date in (start + timedelta(days=day_offset),)
        ],
        "calendar_daily": calendar_daily,
        "hourly": [
            {
                "hour": hour,
                "count": hourly_counts[hour],
                "total_listen_sec": hourly_listen_sec[hour],
            }
            for hour in range(24)
        ],
        "weekday": [
            {
                "weekday": weekday,
                "count": weekday_counts[weekday],
                "total_listen_sec": weekday_listen_sec[weekday],
            }
            for weekday in range(7)
        ],
        "weekday_hourly": weekday_hourly,
        "monthly_leaders": monthly_leaders,
        "signature": {
            "unique_artists": unique_artists,
            "unique_albums": unique_albums,
            "top5_artist_share_pct": top5_artist_share_pct,
            "short_play_count": short_play_count,
            "completion_rate_pct": completion_rate_pct,
            "direct_play_pct": direct_play_pct,
            "album_session_runs": album_session_runs,
            "peak_window": peak_window,
        },
        "top_artists": top_artists,
        "top_albums": top_albums,
        "top_tracks": top_tracks,
    }
