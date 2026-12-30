import { test, expect } from "@playwright/test";

const CROSS_DASHBOARD = {
  summary: {
    total_plays: 412,
    total_listen_sec: 112400,
    unique_tracks: 138,
    unique_artists: 24,
    unique_albums: 36,
    short_play_count: 34,
    completion_rate_pct: 92.4,
    direct_play_pct: 86.2,
    top5_artist_share_pct: 58.3,
    client_count: 3,
    active_days: 27,
    calendar_days: 30,
    average_daily_plays: 13.7,
    average_daily_listen_sec: 3746,
    average_calendar_daily_plays: 13.7,
    average_calendar_daily_listen_sec: 3746,
    average_active_daily_plays: 15.2,
    average_active_daily_listen_sec: 4162,
    previous_total_plays: 350,
    previous_total_listen_sec: 94000,
    plays_change_pct: 17.7,
    listen_change_pct: 19.6,
    listen_change_reason: "available",
    window_days: 30,
    duration_quality: "reported",
    duration_coverage_pct: 100,
  },
  players: [
    {
      client_name: "Feishin",
      count: 240,
      total_listen_sec: 72000,
      average_listen_sec: 300,
      transcoded_count: 0,
      transcoding_rate_pct: 0,
    },
    {
      client_name: "Symfonium",
      count: 112,
      total_listen_sec: 25400,
      average_listen_sec: 226,
      transcoded_count: 57,
      transcoding_rate_pct: 50.9,
    },
    {
      client_name: "Navidrome Web",
      count: 60,
      total_listen_sec: 15000,
      average_listen_sec: 250,
      transcoded_count: 0,
      transcoding_rate_pct: 0,
    },
  ],
  transcoding: [
    { is_transcoding: 0, count: 355, total_listen_sec: 98000, plays_pct: 86.2, listen_sec_pct: 87.2 },
    { is_transcoding: 1, count: 57, total_listen_sec: 14400, plays_pct: 13.8, listen_sec_pct: 12.8 },
  ],
  hourly: Array.from({ length: 24 }, (_, hour) => ({
    hour,
    count: hour >= 20 ? 38 : hour >= 7 && hour <= 9 ? 22 : 10,
  })),
  client_hourly: {
    series: [
      {
        client_name: "Feishin",
        is_other: false,
        total_plays: 240,
        total_listen_sec: 72000,
        hourly: Array.from({ length: 24 }, (_, h) => (h >= 19 || h <= 1 ? 32 : 2)),
        hourly_listen_sec: Array.from({ length: 24 }, (_, h) => (h >= 19 || h <= 1 ? 9600 : 600)),
      },
      {
        client_name: "Symfonium",
        is_other: false,
        total_plays: 112,
        total_listen_sec: 25400,
        hourly: Array.from({ length: 24 }, (_, h) => (h === 8 || h === 18 ? 28 : 1)),
        hourly_listen_sec: Array.from({ length: 24 }, (_, h) => (h === 8 || h === 18 ? 6400 : 200)),
      },
      {
        client_name: "Navidrome Web",
        is_other: false,
        total_plays: 60,
        total_listen_sec: 15000,
        hourly: Array.from({ length: 24 }, (_, h) => (h >= 10 && h <= 16 ? 8 : 0)),
        hourly_listen_sec: Array.from({ length: 24 }, (_, h) => (h >= 10 && h <= 16 ? 2000 : 0)),
      },
    ],
    direct_hourly: Array.from({ length: 24 }, () => 14),
    transcoded_hourly: Array.from({ length: 24 }, () => 3),
  },
  daily: [
    { date: "2026-12-01", count: 14, total_listen_sec: 3800 },
    { date: "2026-12-02", count: 19, total_listen_sec: 5100 },
  ],
  heatmap: [
    { weekday: 5, hour: 21, count: 28 },
    { weekday: 1, hour: 8, count: 16 },
  ],
  history: [],
  servers: [{ source_id: "srv-1", source_name: "Prague HiFi", count: 412, total_listen_sec: 112400 }],
  available_servers: [{ id: "srv-1", display_name: "Prague HiFi" }],
  top_artists: [
    { artist: "Antonín Dvořák", artist_id: "ar-dvorak", unique_tracks: 24, count: 86, total_listen_sec: 28400, value: 86 },
    { artist: "Bedřich Smetana", artist_id: "ar-smetana", unique_tracks: 3, count: 54, total_listen_sec: 19200, value: 54 },
  ],
  top_albums: [
    { album: "From the New World", artist: "Antonín Dvořák", album_id: "alb-1", source_id: "srv-1", unique_tracks: 4, count: 48, total_listen_sec: 16400, value: 48 },
    { album: "Má vlast", artist: "Bedřich Smetana", album_id: "alb-2", source_id: "srv-1", unique_tracks: 3, count: 39, total_listen_sec: 14800, value: 39 },
  ],
  top_tracks: [
    { track_id: "tr-1", title: "Vltava", artist: "Bedřich Smetana", album: "Má vlast", album_id: "alb-2", cover_art_id: "alb-2", source_id: "srv-1", count: 31, total_listen_sec: 11800, value: 31 },
    { track_id: "tr-2", title: "Largo", artist: "Antonín Dvořák", album: "From the New World", album_id: "alb-1", cover_art_id: "alb-1", source_id: "srv-1", count: 22, total_listen_sec: 9200, value: 22 },
  ],
};

const CROSS_RELATIONS = {
  dimension: "artist",
  metric: "plays",
  grain: "day",
  comparison_available: true,
  duration_coverage_pct: 100,
  reported_duration_pct: 100,
  scatter: [
    {
      key: "artist:Antonín Dvořák",
      label: "Antonín Dvořák",
      artist: null,
      entity_id: "ar-dvorak",
      source_id: "srv-1",
      source_name: "Prague HiFi",
      play_count: 86,
      total_listen_sec: 28400,
      unique_tracks: 24,
      unique_albums: 4,
      replay_intensity: 3.58,
      dominant_daypart: "evening",
    },
    {
      key: "artist:Bedřich Smetana",
      label: "Bedřich Smetana",
      artist: null,
      entity_id: "ar-smetana",
      source_id: "srv-1",
      source_name: "Prague HiFi",
      play_count: 54,
      total_listen_sec: 19200,
      unique_tracks: 3,
      unique_albums: 1,
      replay_intensity: 18.0,
      dominant_daypart: "morning",
    },
  ],
  trend: [
    {
      key: "artist:Antonín Dvořák",
      label: "Antonín Dvořák",
      entity_id: "ar-dvorak",
      points: [
        { bucket: "2026-12-01", play_count: 8, total_listen_sec: 2400 },
        { bucket: "2026-12-02", play_count: 11, total_listen_sec: 3300 },
      ],
    },
    {
      key: "__other__",
      label: "",
      points: [
        { bucket: "2026-12-01", play_count: 6, total_listen_sec: 1400 },
        { bucket: "2026-12-02", play_count: 8, total_listen_sec: 1800 },
      ],
    },
  ],
  matrix: [
    {
      key: "artist:Antonín Dvořák",
      label: "Antonín Dvořák",
      entity_id: "ar-dvorak",
      points: [
        { daypart: "night", play_count: 4, total_listen_sec: 1200 },
        { daypart: "morning", play_count: 8, total_listen_sec: 2400 },
        { daypart: "afternoon", play_count: 14, total_listen_sec: 4200 },
        { daypart: "evening", play_count: 60, total_listen_sec: 20600 },
      ],
    },
  ],
  client_matrix: {
    mode: "client",
    clients: ["Feishin", "Symfonium", "Navidrome Web"],
    rows: [
      {
        key: "artist:Antonín Dvořák",
        label: "Antonín Dvořák",
        entity_id: "ar-dvorak",
        points: [
          { client_name: "Feishin", play_count: 74, total_listen_sec: 24800 },
          { client_name: "Symfonium", play_count: 4, total_listen_sec: 1100 },
          { client_name: "Navidrome Web", play_count: 8, total_listen_sec: 2500 },
        ],
      },
      {
        key: "artist:Bedřich Smetana",
        label: "Bedřich Smetana",
        entity_id: "ar-smetana",
        points: [
          { client_name: "Feishin", play_count: 6, total_listen_sec: 2100 },
          { client_name: "Symfonium", play_count: 48, total_listen_sec: 17100 },
          { client_name: "Navidrome Web", play_count: 0, total_listen_sec: 0 },
        ],
      },
    ],
  },
  comparison: [
    {
      key: "artist:Antonín Dvořák",
      label: "Antonín Dvořák",
      entity_id: "ar-dvorak",
      current_play_count: 86,
      previous_play_count: 58,
      current_total_listen_sec: 28400,
      previous_total_listen_sec: 19100,
    },
    {
      key: "artist:Bedřich Smetana",
      label: "Bedřich Smetana",
      entity_id: "ar-smetana",
      current_play_count: 54,
      previous_play_count: 64,
      current_total_listen_sec: 19200,
      previous_total_listen_sec: 22100,
    },
  ],
};

test("dashboard uses uniform editorial ledger typography, podium #1 sleeve hierarchy, compact signal-path meter, 24h client handoff stream, taste quadrant scatter, client pivot matrix, and dumbbell shift", async ({
  page,
}) => {
  await page.route("**/api/auth/status", (r) => r.fulfill({ json: { auth_required: false } }));
  await page.route("**/api/stats/collection-status*", (r) =>
    r.fulfill({ json: { status: "live", mixed_collection: false } }),
  );
  await page.route("**/api/stats/now-playing*", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/stats/users*", (r) => r.fulfill({ json: { users: ["ondrej"] } }));
  await page.route("**/api/coverart*", (r) => r.fulfill({ status: 404 }));
  await page.route("**/api/stats/dashboard*", (r) => r.fulfill({ json: CROSS_DASHBOARD }));
  await page.route("**/api/stats/relations*", (r) => r.fulfill({ json: CROSS_RELATIONS }));

  await page.goto("/");

  // 1. No traffic-light rainbow KPI numbers: primary ledger figures share the same neutral ink color!
  const kpiColors = await page.evaluate(() => {
    const ids = ["statTotalPlays", "statListenTime", "statUniqueTracks"];
    return ids.map((id) => getComputedStyle(document.getElementById(id)).color);
  });
  expect(new Set(kpiColors).size).toBe(1);

  // Cross-dimensional catalog breadth & habit summary are visible in the overview ledger
  await expect(page.locator("#summarySection")).toContainText("24");
  await expect(page.locator("#summarySection")).toContainText("92.4%");

  // 2. Top Artists shows track breadth ("24 tracks") and #1 podium cover is larger than #2 cover
  await expect(page.locator("#topArtistsChart")).toContainText("24");
  const coverSizes = await page.evaluate(() => {
    const rows = document.querySelectorAll("#topArtistsChart .ranking-row");
    const c1 = rows[0]?.querySelector(".ranking-cover")?.getBoundingClientRect();
    const c2 = rows[1]?.querySelector(".ranking-cover")?.getBoundingClientRect();
    return { w1: c1?.width || 0, w2: c2?.width || 0 };
  });
  expect(coverSizes.w1).toBeGreaterThan(coverSizes.w2);

  // 3. Signal-path transcoding meter is compact (not a giant 250px+ Pac-Man pie box!)
  const transcodingBox = await page.locator("#transcodingChart").boundingBox();
  expect(transcodingBox.height).toBeLessThanOrEqual(120);

  // 4. #hourlyChart renders a multi-client 24h stacked area stream (not a single-series bar chart!)
  const hourlyMeta = await page.evaluate(() => {
    const opt = echarts.getInstanceByDom(document.getElementById("hourlyChart")).getOption();
    return {
      seriesCount: opt.series.length,
      types: opt.series.map((s) => s.type),
      stacked: Boolean(opt.series[0]?.stack),
    };
  });
  expect(hourlyMeta.seriesCount).toBeGreaterThanOrEqual(3);
  expect(hourlyMeta.types.every((t) => t === "line")).toBe(true);
  expect(hourlyMeta.stacked).toBe(true);

  // 5. Cross Analysis includes Taste Footprint scatter chart, Stacked Stream trend, Client Pivot toggle, and non-bar Dumbbell comparison!
  await expect(page.locator("#relationScatterChart")).toBeVisible();
  const relationsMeta = await page.evaluate(() => {
    const scatterOpt = echarts.getInstanceByDom(document.getElementById("relationScatterChart")).getOption();
    const trendOpt = echarts.getInstanceByDom(document.getElementById("relationTrendChart")).getOption();
    const compOpt = echarts.getInstanceByDom(document.getElementById("relationComparisonChart")).getOption();
    return {
      scatterType: scatterOpt.series[0]?.type,
      trendStackedArea: Boolean(trendOpt.series[0]?.stack && trendOpt.series[0]?.areaStyle),
      compHasBars: compOpt.series.some((s) => s.type === "bar"),
    };
  });
  expect(relationsMeta.scatterType).toBe("scatter");
  expect(relationsMeta.trendStackedArea).toBe(true);
  expect(relationsMeta.compHasBars).toBe(false);

  // Toggle Cross-Matrix from Time of day -> Client!
  await page.locator('[data-matrix-pivot="client"]').click();
  const matrixColumns = await page.evaluate(() =>
    echarts.getInstanceByDom(document.getElementById("relationMatrixChart")).getOption().xAxis[0].data,
  );
  expect(matrixColumns).toEqual(["Feishin", "Symfonium", "Navidrome Web"]);
});

test("review page replaces monotonous bar charts with 365-day tapestry, seasonal horizon wave + monthly crowned artists, unified 7x24 circadian matrix, signature ledger, and gatefold share card", async ({
  page,
}) => {
  await page.route("**/api/auth/status", (r) => r.fulfill({ json: { auth_required: false } }));
  await page.route("**/api/coverart*", (r) => r.fulfill({ status: 404 }));
  await page.route("**/api/stats/users*", (r) => r.fulfill({ json: { users: ["ondrej"] } }));
  await page.route("**/api/servers*", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/stats/review*", (route) =>
    route.fulfill({
      json: {
        period: "year",
        year: 2026,
        month: null,
        metric: "plays",
        available_years: [2026],
        period_start: "2026-01-01",
        period_end: "2026-12-31",
        timezone: "Europe/Prague",
        source_id: null,
        username: null,
        total_plays: 1840,
        previous_total_plays: 1420,
        plays_change_pct: 29.6,
        total_listen_sec: 492000,
        duration_quality: "reported",
        duration_coverage_pct: 100,
        unique_tracks: 312,
        active_days: 268,
        longest_streak_days: 41,
        first_played_at: "2026-01-01T10:00:00+01:00",
        last_played_at: "2026-12-29T22:30:00+01:00",
        biggest_month: "2026-10",
        first_recorded_tracks: 94,
        daily: [],
        calendar_daily: [
          { date: "2026-02-14", count: 18, total_listen_sec: 5400 },
          { date: "2026-10-18", count: 26, total_listen_sec: 7800 },
        ],
        monthly: Array.from({ length: 12 }, (_, m) => ({
          month: `2026-${String(m + 1).padStart(2, "0")}`,
          count: 110 + m * 8,
          total_listen_sec: 32000 + m * 2000,
        })),
        monthly_leaders: [
          { month: "2026-01", artist: "Bedřich Smetana", count: 44, total_listen_sec: 14200, share_pct: 40.0 },
          { month: "2026-10", artist: "Antonín Dvořák", count: 72, total_listen_sec: 22400, share_pct: 36.4 },
        ],
        hourly: Array.from({ length: 24 }, (_, h) => ({ hour: h, count: 70, total_listen_sec: 18000 })),
        weekday: Array.from({ length: 7 }, (_, w) => ({ weekday: w, count: 260, total_listen_sec: 70000 })),
        weekday_hourly: Array.from({ length: 168 }, (_, idx) => ({
          weekday: Math.floor(idx / 24),
          hour: idx % 24,
          count: idx % 24 === 21 && Math.floor(idx / 24) === 5 ? 48 : 8,
          total_listen_sec: 2400,
        })),
        signature: {
          unique_artists: 38,
          unique_albums: 62,
          top5_artist_share_pct: 54.2,
          short_play_count: 120,
          completion_rate_pct: 93.9,
          direct_play_pct: 88.5,
          album_session_runs: 27,
          peak_window: { weekday: 5, hour: 21, count: 48, total_listen_sec: 14400 },
        },
        top_artists: [
          { name: "Antonín Dvořák", unique_tracks: 28, count: 320, total_listen_sec: 96000, value: 320 },
          { name: "Bill Evans Trio", unique_tracks: 22, count: 240, total_listen_sec: 71000, value: 240 },
        ],
        top_albums: [
          { name: "From the New World", artist: "Antonín Dvořák", unique_tracks: 4, count: 140, total_listen_sec: 42000, value: 140, album_id: "al-1", source_id: "srv-1" },
        ],
        top_tracks: [
          { name: "Largo", artist: "Antonín Dvořák", album: "From the New World", count: 52, total_listen_sec: 18200, value: 52, track_id: "tr-1", source_id: "srv-1" },
        ],
        new_tracks: [],
        returning_albums: [],
        rising_artist: null,
      },
    }),
  );

  await page.goto("/review?year=2026");

  // Zero separate redundant 1D hourly/weekday bar charts on /review!
  await expect(page.locator("#reviewHourlyChart")).toHaveCount(0);
  await expect(page.locator("#reviewWeekdayChart")).toHaveCount(0);

  // 365-day calendar tapestry + seasonal wave (line+area, not bar!) + monthly crowned artists + unified 7x24 circadian heatmap + signature
  await expect(page.locator("#reviewCalendarChart")).toBeVisible();
  await expect(page.locator("#reviewCircadianChart")).toBeVisible();
  await expect(page.locator("#reviewMonthlyLeaders")).toContainText("Antonín Dvořák");
  await expect(page.locator("#reviewSignature")).toContainText("27");
  await expect(page.locator("#reviewSignature")).toContainText("93.9%");

  const reviewChartTypes = await page.evaluate(() => ({
    monthlyType: echarts.getInstanceByDom(document.getElementById("reviewMonthlyChart")).getOption().series[0]?.type,
    circadianType: echarts.getInstanceByDom(document.getElementById("reviewCircadianChart")).getOption().series[0]?.type,
  }));
  expect(reviewChartTypes.monthlyType).toBe("line");
  expect(reviewChartTypes.circadianType).toBe("heatmap");

  // Gatefold Share Card exports valid 1080x1350 PNG
  await page.locator("#reviewShareButton").click();
  await expect(page.locator("#reviewShareDialog")).toBeVisible();
  const shareSize = await page.evaluate(() => {
    const c = document.getElementById("reviewShareCanvas");
    return { w: c.width, h: c.height, len: c.toDataURL("image/png").length };
  });
  expect(shareSize.w).toBe(1080);
  expect(shareSize.h).toBe(1350);
  expect(shareSize.len).toBeGreaterThan(8000);
});
