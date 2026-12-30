import { test, expect } from "@playwright/test";

// 2x2 solid red PNG (RGB(255, 0, 0) so we can verify actual artwork pixels drawn onto Share Card canvas)
const RED_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP4z8AARAwQCgAf7gP9i18U1AAAAABJRU5ErkJggg==",
  "base64",
);

const BASE_DASHBOARD = {
  summary: {
    total_plays: 42,
    total_listen_sec: 12600,
    unique_tracks: 12,
    unique_artists: 4,
    unique_albums: 5,
    client_count: 1,
    active_days: 10,
    calendar_days: 30,
    average_daily_plays: 1.4,
    average_daily_listen_sec: 420,
    average_calendar_daily_plays: 1.4,
    average_calendar_daily_listen_sec: 420,
    average_active_daily_plays: 4.2,
    average_active_daily_listen_sec: 1260,
    previous_total_plays: 30,
    previous_total_listen_sec: 9000,
    plays_change_pct: 40,
    listen_change_pct: 40,
    listen_change_reason: "available",
    window_days: 30,
    duration_quality: "reported",
    duration_coverage_pct: 100,
  },
  players: [
    {
      client_name: "Feishin",
      count: 42,
      total_listen_sec: 12600,
      average_listen_sec: 300,
      transcoded_count: 0,
      transcoding_rate_pct: 0,
    },
  ],
  transcoding: [{ is_transcoding: 0, count: 42, total_listen_sec: 12600 }],
  hourly: [{ hour: 20, count: 42 }],
  daily: [{ date: "2026-12-28", count: 42 }],
  heatmap: [{ weekday: 0, hour: 20, count: 42 }],
  history: [
    {
      username: "ondrej",
      track_id: "",
      album_id: "",
      title: "Midnight Nocturne",
      artist: "Frédéric Chopin",
      album: "Nocturnes Vol. 2",
      play_count: 5,
      last_played_at: "2026-07-01T23:30:00+00:00",
      total_listen_sec: 1500,
      source_id: "srv-prague",
      source_name: "Prague HiFi",
    },
  ],
  servers: [
    { source_id: "srv-prague", source_name: "Prague HiFi", count: 30, total_listen_sec: 9000 },
    { source_id: "srv-brno", source_name: "Brno Vinyl", count: 12, total_listen_sec: 3600 },
  ],
  available_servers: [
    { id: "srv-prague", display_name: "Prague HiFi" },
    { id: "srv-brno", display_name: "Brno Vinyl" },
  ],
  top_artists: [
    {
      artist: "Antonín Dvořák",
      artist_id: "ar-dvorak",
      cover_art_id: "al-dvorak-1",
      source_id: "srv-brno",
      unique_tracks: 8,
      count: 25,
      total_listen_sec: 7500,
      value: 25,
    },
  ],
  top_albums: [
    {
      album: "Má vlast",
      artist: "Bedřich Smetana",
      album_id: "al-smetana",
      cover_art_id: "al-smetana",
      source_id: "srv-prague",
      count: 17,
      total_listen_sec: 5100,
      value: 17,
    },
  ],
  top_tracks: [
    {
      track_id: "",
      title: "Midnight Nocturne",
      artist: "Frédéric Chopin",
      album: "Nocturnes Vol. 2",
      album_id: "",
      cover_art_id: "",
      source_id: "srv-prague",
      source_name: "Prague HiFi",
      count: 11,
      total_listen_sec: 3300,
      value: 11,
    },
  ],
};

function makeReview(overrides = {}) {
  return {
    period: "year",
    year: 2026,
    month: null,
    metric: "plays",
    available_years: [2026, 2025],
    recorded_years: [2026, 2025],
    period_start: "2026-01-01",
    period_end: "2026-12-31",
    timezone: "UTC",
    source_id: null,
    username: null,
    total_plays: 420,
    previous_total_plays: 0,
    plays_change_pct: null,
    total_listen_sec: 120000,
    duration_quality: "reported",
    duration_coverage_pct: 100,
    unique_tracks: 95,
    active_days: 120,
    longest_streak_days: 14,
    first_played_at: "2026-01-04T10:00:00+00:00",
    last_played_at: "2026-12-28T21:00:00+00:00",
    biggest_month: "2026-10",
    first_recorded_tracks: 30,
    daily: [],
    calendar_daily: [{ date: "2026-10-18", count: 25, total_listen_sec: 7200 }],
    monthly: Array.from({ length: 12 }, (_, m) => ({
      month: `2026-${String(m + 1).padStart(2, "0")}`,
      count: m === 9 ? 110 : 28,
      total_listen_sec: m === 9 ? 36000 : 8000,
    })),
    monthly_leaders: [
      { month: "2026-10", artist: "Antonín Dvořák", count: 55, total_listen_sec: 18000, share_pct: 50 },
    ],
    hourly: Array.from({ length: 24 }, (_, h) => ({ hour: h, count: h === 21 ? 60 : 12, total_listen_sec: 2000 })),
    weekday: Array.from({ length: 7 }, (_, w) => ({ weekday: w, count: 60, total_listen_sec: 15000 })),
    weekday_hourly: Array.from({ length: 168 }, (_, idx) => ({
      weekday: Math.floor(idx / 24),
      hour: idx % 24,
      count: idx === 5 * 24 + 21 ? 40 : 2,
      total_listen_sec: 1200,
    })),
    signature: {
      unique_artists: 18,
      unique_albums: 24,
      top5_artist_share_pct: 61.5,
      short_play_count: 14,
      completion_rate_pct: 96.8,
      direct_play_pct: 91.0,
      album_session_runs: 19,
      peak_window: { weekday: 5, hour: 21, count: 40, total_listen_sec: 12000 },
    },
    top_artists: [
      {
        name: "Antonín Dvořák",
        artist_id: "ar-dvorak",
        cover_art_id: "al-dvorak-1",
        source_id: "srv-prague",
        unique_tracks: 14,
        count: 120,
        total_listen_sec: 42000,
        value: 120,
      },
    ],
    top_albums: [
      {
        name: "From the New World",
        artist: "Antonín Dvořák",
        album_id: "al-nw",
        cover_art_id: "al-nw",
        source_id: "srv-prague",
        unique_tracks: 4,
        count: 80,
        total_listen_sec: 28000,
        value: 80,
      },
    ],
    top_tracks: [
      {
        name: "Largo",
        artist: "Antonín Dvořák",
        album: "From the New World",
        track_id: "tr-largo",
        album_id: "al-nw",
        cover_art_id: "al-nw",
        source_id: "srv-prague",
        count: 42,
        total_listen_sec: 16200,
        value: 42,
      },
    ],
    new_tracks: [],
    returning_albums: [],
    rising_artist: {
      name: "Bill Evans",
      artist_id: "ar-evans",
      cover_art_id: "al-evans",
      source_id: "srv-prague",
      count: 48,
      previous_count: 12,
      total_listen_sec: 14400,
      previous_listen_sec: 3600,
      value: 14400,
    },
    ...overrides,
  };
}

test("dashboard Review pill, IANA timezone + Recent Plays tz, metric forwarding, artwork provenance, ID-less track album, dynamic pivot ARIA, and cross-page links", async ({
  page,
}) => {
  const dashboardRequests = [];
  const coverRequests = [];
  const entityDetailRequests = [];

  await page.addInitScript(() => {
    localStorage.setItem("navidrome-language", "en");
    localStorage.setItem("navidrome-timezone", "Asia/Tokyo");
  });
  await page.route("**/api/auth/status", (r) => r.fulfill({ json: { auth_required: false } }));
  await page.route("**/api/stats/collection-status*", (r) =>
    r.fulfill({ json: { status: "live", mixed_collection: false } }),
  );
  await page.route("**/api/stats/users*", (r) => r.fulfill({ json: { users: ["ondrej"] } }));
  await page.route("**/api/diagnostics", (r) => r.fulfill({ json: { history_record_count: 42 } }));
  await page.route("**/api/stats/now-playing*", (r) =>
    r.fulfill({
      json: [
        {
          username: "ondrej",
          title: "Live Piece",
          artist: "Antonín Dvořák",
          album: "Slavonic Dances",
          track_id: "lb-rec-1",
          client_name: "Feishin",
          seconds_elapsed: 45,
          source_id: "listenbrainz",
          source_name: "ListenBrainz",
        },
      ],
    }),
  );
  await page.route("**/api/coverart*", (route) => {
    coverRequests.push(new URL(route.request().url()));
    return route.fulfill({ status: 200, contentType: "image/png", body: RED_PNG });
  });
  await page.route("**/api/stats/album-cover*", (route) => {
    coverRequests.push(new URL(route.request().url()));
    return route.fulfill({ status: 200, contentType: "image/png", body: RED_PNG });
  });
  await page.route("**/api/stats/dashboard*", (route) => {
    dashboardRequests.push(new URL(route.request().url()));
    return route.fulfill({ json: BASE_DASHBOARD });
  });
  await page.route("**/api/stats/relations*", (r) =>
    r.fulfill({
      json: {
        dimension: "artist",
        metric: "plays",
        grain: "day",
        comparison_available: false,
        duration_coverage_pct: 100,
        reported_duration_pct: 100,
        scatter: [],
        trend: [],
        matrix: [
          {
            key: "artist:Antonín Dvořák",
            label: "Antonín Dvořák",
            points: [{ daypart: "evening", play_count: 10, total_listen_sec: 3000 }],
          },
        ],
        client_matrix: {
          mode: "client",
          clients: ["Feishin"],
          rows: [
            {
              key: "artist:Antonín Dvořák",
              label: "Antonín Dvořák",
              points: [{ client_name: "Feishin", play_count: 10, total_listen_sec: 3000 }],
            },
          ],
        },
        comparison: [],
      },
    }),
  );
  await page.route("**/api/stats/entity-detail*", (route) => {
    entityDetailRequests.push(new URL(route.request().url()));
    return route.fulfill({
      json: {
        entity_type: "track",
        name: "Midnight Nocturne",
        artist: "Frédéric Chopin",
        album: "Nocturnes Vol. 2",
        entity_id: null,
        entity_source_id: "srv-prague",
        metric: "listen_time",
        total_plays: 11,
        total_listen_sec: 3300,
        duration_quality: "reported",
        unique_tracks: 1,
        average_listen_sec: 300,
        first_played_at: "2026-07-01T23:30:00+00:00",
        last_played_at: "2026-07-01T23:30:00+00:00",
        current_rank: 1,
        previous_rank: null,
        rank_change: null,
        comparison_available: false,
        trend: [],
        top_tracks: [],
        recent_plays: [],
      },
    });
  });

  await page.setViewportSize({ width: 1152, height: 840 });
  await page.goto("/");

  // 1. Review header pill shows visible text label while keeping title/aria-label = "Listening Review"
  const reviewLink = page.locator("#reviewLink");
  await expect(reviewLink).toHaveAttribute("title", "Listening Review");
  await expect(reviewLink).toHaveAttribute("aria-label", "Listening Review");
  await expect(reviewLink.locator(".header-action-label")).toBeVisible();
  await expect(reviewLink.locator(".header-action-label")).toHaveText("Review");

  // 2. Saved IANA timezone Asia/Tokyo is respected by dashboard requests AND Recent Plays timestamp (23:30 UTC -> Jul 2, 08:30 JST)
  await expect.poll(() => dashboardRequests.some((u) => u.searchParams.get("timezone") === "Asia/Tokyo")).toBe(true);
  await expect(page.locator("#historyTable .history-cell-played").first()).toContainText(/Jul 2.*08:30/);

  // 3. All-servers Top Artists uses entry.source_id (srv-brno) + entry.cover_art_id (al-dvorak-1); Now Playing passes album & artist
  await expect
    .poll(() =>
      coverRequests.some(
        (u) =>
          u.pathname === "/api/coverart" &&
          u.searchParams.get("source_id") === "srv-brno" &&
          u.searchParams.get("id") === "al-dvorak-1",
      ),
    )
    .toBe(true);
  await expect
    .poll(() =>
      coverRequests.some(
        (u) =>
          u.pathname === "/api/coverart" &&
          u.searchParams.get("source_id") === "listenbrainz" &&
          u.searchParams.get("album") === "Slavonic Dances" &&
          u.searchParams.get("artist") === "Antonín Dvořák",
      ),
    )
    .toBe(true);

  // 4. Toggling metric forwards metric=listen_time into #reviewLink AND ID-less Top Track forwards album + metric to entity-detail
  await page.locator('#rankingMetricControl [data-ranking-metric="listen_time"]').click();
  await expect(reviewLink).toHaveAttribute("href", /metric=listen_time/);
  await page.locator("#topTracksChart button.ranking-row").first().click();
  await expect(page.locator("#entityDetailLayer")).toBeVisible();
  await expect.poll(() => entityDetailRequests.length).toBeGreaterThanOrEqual(1);
  const detailQuery = entityDetailRequests[entityDetailRequests.length - 1].searchParams;
  expect(detailQuery.get("metric")).toBe("listen_time");
  expect(detailQuery.get("album")).toBe("Nocturnes Vol. 2");
  await page.locator("#entityDetailClose").click();

  // 5. Dynamic pivot ARIA label updates when switching cross-pivot matrix to Client
  const matrixChart = page.locator("#relationMatrixChart");
  await expect(matrixChart).toHaveAttribute("aria-label", /daypart/i);
  await page.locator('[data-matrix-pivot="client"]').click();
  await expect(matrixChart).toHaveAttribute("aria-label", /client/i);

  // 6. /history forwards active source_id, username, timezone, artist_mode to /review
  await page.route("**/api/stats/listens*", (r) => r.fulfill({ json: { items: [], next_cursor: null } }));
  await page.goto("/history?source_id=srv-prague&username=ondrej&timezone=Asia%2FTokyo&artist_mode=separate");
  const historyReviewLink = page.locator("#historyReviewLink");
  await expect(historyReviewLink).toBeVisible();
  const historyReviewHref = new URL(await historyReviewLink.getAttribute("href"), "http://127.0.0.1:39422");
  expect(historyReviewHref.pathname).toBe("/review");
  expect(historyReviewHref.searchParams.get("source_id")).toBe("srv-prague");
  expect(historyReviewHref.searchParams.get("username")).toBe("ondrej");
  expect(historyReviewHref.searchParams.get("timezone")).toBe("Asia/Tokyo");
  expect(historyReviewHref.searchParams.get("artist_mode")).toBe("separate");

  // 7. /settings header includes link to /review
  await page.route("**/api/privacy/**", (r) => r.fulfill({ json: {} }));
  await page.route("**/api/source/config", (r) => r.fulfill({ json: { url: "", username: "", password_configured: false } }));
  await page.route("**/api/servers", (r) => r.fulfill({ json: [] }));
  await page.route("**/health/ready", (r) => r.fulfill({ json: { status: "ok", checks: { upstream: "ok" } } }));
  await page.goto("/settings");
  await expect(page.locator('header.page-header a[href="/review"]')).toBeVisible();
});

test("review Jan 1 implicit-year rollover, early-year prior-year shortcut, and actionable empty states (admin vs viewer)", async ({
  page,
}) => {
  const requestedUrls = [];
  const currentCalYear = new Date().getUTCFullYear();
  const prevCalYear = currentCalYear - 1;

  await page.route("**/api/auth/status", (r) => r.fulfill({ json: { auth_required: false } }));
  await page.route("**/api/coverart*", (r) => r.fulfill({ status: 404 }));
  await page.route("**/api/stats/users*", (r) => r.fulfill({ json: { users: [] } }));
  await page.route("**/api/stats/servers*", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/servers", (r) => r.fulfill({ json: [] }));

  // 1. Opening /review without ?year= omits year param and syncs to backend-resolved year (e.g. 2025)
  await page.route("**/api/stats/review*", (route) => {
    const u = new URL(route.request().url());
    requestedUrls.push(u);
    const explicitYear = u.searchParams.get("year");
    const year = explicitYear ? Number(explicitYear) : 2025;
    return route.fulfill({
      json: makeReview({
        year,
        available_years: [currentCalYear, 2025],
        recorded_years: [2025],
      }),
    });
  });

  await page.goto("/review?timezone=UTC");
  await expect(page.locator("#reviewYearButtonLabel")).toHaveText("2025");
  await expect(page).toHaveURL(/year=2025/);
  expect(requestedUrls[0].searchParams.has("year")).toBe(false);

  // 2. Early-year sparse current year shows prior-year shortcut callout and jumps on 1 click
  await page.unroute("**/api/stats/review*");
  await page.route("**/api/stats/review*", (route) => {
    const u = new URL(route.request().url());
    const year = Number(u.searchParams.get("year") || currentCalYear);
    return route.fulfill({
      json: makeReview({
        year,
        active_days: year === currentCalYear ? 8 : 210,
        available_years: [currentCalYear, prevCalYear],
        recorded_years: [currentCalYear, prevCalYear],
      }),
    });
  });
  await page.goto(`/review?year=${currentCalYear}&timezone=UTC`);
  const callout = page.locator("#reviewPriorYearCallout");
  await expect(callout).toBeVisible();
  await expect(callout).toContainText(String(prevCalYear));
  await callout.locator("button").click();
  await expect(page.locator("#reviewYearButtonLabel")).toHaveText(String(prevCalYear));
  await expect(callout).toBeHidden();

  // 3. Empty year with populated recorded_years offers 1-click pills
  await page.unroute("**/api/stats/review*");
  await page.route("**/api/stats/review*", (route) => {
    const u = new URL(route.request().url());
    const year = Number(u.searchParams.get("year") || currentCalYear);
    if (year === 2024) {
      return route.fulfill({
        json: makeReview({
          year: 2024,
          total_plays: 0,
          active_days: 0,
          available_years: [2025, 2024],
          recorded_years: [2025],
        }),
      });
    }
    return route.fulfill({
      json: makeReview({
        year: 2025,
        total_plays: 120,
        available_years: [2025, 2024],
        recorded_years: [2025],
      }),
    });
  });
  await page.goto("/review?year=2024&timezone=UTC");
  await expect(page.locator("#reviewEmpty")).toBeVisible();
  await page.locator("#reviewEmptyYearPills button", { hasText: "2025" }).click();
  await expect(page.locator("#reviewContent")).toBeVisible();
  await expect(page.locator("#reviewYearButtonLabel")).toHaveText("2025");

  // 4. Fresh install (recorded_years: []) shows explanation + /settings#source for admin, hides link for viewer
  await page.unroute("**/api/stats/review*");
  await page.route("**/api/stats/review*", (route) =>
    route.fulfill({
      json: makeReview({
        year: currentCalYear,
        total_plays: 0,
        active_days: 0,
        available_years: [currentCalYear],
        recorded_years: [],
      }),
    }),
  );
  await page.goto(`/review?year=${currentCalYear}&timezone=UTC`);
  await expect(page.locator("#reviewEmptySetup")).toBeVisible();
  await expect(page.locator("#reviewEmptySettingsLink")).toBeVisible();
  await expect(page.locator("#reviewEmptySettingsLink")).toHaveAttribute("href", "/settings#source");

  await page.unroute("**/api/auth/status");
  await page.route("**/api/auth/status", (r) =>
    r.fulfill({ json: { auth_required: true, access_level: "viewer" } }),
  );
  await page.reload();
  await expect(page.locator("#reviewEmptySetup")).toBeVisible();
  await expect(page.locator("#reviewEmptySettingsLink")).toBeHidden();
});

test("review null comparison, Album Immersion copy, metric persistence, eager Share Card cover preloading, monthly Share Card, and modal inert/Shift+Tab trap", async ({
  page,
}) => {
  const coverUrls = [];
  await page.route("**/api/auth/status", (r) => r.fulfill({ json: { auth_required: false } }));
  await page.route("**/api/stats/users*", (r) => r.fulfill({ json: { users: [] } }));
  await page.route("**/api/stats/servers*", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/servers", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/coverart*", (route) => {
    coverUrls.push(new URL(route.request().url()));
    return route.fulfill({ status: 200, contentType: "image/png", body: RED_PNG });
  });
  await page.route("**/api/stats/review*", (route) => {
    const u = new URL(route.request().url());
    const period = u.searchParams.has("month") ? "month" : "year";
    const metric = u.searchParams.get("metric") || "plays";
    return route.fulfill({
      json: makeReview({
        period,
        month: period === "month" ? Number(u.searchParams.get("month")) : null,
        metric,
        plays_change_pct: null,
        daily:
          period === "month"
            ? [
                { date: "2026-10-05", count: 20, total_listen_sec: 1200 },
                { date: "2026-10-19", count: 6, total_listen_sec: 9600 },
              ]
            : [],
        top_albums: period === "month" ? [] : makeReview().top_albums,
      }),
    });
  });

  // Load with ?metric=listen_time at top of page (below-the-fold lazy images not scrolled into view)
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/review?year=2026&metric=listen_time&timezone=UTC");
  await expect(page.locator("#reviewContent")).toBeVisible();

  // Null plays_change_pct must NOT render "0% vs previous year"
  await expect(page.locator("#reviewPlayChange")).toHaveText("");

  // Metric restored from URL and persisted; rising artist uses duration units
  await expect(page.locator('#reviewMetricControl [data-review-metric="listen_time"]')).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page).toHaveURL(/metric=listen_time/);
  await expect(page.locator("#reviewRisingArtist")).toContainText("1h 0m → 4h 0m");

  // Album immersion meta does not duplicate the count and does not say "full-album"
  await expect(page.locator("#reviewSigAlbumRunsValue")).toHaveText("19");
  await expect(page.locator("#reviewSigAlbumRunsMeta")).not.toContainText("19");
  await expect(page.locator("#reviewSigAlbumRunsMeta")).not.toContainText(/full-album/i);

  // Open Share Card directly from top of page -> eagerly preloads cover images & draws real red artwork pixels onto #1 sleeve (x=800, y=180)
  await page.locator("#reviewShareButton").click();
  await expect(page.locator("#reviewShareDialog")).toBeVisible();
  await expect(page.locator("#reviewApp")).toHaveJSProperty("inert", true);
  await expect
    .poll(() =>
      page.evaluate(() => {
        const canvas = document.getElementById("reviewShareCanvas");
        const ctx = canvas.getContext("2d");
        const [r, g, b] = ctx.getImageData(818, 192, 1, 1).data;
        return { r, g, b };
      }),
    )
    .toEqual({ r: 255, g: 0, b: 0 });
  expect(coverUrls.some((u) => u.searchParams.get("id") === "al-nw")).toBe(true);

  // Shift+Tab when focus is on #reviewShareModal itself stays trapped inside modal (moves to last focusable)
  await page.locator("#reviewShareModal").focus();
  await page.keyboard.press("Shift+Tab");
  expect(await page.evaluate(() => document.activeElement?.id)).toBe("reviewShareDownload");

  await page.locator("#reviewShareClose").click();
  await expect(page.locator("#reviewShareDialog")).toBeHidden();
  await expect(page.locator("#reviewApp")).toHaveJSProperty("inert", false);

  // Monthly review in listen_time picks busiest day by total_listen_sec (2026-10-19, not 2026-10-05)
  // and Monthly Share Card draws Peak day + NO. 01 ARTIST when top_albums is empty (never NO. 01 PRESSING or Crowned month)
  await page.addInitScript(() => {
    window.__canvasTexts = [];
    const origFillText = CanvasRenderingContext2D.prototype.fillText;
    CanvasRenderingContext2D.prototype.fillText = function patchedFillText(text, ...rest) {
      window.__canvasTexts.push(String(text));
      return origFillText.call(this, text, ...rest);
    };
  });
  await page.goto("/review?period=month&year=2026&month=10&metric=listen_time&timezone=UTC");
  await expect(page.locator("#reviewBiggestMonth")).toHaveText("2026-10-19");
  await page.evaluate(() => {
    window.__canvasTexts = [];
  });
  await page.locator("#reviewShareButton").click();
  await expect(page.locator("#reviewShareDialog")).toBeVisible();
  const drawnTexts = await page.evaluate(() => window.__canvasTexts);
  expect(drawnTexts).toContain("Peak day");
  expect(drawnTexts).toContain("2026-10-19");
  expect(drawnTexts).not.toContain("Crowned month");
  expect(drawnTexts).not.toContain("Peak month");
  expect(drawnTexts).toContain("NO. 01 ARTIST");
  expect(drawnTexts).not.toContain("NO. 01 PRESSING");
  expect(drawnTexts.some((txt) => /19 consecutive sessions/.test(txt))).toBe(true);
});

test("multi-server viewer sees human-readable server names on /review and login error is visible on /review and /history", async ({
  page,
}) => {
  // 1. Multi-server read-only viewer: /api/servers returns 403, /api/stats/servers returns server display names
  await page.route("**/api/auth/status", (r) =>
    r.fulfill({ json: { auth_required: true, access_level: "viewer", source_id: null, username: null } }),
  );
  await page.route("**/api/servers", (r) => r.fulfill({ status: 403, json: { detail: "Forbidden" } }));
  await page.route("**/api/stats/servers*", (r) =>
    r.fulfill({
      json: [
        { source_id: "srv-prague", source_name: "Prague HiFi", count: 200, total_listen_sec: 60000 },
        { source_id: "srv-brno", source_name: "Brno Vinyl", count: 100, total_listen_sec: 30000 },
      ],
    }),
  );
  await page.route("**/api/stats/users*", (r) => r.fulfill({ json: { users: ["ondrej"] } }));
  await page.route("**/api/coverart*", (r) => r.fulfill({ status: 404 }));
  await page.route("**/api/stats/review*", (r) =>
    r.fulfill({ json: makeReview({ source_id: "srv-prague" }) }),
  );

  await page.goto("/review?year=2026&source_id=srv-prague&timezone=UTC");
  await expect(page.locator("#reviewSourceControl")).toBeVisible();
  await expect(page.locator("#reviewSourceButtonLabel")).toHaveText("Prague HiFi");
  await expect(page.locator("#reviewScope")).toContainText("Server: Prague HiFi");

  // 2. Invalid token error message is visible on /review login overlay
  await page.unroute("**/api/auth/status");
  await page.route("**/api/auth/status", (r) =>
    r.fulfill({ json: { auth_required: true, access_level: null } }),
  );
  await page.route("**/api/auth/login", (r) =>
    r.fulfill({ status: 401, json: { detail: "Unauthorized" } }),
  );
  await page.goto("/review");
  await expect(page.locator("#loginOverlay")).toBeVisible();
  await page.locator("#loginToken").fill("wrong-token");
  await page.locator("#loginForm button[type=submit]").click();
  await expect(page.locator("#loginError")).toBeVisible();
  await expect(page.locator("#loginError")).toContainText("Invalid token");

  // 3. Invalid token error message is visible on /history login overlay
  await page.goto("/history");
  await expect(page.locator("#loginOverlay")).toBeVisible();
  await page.locator("#loginToken").fill("wrong-token");
  await page.locator("#loginForm button[type=submit]").click();
  await expect(page.locator("#loginError")).toBeVisible();
  await expect(page.locator("#loginError")).toContainText("Invalid token");
});

test("settings clears one-time viewer token on revoke/401, redirects viewer login, preserves rows on token-list error, paginates backfill, re-enables diagnostics button, and localizes retention slider", async ({
  page,
}) => {
  let tokenListShouldFail = false;
  let tokens = [];
  const backfillCalls = [];
  let backfillScenario = "paginated";

  await page.route("**/api/auth/status", (r) =>
    r.fulfill({ json: { auth_required: true, access_level: "admin" } }),
  );
  await page.route("**/api/diagnostics", (r) =>
    r.fulfill({
      json: {
        schema_version: 16,
        category: "connected_no_plays",
        configured_connection_count: 1,
        enabled_connection_count: 1,
        history_record_count: 0,
        healthy_collector_count: 1,
        degraded_collector_count: 0,
      },
    }),
  );
  await page.route("**/health/ready", (r) =>
    r.fulfill({ json: { status: "ok", checks: { upstream: "ok" } } }),
  );
  await page.route("**/api/source/config", (r) =>
    r.fulfill({ json: { url: "", username: "", password_configured: false } }),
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
  await page.route("**/api/servers/srv-1/artist-backfill", async (route) => {
    const body = route.request().postDataJSON();
    backfillCalls.push(body);
    if (backfillScenario === "unresolved") {
      return route.fulfill({
        json: {
          mode: "apply",
          source_id: "srv-1",
          tracks_checked: 4,
          tracks_resolved: 0,
          unresolved_tracks: 4,
          history_rows: 0,
          attempt_rows: 0,
          next_after_track_id: null,
          changes: [],
          updated: { history_rows: 0, attempt_rows: 0 },
        },
      });
    }
    if (!body.after_track_id) {
      return route.fulfill({
        json: {
          mode: "apply",
          source_id: "srv-1",
          tracks_checked: 200,
          tracks_resolved: 0,
          unresolved_tracks: 200,
          history_rows: 0,
          attempt_rows: 0,
          next_after_track_id: "tr-200",
          changes: [],
          updated: { history_rows: 0, attempt_rows: 0 },
        },
      });
    }
    return route.fulfill({
      json: {
        mode: "apply",
        source_id: "srv-1",
        tracks_checked: 5,
        tracks_resolved: 3,
        unresolved_tracks: 2,
        history_rows: 7,
        attempt_rows: 0,
        next_after_track_id: null,
        changes: [],
        updated: { history_rows: 7, attempt_rows: 0 },
      },
    });
  });
  await page.route("**/api/privacy/settings", (r) =>
    r.fulfill({ json: { retention_days: 1095, permanent: false } }),
  );
  await page.route("**/api/privacy/retention/preview*", (r) =>
    r.fulfill({
      json: {
        retention_days: 1095,
        total_records: 10,
        records_to_delete: 0,
        database_bytes: 65536,
        bytes_to_delete: 0,
      },
    }),
  );
  await page.route("**/api/privacy/storage", (r) =>
    r.fulfill({
      json: { database_bytes: 65536, total_records: 10, history_records: 10, attempt_records: 0, estimated_data_bytes: 1024 },
    }),
  );
  await page.route("**/api/privacy/users", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/supporter", (r) =>
    r.fulfill({
      json: {
        supporter: {
          active: false,
          status: "inactive",
          tier: null,
          issued_at: null,
          key_preview: null,
          order_preview: null,
          origin: "none",
          env_configured: false,
          can_edit: true,
          can_clear: false,
          show_in_header: true,
        },
      },
    }),
  );
  await page.route("**/api/auth/viewer-tokens**", async (route) => {
    const method = route.request().method();
    if (method === "POST") {
      const item = {
        id: "vt-99",
        name: "Wall Tablet",
        token: "nsv_secret_once_99999",
        token_preview: "nsv_secr…9999",
        source_id: null,
        username: null,
        created_at: "2026-12-30T00:00:00Z",
      };
      tokens = [item];
      return route.fulfill({ status: 201, json: item });
    }
    if (method === "DELETE") {
      tokens = [];
      return route.fulfill({ status: 200, json: { status: "revoked" } });
    }
    if (tokenListShouldFail) {
      return route.fulfill({ status: 500, json: { detail: "db error" } });
    }
    return route.fulfill({ json: tokens });
  });

  const pageErrors = [];
  page.on("pageerror", (e) => pageErrors.push(e.message));

  await page.goto("/settings#source");

  // 1. Diagnostics refresh button does not crash on null event.currentTarget and re-enables cleanly
  const diagBtn = page.locator("#connectionGuidanceAction");
  await expect(diagBtn).toHaveAttribute("data-action", "refresh");
  await diagBtn.click();
  await expect(diagBtn).toBeEnabled();
  expect(pageErrors).toEqual([]);

  // 2. Web artist backfill paginates via next_after_track_id and resolves page 2
  const backfillBtn = page.locator("[data-server-action='artist-backfill']");
  await backfillBtn.click();
  await expect(page.locator(".server-test-status")).toContainText("Resolved 3 tracks (7 history rows updated).");
  expect(backfillCalls.map((c) => c.after_track_id || "")).toEqual(["", "tr-200"]);

  // 3. When tracks_checked > 0 && tracks_resolved === 0, reports unresolved state (NOT "No missing artist credits found")
  backfillScenario = "unresolved";
  await backfillBtn.click();
  await expect(page.locator(".server-test-status")).not.toContainText("No missing artist credits found");
  await expect(page.locator(".server-test-status")).toContainText("4");

  // 4. Retention slider label re-localizes on language switch
  await page.locator("#tab-privacy-btn").click();
  await expect(page.locator("#retentionValue")).toHaveText("1,095 days");
  await page.locator("#tab-preferences-btn").click();
  await page.locator("#languageSelectButton").click();
  await page.getByRole("option", { name: "简体中文" }).click();
  await page.locator("#tab-privacy-btn").click();
  await expect(page.locator("#retentionValue")).toContainText("天");
  await page.locator("#tab-preferences-btn").click();
  await page.locator("#languageSelectButton").click();
  await page.getByRole("option", { name: "English" }).click();
  await page.locator("#tab-privacy-btn").click();

  // Viewer token created box clears when revoked; list failure preserves existing rows and shows error
  await page.locator("#viewerTokenName").fill("Wall Tablet");
  await page.locator("#createViewerTokenBtn").click();
  await expect(page.locator("#viewerTokenCreatedBox")).toBeVisible();
  await expect(page.locator("#viewerTokenCreatedValue")).toHaveText("nsv_secret_once_99999");
  await expect(page.locator("#viewerTokensList .viewer-token-row")).toHaveCount(1);

  // Verify execCommand('copy') returning false does NOT claim "Copied"
  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
    document.execCommand = () => false;
  });
  await page.locator("#copyViewerTokenBtn").click();
  await expect(page.locator("#copyViewerTokenBtn")).toHaveText("Copy token");
  await expect(page.locator("#settingsBanner")).toBeVisible();

  // Subsequent list fetch failure after POST keeps existing row visible and shows error instead of empty message
  tokenListShouldFail = true;
  await page.locator("#viewerTokenName").fill("Kitchen Speaker");
  await page.locator("#createViewerTokenBtn").click();
  await expect(page.locator("#viewerTokensList .viewer-token-row")).toHaveCount(1);
  await expect(page.locator("#viewerTokensEmpty")).toBeHidden();
  await expect(page.locator("#viewerTokensError")).toBeVisible();
  tokenListShouldFail = false;

  // Revoking the newly created token clears the one-time secret box
  page.once("dialog", (d) => d.accept());
  await page.locator("#viewerTokensList button.danger").first().click();
  await expect(page.locator("#viewerTokenCreatedBox")).toBeHidden();
  await expect(page.locator("#viewerTokenCreatedValue")).toHaveText("");

  // Re-create token, then trigger 401 -> one-time secret clears immediately; signing in as viewer redirects to /
  await page.locator("#viewerTokenName").fill("Second Tablet");
  await page.locator("#createViewerTokenBtn").click();
  await expect(page.locator("#viewerTokenCreatedBox")).toBeVisible();

  await page.unroute("**/api/privacy/storage");
  await page.route("**/api/privacy/storage", (r) => r.fulfill({ status: 401, json: { detail: "Unauthorized" } }));
  await page.route("**/api/privacy/retention/preview*", (r) => r.fulfill({ status: 401, json: { detail: "Unauthorized" } }));
  await page.locator("#modePermanent").click();
  await expect(page.locator("#loginOverlay")).toBeVisible();
  await expect(page.locator("#viewerTokenCreatedBox")).toBeHidden();
  await expect(page.locator("#viewerTokenCreatedValue")).toHaveText("");

  await page.route("**/api/auth/login", (r) =>
    r.fulfill({ json: { authenticated: true, access_level: "viewer", source_id: null, username: null } }),
  );
  await page.route("**/api/stats/**", (r) => r.fulfill({ json: BASE_DASHBOARD }));
  await page.locator("#loginToken").fill("nsv_viewer_token");
  await page.locator("#loginForm button[type=submit]").click();
  await expect(page).toHaveURL(/\/$/);
});

test("Stage C: Share Card async export cancels on dialog close / user switch, and ID-less empty-album track forwards album=", async ({
  page,
}) => {
  // 1. Share Card async export snapshot isolation (download & copy cancelled if dialog closed & user switched mid-cover-load)
  let releaseAliceCover;
  const aliceCoverBlocked = new Promise((resolve) => {
    releaseAliceCover = resolve;
  });
  let aliceCoverRequested;
  const aliceCoverRequestedPromise = new Promise((resolve) => {
    aliceCoverRequested = resolve;
  });

  await page.addInitScript(() => {
    window.__shareDownloads = [];
    window.__clipboardWrites = 0;
    const origClick = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function patchedClick(...args) {
      if (this.download) {
        window.__shareDownloads.push({ download: this.download, href: this.href });
        return;
      }
      return origClick.apply(this, args);
    };
    window.ClipboardItem = class FakeClipboardItem {
      constructor(items) {
        this.items = items;
      }
    };
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        write: async () => {
          window.__clipboardWrites += 1;
        },
      },
    });
  });

  await page.route("**/api/auth/status", (r) => r.fulfill({ json: { auth_required: false } }));
  await page.route("**/api/stats/users*", (r) => r.fulfill({ json: { users: ["alice", "bob"] } }));
  await page.route("**/api/stats/servers*", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/servers", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/coverart*", async (route) => {
    const u = new URL(route.request().url());
    if (u.searchParams.get("id") === "al-alice-slow") {
      aliceCoverRequested();
      await aliceCoverBlocked;
    }
    return route.fulfill({ status: 200, contentType: "image/png", body: RED_PNG });
  });
  await page.route("**/api/stats/review*", (route) => {
    const u = new URL(route.request().url());
    const user = u.searchParams.get("username") || "alice";
    return route.fulfill({
      json: makeReview({
        username: user,
        top_albums: [
          {
            name: user === "bob" ? "Bob Secret Album" : "Alice Slow Album",
            artist: user === "bob" ? "Bob Artist" : "Alice Artist",
            album_id: user === "bob" ? "al-bob" : "al-alice-slow",
            cover_art_id: user === "bob" ? "al-bob" : "al-alice-slow",
            source_id: "srv-prague",
            unique_tracks: 4,
            count: 50,
            total_listen_sec: 15000,
            value: 50,
          },
        ],
        top_artists: [],
        top_tracks: [],
      }),
    });
  });

  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/review?year=2026&username=alice&timezone=UTC");
  await expect(page.locator("#reviewContent")).toBeVisible();

  await page.locator("#reviewShareButton").click();
  await expect(page.locator("#reviewShareDialog")).toBeVisible();
  await aliceCoverRequestedPromise;

  // Enable includeUsername on Alice's share card, start Download while cover is still loading
  await page.locator("#reviewShareShowUser").check();
  await page.locator("#reviewShareDownload").click();
  // Also start Copy while cover is still loading, then close dialog and switch to Bob before cover resolves
  await page.locator("#reviewShareCopy").click();
  await page.locator("#reviewShareClose").click();
  await expect(page.locator("#reviewShareDialog")).toBeHidden();

  await page.locator("#reviewUserButton").click();
  await page.locator("#reviewUserMenu [role='option']", { hasText: "bob" }).click();
  await expect(page.locator("#reviewScope")).toContainText("bob");

  // Now unblock Alice's slow cover request and give microtasks/toBlob a chance to run
  releaseAliceCover();
  await page.waitForTimeout(150);

  // Neither Download nor Copy may fire after closing the dialog / switching to Bob!
  expect(await page.evaluate(() => window.__shareDownloads)).toEqual([]);
  expect(await page.evaluate(() => window.__clipboardWrites)).toBe(0);

  // 2. ID-less empty-album track on Dashboard forwards entity_album= in URL and album= to /api/stats/entity-detail
  const entityDetailRequests = [];
  await page.route("**/api/stats/collection-status*", (r) =>
    r.fulfill({ json: { status: "live", mixed_collection: false } }),
  );
  await page.route("**/api/diagnostics", (r) => r.fulfill({ json: { history_record_count: 10 } }));
  await page.route("**/api/stats/now-playing*", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/stats/relations*", (r) =>
    r.fulfill({
      json: {
        dimension: "artist",
        metric: "plays",
        grain: "day",
        comparison_available: false,
        duration_coverage_pct: 100,
        reported_duration_pct: 100,
        scatter: [],
        trend: [],
        matrix: [],
        comparison: [],
      },
    }),
  );
  await page.route("**/api/stats/dashboard*", (r) =>
    r.fulfill({
      json: {
        ...BASE_DASHBOARD,
        top_tracks: [
          {
            track_id: "",
            title: "Loose Recording",
            artist: "Solo Artist",
            album: "",
            album_id: "",
            cover_art_id: "",
            source_id: "srv-prague",
            source_name: "Prague HiFi",
            count: 7,
            total_listen_sec: 1400,
            value: 7,
          },
        ],
      },
    }),
  );
  await page.route("**/api/stats/entity-detail*", (route) => {
    entityDetailRequests.push(new URL(route.request().url()));
    return route.fulfill({
      json: {
        entity_type: "track",
        name: "Loose Recording",
        artist: "Solo Artist",
        album: null,
        entity_id: null,
        entity_source_id: "srv-prague",
        metric: "plays",
        total_plays: 7,
        total_listen_sec: 1400,
        duration_quality: "reported",
        unique_tracks: 1,
        average_listen_sec: 200,
        first_played_at: "2026-07-01T10:00:00+00:00",
        last_played_at: "2026-07-01T10:00:00+00:00",
        current_rank: 1,
        previous_rank: null,
        rank_change: null,
        comparison_available: false,
        trend: [],
        top_tracks: [],
        recent_plays: [],
      },
    });
  });

  await page.goto("/");
  await page.locator("#topTracksChart button.ranking-row").first().click();
  await expect(page.locator("#entityDetailLayer")).toBeVisible();
  await expect.poll(() => entityDetailRequests.length).toBeGreaterThanOrEqual(1);
  const currentUrl = new URL(page.url());
  expect(currentUrl.searchParams.has("entity_album")).toBe(true);
  expect(currentUrl.searchParams.get("entity_album")).toBe("");
  const detailParams = entityDetailRequests[entityDetailRequests.length - 1].searchParams;
  expect(detailParams.has("album")).toBe(true);
  expect(detailParams.get("album")).toBe("");
});
