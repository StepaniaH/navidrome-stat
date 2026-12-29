import { test, expect } from "@playwright/test";

const MOCK_SNAPSHOT = {
  summary: {
    total_plays: 128,
    total_listen_sec: 31200,
    unique_tracks: 42,
    client_count: 2,
    active_days: 18,
    calendar_days: 30,
    average_daily_plays: 4.27,
    average_daily_listen_sec: 1040,
    average_calendar_daily_plays: 4.27,
    average_calendar_daily_listen_sec: 1040,
    average_active_daily_plays: 7.11,
    average_active_daily_listen_sec: 1733.3,
    previous_total_plays: 100,
    previous_total_listen_sec: 25000,
    plays_change_pct: 28.0,
    listen_change_pct: 24.8,
    listen_change_reason: "available",
    window_days: 30,
    duration_quality: "reported",
    duration_coverage_pct: 100,
  },
  players: [
    {
      client_name: "Feishin",
      count: 90,
      total_listen_sec: 22000,
      average_listen_sec: 244,
      transcoded_count: 0,
      transcoding_rate_pct: 0,
    },
  ],
  transcoding: [{ is_transcoding: 0, count: 128, total_listen_sec: 31200 }],
  hourly: [{ hour: 21, count: 40 }],
  daily: [{ date: "2026-09-28", count: 12 }],
  heatmap: [{ weekday: 4, hour: 21, count: 20 }],
  history: [
    {
      username: "ondrej",
      track_id: "tr-vltava",
      album_id: "alb-mavlast",
      title: "Vltava",
      artist: "Bedrich Smetana",
      album: "Ma vlast",
      play_count: 14,
      last_played_at: "2026-09-28T20:15:00+00:00",
      total_listen_sec: 10360,
      source_id: "srv-prague",
      source_name: "Prague HiFi",
    },
  ],
  servers: [
    {
      source_id: "srv-prague",
      source_name: "Prague HiFi",
      count: 128,
      total_listen_sec: 31200,
    },
  ],
  available_servers: [{ id: "srv-prague", display_name: "Prague HiFi" }],
  top_artists: [
    {
      artist: "Bedrich Smetana",
      artist_id: "ar-smetana",
      count: 52,
      total_listen_sec: 18400,
      value: 52,
    },
  ],
  top_albums: [
    {
      album: "Ma vlast",
      artist: "Bedrich Smetana",
      album_id: "alb-mavlast",
      cover_art_id: "alb-mavlast",
      source_id: "srv-prague",
      count: 34,
      total_listen_sec: 14200,
      value: 34,
    },
  ],
  top_tracks: [
    {
      track_id: "tr-vltava",
      title: "Vltava",
      artist: "Bedrich Smetana",
      artist_id: "ar-smetana",
      album: "Ma vlast",
      album_id: "alb-mavlast",
      cover_art_id: "alb-mavlast",
      source_id: "srv-prague",
      source_name: "Prague HiFi",
      count: 24,
      total_listen_sec: 10360,
      value: 24,
    },
  ],
};

test("music-first dashboard places rankings above client telemetry, renders Top Tracks & album artist credits, and pivots track -> artist details", async ({
  page,
}) => {
  await page.route("**/api/auth/status", (r) =>
    r.fulfill({ json: { auth_required: false } }),
  );
  await page.route("**/api/stats/collection-status*", (r) =>
    r.fulfill({ json: { status: "live", mixed_collection: false } }),
  );
  await page.route("**/api/stats/now-playing*", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/stats/users*", (r) =>
    r.fulfill({ json: { users: ["ondrej"] } }),
  );
  await page.route("**/api/stats/relations*", (r) =>
    r.fulfill({
      json: {
        dimension: "artist",
        metric: "plays",
        grain: "day",
        comparison_available: false,
        duration_coverage_pct: 100,
        reported_duration_pct: 100,
        trend: [],
        matrix: [],
        comparison: [],
      },
    }),
  );
  await page.route("**/api/coverart*", (r) => r.fulfill({ status: 404 }));
  await page.route("**/api/stats/dashboard*", (r) =>
    r.fulfill({ json: MOCK_SNAPSHOT }),
  );
  await page.route("**/api/stats/entity-detail*", (r) => {
    const params = new URL(r.request().url()).searchParams;
    const type = params.get("entity_type");
    if (type === "track") {
      return r.fulfill({
        json: {
          entity_type: "track",
          name: "Vltava",
          artist: "Bedrich Smetana",
          album: "Ma vlast",
          album_id: "alb-mavlast",
          entity_id: "tr-vltava",
          cover_art_id: "alb-mavlast",
          entity_source_id: "srv-prague",
          metric: "plays",
          total_plays: 24,
          total_listen_sec: 10360,
          duration_quality: "reported",
          unique_tracks: 1,
          average_listen_sec: 431.6,
          first_played_at: "2026-09-01T19:00:00+00:00",
          last_played_at: "2026-09-28T20:15:00+00:00",
          current_rank: 1,
          previous_rank: 2,
          rank_change: 1,
          comparison_available: true,
          trend: [{ date: "2026-09-28", play_count: 3, total_listen_sec: 1290 }],
          top_tracks: [],
          recent_plays: [],
        },
      });
    }
    return r.fulfill({
      json: {
        entity_type: "artist",
        name: "Bedrich Smetana",
        artist: "Bedrich Smetana",
        entity_id: "ar-smetana",
        metric: "plays",
        total_plays: 52,
        total_listen_sec: 18400,
        duration_quality: "reported",
        unique_tracks: 6,
        average_listen_sec: 353.8,
        first_played_at: "2026-09-01T19:00:00+00:00",
        last_played_at: "2026-09-28T20:15:00+00:00",
        current_rank: 1,
        previous_rank: 1,
        rank_change: 0,
        comparison_available: true,
        trend: [],
        top_tracks: [],
        recent_plays: [],
      },
    });
  });

  await page.goto("/");
  await expect(page.locator("#topTracksChart")).toBeVisible();
  await expect(page.locator("#topTracksChart")).toContainText("Vltava");
  await expect(page.locator("#topTracksChart")).toContainText("Bedrich Smetana");
  await expect(page.locator("#topAlbumsChart")).toContainText("Ma vlast");
  await expect(page.locator("#topAlbumsChart")).toContainText("Bedrich Smetana");

  // Music rankings must appear visually ABOVE client/transcoding telemetry!
  const rankingsBox = await page.locator("#topArtistsChart").boundingBox();
  const clientsBox = await page.locator("#playerChart").boundingBox();
  expect(rankingsBox.y).toBeLessThan(clientsBox.y);

  // Clicking a Top Track opens Track Detail drawer with URL state, and clicking its Artist pivots to Artist Detail!
  await page.locator("#topTracksChart button.ranking-row").first().click();
  await expect(page.locator("#entityDetailLayer")).toBeVisible();
  await expect(page).toHaveURL(/entity_type=track/);
  await expect(page.locator("#entityDetailName")).toHaveText("Vltava");
  await page.locator("#entityDetailArtist").click();
  await expect(page).toHaveURL(/entity_type=artist/);
  await expect(page.locator("#entityDetailName")).toHaveText("Bedrich Smetana");
});

test("review page uses available_years, syncs metric across top lists, shows artist credits, and generates privacy-redacted PNG share card", async ({
  page,
}) => {
  const reviewMetricsRequested = [];
  await page.route("**/api/auth/status", (r) =>
    r.fulfill({ json: { auth_required: false } }),
  );
  await page.route("**/api/coverart*", (r) => r.fulfill({ status: 404 }));
  await page.route("**/api/stats/users*", (r) =>
    r.fulfill({ json: { users: ["ondrej"] } }),
  );
  await page.route("**/api/servers*", (r) =>
    r.fulfill({
      json: [{ id: "srv-secret-id", display_name: "Prague Server", url: "http://nd", username: "u", password_configured: true }],
    }),
  );
  await page.route("**/api/stats/review*", (route) => {
    const params = new URL(route.request().url()).searchParams;
    const metric = params.get("metric") || "plays";
    reviewMetricsRequested.push(metric);
    route.fulfill({
      json: {
        period: "year",
        year: 2026,
        month: null,
        metric,
        available_years: [2026, 2025],
        period_start: "2026-01-01",
        period_end: "2026-12-31",
        timezone: "Europe/Prague",
        source_id: "srv-secret-id",
        username: "ondrej-private",
        total_plays: 612,
        previous_total_plays: 500,
        plays_change_pct: 22.4,
        total_listen_sec: 144000,
        duration_quality: "reported",
        duration_coverage_pct: 100,
        unique_tracks: 185,
        active_days: 210,
        longest_streak_days: 19,
        first_played_at: "2026-01-01T09:00:00+01:00",
        last_played_at: "2026-12-28T23:00:00+01:00",
        biggest_month: "2026-10",
        first_recorded_tracks: 42,
        daily: [],
        monthly: Array.from({ length: 12 }, (_, m) => ({
          month: `2026-${String(m + 1).padStart(2, "0")}`,
          count: 51,
          total_listen_sec: 12000,
        })),
        hourly: Array.from({ length: 24 }, (_, h) => ({
          hour: h,
          count: 25,
          total_listen_sec: 6000,
        })),
        weekday: Array.from({ length: 7 }, (_, w) => ({
          weekday: w,
          count: 87,
          total_listen_sec: 20500,
        })),
        top_artists: [{ name: "Antonin Dvorak", count: 120, total_listen_sec: 36000, value: 120 }],
        top_albums:
          metric === "listen_time"
            ? [{ name: "Long Symphony", artist: "Antonin Dvorak", count: 20, total_listen_sec: 32000, value: 32000, album_id: "al-2", source_id: "srv-secret-id" }]
            : [{ name: "Slavonic Dances", artist: "Antonin Dvorak", count: 85, total_listen_sec: 14000, value: 85, album_id: "al-1", source_id: "srv-secret-id" }],
        top_tracks: [{ name: "Humoresque", artist: "Antonin Dvorak", album: "Miniatures", count: 48, total_listen_sec: 9600, value: 48, track_id: "tr-1", source_id: "srv-secret-id" }],
      },
    });
  });

  await page.goto("/review?year=2026&source_id=srv-secret-id&username=ondrej-private");
  await expect(page.locator("#reviewTopAlbums")).toContainText("Slavonic Dances");
  await expect(page.locator("#reviewTopAlbums")).toContainText("Antonin Dvorak");
  await expect(page.locator("#reviewTopTracks")).toContainText("Humoresque");
  await expect(page.locator("#reviewTopTracks")).toContainText("Antonin Dvorak");

  // Year menu shows only available_years (not 57 years down to 1970!)
  await page.locator("#reviewYearButton").click();
  const yearCount = await page.locator("#reviewYearMenu [role='option']").count();
  expect(yearCount).toBe(2);
  await page.keyboard.press("Escape");

  // Toggling metric updates top lists via API metric=listen_time
  await page.locator('#reviewMetricControl [data-review-metric="listen_time"]').click();
  await expect(page.locator("#reviewTopAlbums")).toContainText("Long Symphony");
  expect(reviewMetricsRequested).toContain("listen_time");

  // Open privacy-safe Share Card poster modal and verify rendered PNG canvas
  await page.locator("#reviewShareButton").click();
  await expect(page.locator("#reviewShareDialog")).toBeVisible();
  const canvasInfo = await page.evaluate(() => {
    const canvas = document.getElementById("reviewShareCanvas");
    if (!canvas) return null;
    const dataUrl = canvas.toDataURL("image/png");
    return {
      width: canvas.width,
      height: canvas.height,
      isPng: dataUrl.startsWith("data:image/png;base64,"),
      length: dataUrl.length,
    };
  });
  expect(canvasInfo).not.toBeNull();
  expect(canvasInfo.width).toBeGreaterThanOrEqual(1080);
  expect(canvasInfo.height).toBeGreaterThanOrEqual(1350);
  expect(canvasInfo.isPng).toBe(true);
  expect(canvasInfo.length).toBeGreaterThan(5000);
});

test("settings exposes online backup, managed viewer tokens, web artist backfill, and about project links", async ({
  page,
}) => {
  let backupRequested = false;
  let backfillRequested = false;
  const createdTokens = [];

  await page.route("**/api/auth/status", (r) =>
    r.fulfill({ json: { auth_required: true, access_level: "admin" } }),
  );
  await page.route("**/api/diagnostics", (r) =>
    r.fulfill({
      json: {
        schema_version: 16,
        category: "ready",
        configured_connection_count: 1,
        enabled_connection_count: 1,
        history_record_count: 50,
        healthy_collector_count: 1,
        degraded_collector_count: 0,
      },
    }),
  );
  await page.route("**/health/ready", (r) =>
    r.fulfill({
      json: {
        status: "ok",
        checks: { database: "ok", polling_task: "ok", upstream: "ok", persistence: "ok" },
        metrics: { poll_success_total: 1, poll_failure_total: 0, save_success_total: 1, save_failure_total: 0, active_sessions: 0 },
      },
    }),
  );
  await page.route("**/api/source/config", (r) =>
    r.fulfill({ json: { url: null, username: null, password_configured: false } }),
  );
  await page.route("**/api/servers", (r) =>
    r.fulfill({
      json: [
        {
          id: "srv-1",
          display_name: "Home Navidrome",
          url: "https://music.example.invalid",
          username: "admin",
          password_configured: true,
          enabled: true,
        },
      ],
    }),
  );
  await page.route("**/api/servers/srv-1/artist-backfill", (route) => {
    backfillRequested = true;
    return route.fulfill({
      json: {
        mode: "apply",
        source_id: "srv-1",
        tracks_checked: 5,
        tracks_resolved: 3,
        unresolved_tracks: 2,
        history_rows: 8,
        attempt_rows: 0,
        next_after_track_id: null,
        changes: [],
        updated: { history_rows: 8, attempt_rows: 0 },
      },
    });
  });
  await page.route("**/api/privacy/settings", (r) =>
    r.fulfill({ json: { retention_days: null, permanent: true } }),
  );
  await page.route("**/api/privacy/storage", (r) =>
    r.fulfill({
      json: { database_bytes: 65536, total_records: 50, history_records: 50, attempt_records: 0, estimated_data_bytes: 12000 },
    }),
  );
  await page.route("**/api/privacy/users", (r) =>
    r.fulfill({ json: [{ username: "ondrej", record_count: 50 }] }),
  );
  await page.route("**/api/privacy/users/*/delete/preview", (r) =>
    r.fulfill({ json: { records_to_delete: 50 } }),
  );
  await page.route("**/api/privacy/backup*", (r) => {
    backupRequested = true;
    return r.fulfill({
      status: 200,
      contentType: "application/gzip",
      headers: { "Content-Disposition": 'attachment; filename="navidrome-stat-backup.tar.gz"' },
      body: Buffer.from("fake-gzip"),
    });
  });
  await page.route("**/api/auth/viewer-tokens*", async (route) => {
    if (route.request().method() === "POST") {
      const body = JSON.parse(route.request().postData() || "{}");
      const item = {
        id: "vt-1",
        name: body.name || "Family",
        token: "nsv_test_generated_token_1234567890",
        token_preview: "nsv_test…7890",
        source_id: body.source_id || null,
        username: body.username || null,
        created_at: "2026-12-29T12:00:00Z",
      };
      createdTokens.push(item);
      return route.fulfill({ status: 201, json: item });
    }
    return route.fulfill({ json: createdTokens });
  });

  await page.goto("/settings#source");
  await expect(page.locator("[data-server-action='artist-backfill']")).toBeVisible();
  await page.locator("[data-server-action='artist-backfill']").click();
  await expect.poll(() => backfillRequested).toBe(true);

  await page.locator("#tab-privacy-btn").click();
  await expect(page.locator("#downloadBackupBtn")).toBeVisible();
  await page.locator("#downloadBackupBtn").click();
  await expect.poll(() => backupRequested).toBe(true);

  await page.locator("#viewerTokenName").fill("Living Room Tablet");
  await page.locator("#createViewerTokenBtn").click();
  await expect(page.locator("#viewerTokensSection")).toContainText("nsv_test_generated_token_1234567890");

  await page.locator("#tab-about-btn").click();
  const aboutHtml = await page.locator("#tab-about").innerHTML();
  expect(aboutHtml).toContain("https://navidrome-stat.stepaniah.me");
  expect(aboutHtml).toContain("https://ko-fi.com/stepaniah");
});
