import test from "node:test";
import assert from "node:assert/strict";

import {
  buildStatsQuery,
  buildStatsScopeQuery,
  coverArtUrl,
  entityDetailUrl,
  escapeHtml,
  formatChangeText,
  formatPreciseDuration,
  formatRecordedDuration,
  validateCustomRange,
} from "../../src/static/js/format.js";

test("escapeHtml neutralizes markup characters", () => {
  assert.equal(
    escapeHtml(`<img src=x onerror="alert('1')">&`),
    "&lt;img src=x onerror=&quot;alert(&#39;1&#39;)&quot;&gt;&amp;",
  );
});

test("formatChangeText renders sign, one decimal and the compare label", () => {
  const t = { compareLabel: "vs previous" };
  assert.equal(formatChangeText(4.25, t), "↑ 4.3% vs previous");
  assert.equal(formatChangeText(-12, t), "↓ 12% vs previous");
  assert.equal(formatChangeText(0.0, t), "· 0% vs previous");
});

test("formatChangeText is empty for non-finite input", () => {
  assert.equal(formatChangeText(null, { compareLabel: "x" }), "");
  assert.equal(formatChangeText(Number.NaN, { compareLabel: "x" }), "");
});

test("formatPreciseDuration keeps seconds and rounds once", () => {
  const messages = {
    "duration.hoursMinutesSeconds": "{hours}h {minutes}m {seconds}s",
    "duration.minutesSeconds": "{minutes}m {seconds}s",
    "duration.seconds": "{seconds}s",
  };
  const t = (key, values) => Object.entries(values).reduce(
    (text, [name, value]) => text.replace(`{${name}}`, value),
    messages[key],
  );

  assert.equal(formatPreciseDuration(219.2, t), "3m 39s");
  assert.equal(formatPreciseDuration(3599.6, t), "1h 0m 0s");
  assert.equal(formatPreciseDuration(-5, t), "0s");
});

test("formatRecordedDuration keeps non-zero seconds without trailing zeroes", () => {
  const messages = {
    "duration.hours": "{hours}h {minutes}m",
    "duration.hoursMinutesSeconds": "{hours}h {minutes}m {seconds}s",
    "duration.minutes": "{minutes}m",
    "duration.minutesSeconds": "{minutes}m {seconds}s",
    "duration.seconds": "{seconds}s",
  };
  const t = (key, values) => Object.entries(values).reduce(
    (text, [name, value]) => text.replace(`{${name}}`, value),
    messages[key],
  );

  assert.equal(formatRecordedDuration(87200, t), "24h 13m 20s");
  assert.equal(formatRecordedDuration(180, t), "3m");
  assert.equal(formatRecordedDuration(20, t), "20s");
});

test("buildStatsQuery omits empty source and custom ranges", () => {
  assert.equal(
    buildStatsQuery({ days: 7, timezone: "UTC", metric: "plays" }),
    "days=7&timezone=UTC&metric=plays",
  );
  const full = buildStatsQuery({
    days: 30,
    timezone: "Europe/Berlin",
    metric: "listen_time",
    sourceId: "abc",
    username: "alice",
    startDate: "2026-01-01",
    endDate: "2026-01-31",
  });
  assert.ok(full.includes("source_id=abc"));
  assert.ok(full.includes("username=alice"));
  assert.ok(full.includes("start_date=2026-01-01"));
  assert.ok(full.includes("end_date=2026-01-31"));
});

test("buildStatsScopeQuery follows dashboard filters without ranking metric", () => {
  assert.equal(
    buildStatsScopeQuery({
      days: 30,
      timezone: "Europe/Berlin",
      metric: "listen_time",
      sourceId: "server-1",
      username: "alice",
      startDate: "2026-01-01",
      endDate: "2026-01-31",
    }),
    "days=30&timezone=Europe%2FBerlin&source_id=server-1&username=alice&start_date=2026-01-01&end_date=2026-01-31",
  );
});

test("validateCustomRange rejects missing, inverted and oversized ranges", () => {
  assert.deepEqual(validateCustomRange("", ""), { ok: false, reason: "range.missing" });
  assert.deepEqual(validateCustomRange("2026-02-01", "2026-01-01"), {
    ok: false,
    reason: "range.order",
  });
  assert.deepEqual(validateCustomRange("2025-01-01", "2026-03-01"), {
    ok: false,
    reason: "range.tooLong",
  });
  assert.equal(validateCustomRange("2026-01-01", "2026-12-31").ok, true);
});

test("entityDetailUrl builds artist, album, and track links while rejecting client or unscoped albums", () => {
  const scope = { days: 30, timezone: "UTC", sourceId: "srv-1", username: "ondrej" };
  const trackUrl = entityDetailUrl(
    { type: "track", name: "Vltava", id: "tr-1", sourceId: "srv-1", artist: "Smetana" },
    scope,
  );
  assert.ok(trackUrl);
  const trackParams = new URL(trackUrl, "https://example.test").searchParams;
  assert.equal(trackParams.get("entity_type"), "track");
  assert.equal(trackParams.get("entity_name"), "Vltava");
  assert.equal(trackParams.get("entity_id"), "tr-1");
  assert.equal(trackParams.get("entity_source_id"), "srv-1");
  assert.equal(trackParams.get("entity_artist"), "Smetana");

  const unscopedTrack = entityDetailUrl({ type: "track", name: "Solo Song" }, scope);
  assert.ok(unscopedTrack);
  assert.equal(
    new URL(unscopedTrack, "https://example.test").searchParams.get("entity_type"),
    "track",
  );

  assert.equal(entityDetailUrl({ type: "album", name: "No Source" }, scope), null);
  assert.equal(entityDetailUrl({ type: "client", name: "Feishin" }, scope), null);
});

test("coverArtUrl appends optional album and artist fallback parameters", () => {
  const plain = new URL(
    coverArtUrl({ sourceId: "srv-1", id: "rec-1", size: 240 }),
    "https://example.test",
  );
  assert.equal(plain.pathname, "/api/coverart");
  assert.equal(plain.searchParams.get("source_id"), "srv-1");
  assert.equal(plain.searchParams.get("id"), "rec-1");
  assert.equal(plain.searchParams.get("size"), "240");
  assert.equal(plain.searchParams.has("album"), false);
  assert.equal(plain.searchParams.has("artist"), false);

  const enriched = new URL(
    coverArtUrl({
      sourceId: "listenbrainz",
      id: "mbid-1",
      album: "Ma vlast",
      artist: "Bedrich Smetana",
    }),
    "https://example.test",
  );
  assert.equal(enriched.searchParams.get("album"), "Ma vlast");
  assert.equal(enriched.searchParams.get("artist"), "Bedrich Smetana");
});

test("entityDetailUrl forwards metric and ID-less track album disambiguation", () => {
  const scope = {
    days: 30,
    timezone: "UTC",
    metric: "listen_time",
    sourceId: "srv-1",
    username: "ondrej",
  };
  const idlessTrackUrl = entityDetailUrl(
    {
      type: "track",
      name: "Untitled",
      id: "",
      sourceId: "srv-1",
      artist: "Artist A",
      album: "Live Edition",
    },
    scope,
  );
  const idlessParams = new URL(idlessTrackUrl, "https://example.test").searchParams;
  assert.equal(idlessParams.get("metric"), "listen_time");
  assert.equal(idlessParams.get("entity_album"), "Live Edition");

  const keyedTrackUrl = entityDetailUrl(
    {
      type: "track",
      name: "Vltava",
      id: "tr-1",
      sourceId: "srv-1",
      artist: "Smetana",
      album: "Ma vlast",
    },
    scope,
  );
  const keyedParams = new URL(keyedTrackUrl, "https://example.test").searchParams;
  assert.equal(keyedParams.get("metric"), "listen_time");
  assert.equal(keyedParams.has("entity_album"), false);

  const emptyAlbumIdlessUrl = entityDetailUrl(
    {
      type: "track",
      name: "Untitled",
      id: "",
      sourceId: "srv-1",
      artist: "Artist A",
      album: "",
    },
    scope,
  );
  const emptyAlbumParams = new URL(emptyAlbumIdlessUrl, "https://example.test").searchParams;
  assert.equal(emptyAlbumParams.has("entity_album"), true);
  assert.equal(emptyAlbumParams.get("entity_album"), "");
});
