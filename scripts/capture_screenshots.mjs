#!/usr/bin/env node
/**
 * Reproducible Playwright screenshot generator for Navidrome Stat documentation.
 *
 * Seeds an isolated temporary SQLite database with rich synthetic listening data,
 * spawns a local Uvicorn instance on an unused loopback port, renders all 8
 * Catppuccin Frappé screenshots (2x retina) plus the native 1080×1350 Listening
 * Review Share Card PNG into assets/screenshots/, and cleans up every temporary
 * file and child process on exit.
 */

import { chromium } from "@playwright/test";
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const OUTPUT_DIR = path.join(ROOT, "assets", "screenshots");
const PORT = Number(process.env.SCREENSHOT_PORT || 39429);
const BASE_URL = `http://127.0.0.1:${PORT}`;

function resolvePython() {
  const venvPy = path.join(ROOT, ".venv", "bin", "python");
  if (fs.existsSync(venvPy)) return venvPy;
  return process.env.PYTHON_BIN || "python3";
}

// 12 bespoke editorial album & artist record-sleeve SVGs (same-origin, crisp on canvas & retina)
const COVER_STYLES = [
  { id: "01", bg1: "#1e2948", bg2: "#4c2b68", acc1: "#f5a97f", acc2: "#8caaee", motif: "horizon", label: "MÁ VLAST" },
  { id: "02", bg1: "#1b333a", bg2: "#28535d", acc1: "#a6d189", acc2: "#81c8be", motif: "vinyl", label: "NOCTURNE" },
  { id: "03", bg1: "#3a2234", bg2: "#6b3154", acc1: "#f4b8e4", acc2: "#ea999c", motif: "waves", label: "VELVET" },
  { id: "04", bg1: "#38291d", bg2: "#6b4728", acc1: "#e5c890", acc2: "#ef9f76", motif: "sun", label: "SOLSTICE" },
  { id: "05", bg1: "#1c2842", bg2: "#2c4575", acc1: "#85c1dc", acc2: "#babbf1", motif: "rings", label: "DRIFT" },
  { id: "06", bg1: "#27223d", bg2: "#4a3b78", acc1: "#ca9ee6", acc2: "#99d1db", motif: "prism", label: "AURORA" },
  { id: "07", bg1: "#1e3329", bg2: "#335c47", acc1: "#a6d189", acc2: "#e5c890", motif: "arch", label: "CANOPY" },
  { id: "08", bg1: "#3b2026", bg2: "#6e323c", acc1: "#e78284", acc2: "#f5a97f", motif: "vinyl", label: "EMBER" },
  { id: "09", bg1: "#1f2e3b", bg2: "#334f66", acc1: "#99d1db", acc2: "#f2d5cf", motif: "horizon", label: "FJORD" },
  { id: "10", bg1: "#2d2538", bg2: "#523d69", acc1: "#eebebe", acc2: "#8caaee", motif: "waves", label: "ECHOES" },
  { id: "11", bg1: "#332a1f", bg2: "#59482e", acc1: "#e5c890", acc2: "#a6d189", motif: "rings", label: "AMBER" },
  { id: "12", bg1: "#1d2738", bg2: "#324461", acc1: "#babbf1", acc2: "#81c8be", motif: "prism", label: "COBALT" },
];

function renderCoverSvg(style) {
  let art = "";
  if (style.motif === "horizon") {
    art = `
      <circle cx="150" cy="128" r="58" fill="${style.acc1}" opacity="0.9"/>
      <rect x="0" y="156" width="300" height="144" fill="${style.bg1}" opacity="0.72"/>
      <line x1="36" y1="176" x2="264" y2="176" stroke="${style.acc2}" stroke-width="3" opacity="0.7"/>
      <line x1="60" y1="196" x2="240" y2="196" stroke="${style.acc1}" stroke-width="2" opacity="0.55"/>
      <line x1="90" y1="216" x2="210" y2="216" stroke="${style.acc2}" stroke-width="1.5" opacity="0.4"/>`;
  } else if (style.motif === "vinyl") {
    art = `
      <circle cx="150" cy="150" r="106" fill="#141824" stroke="${style.acc1}" stroke-width="2.5" opacity="0.95"/>
      <circle cx="150" cy="150" r="88" fill="none" stroke="#ffffff" stroke-opacity="0.14" stroke-width="1.5"/>
      <circle cx="150" cy="150" r="70" fill="none" stroke="#ffffff" stroke-opacity="0.12" stroke-width="1.5"/>
      <circle cx="150" cy="150" r="52" fill="none" stroke="#ffffff" stroke-opacity="0.12" stroke-width="1.5"/>
      <circle cx="150" cy="150" r="38" fill="${style.acc1}"/>
      <circle cx="150" cy="150" r="18" fill="${style.acc2}"/>
      <circle cx="150" cy="150" r="7" fill="#141824"/>`;
  } else if (style.motif === "waves") {
    art = `
      <path d="M0 165 Q 75 110 150 165 T 300 165 L 300 300 L 0 300 Z" fill="${style.acc1}" opacity="0.28"/>
      <path d="M0 190 Q 75 135 150 190 T 300 190 L 300 300 L 0 300 Z" fill="${style.acc2}" opacity="0.42"/>
      <path d="M0 220 Q 75 170 150 220 T 300 220 L 300 300 L 0 300 Z" fill="${style.acc1}" opacity="0.65"/>
      <circle cx="216" cy="84" r="28" fill="${style.acc2}" opacity="0.88"/>`;
  } else if (style.motif === "sun") {
    art = `
      <circle cx="150" cy="144" r="74" fill="${style.acc1}" opacity="0.92"/>
      <circle cx="182" cy="124" r="44" fill="${style.bg2}" opacity="0.72"/>
      <rect x="40" y="232" width="220" height="4" rx="2" fill="${style.acc2}" opacity="0.8"/>`;
  } else if (style.motif === "rings") {
    art = `
      <circle cx="150" cy="150" r="98" fill="none" stroke="${style.acc1}" stroke-width="10" opacity="0.35"/>
      <circle cx="150" cy="150" r="68" fill="none" stroke="${style.acc2}" stroke-width="10" opacity="0.68"/>
      <circle cx="150" cy="150" r="36" fill="${style.acc1}" opacity="0.92"/>`;
  } else if (style.motif === "prism") {
    art = `
      <polygon points="150,48 244,226 56,226" fill="none" stroke="${style.acc1}" stroke-width="6" opacity="0.92"/>
      <polygon points="150,86 212,208 88,208" fill="${style.acc2}" opacity="0.48"/>
      <circle cx="150" cy="166" r="20" fill="${style.acc1}"/>`;
  } else {
    art = `
      <path d="M 62 246 V 136 A 88 88 0 0 1 238 136 V 246 Z" fill="${style.acc1}" opacity="0.34"/>
      <path d="M 96 246 V 146 A 54 54 0 0 1 204 146 V 246 Z" fill="${style.acc2}" opacity="0.78"/>
      <circle cx="150" cy="120" r="18" fill="${style.bg1}"/>`;
  }

  return `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="300" height="300" viewBox="0 0 300 300">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="${style.bg1}"/>
      <stop offset="100%" stop-color="${style.bg2}"/>
    </linearGradient>
  </defs>
  <rect width="300" height="300" fill="url(#g)"/>
  ${art}
  <rect x="14" y="14" width="272" height="272" rx="14" fill="none" stroke="#ffffff" stroke-opacity="0.14" stroke-width="1.5"/>
  <text x="26" y="274" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="13" font-weight="700" letter-spacing="2.2" fill="#ffffff" fill-opacity="0.74">${style.label}</text>
</svg>`;
}

const COVER_MAP = new Map();
for (let i = 0; i < COVER_STYLES.length; i += 1) {
  const num = String(i + 1).padStart(2, "0");
  const svg = renderCoverSvg(COVER_STYLES[i]);
  COVER_MAP.set(`alb-${num}`, svg);
  COVER_MAP.set(`ar-${num}`, svg);
  COVER_MAP.set(`tr-${num}`, svg);
  COVER_MAP.set(`tr-${num}b`, svg);
}

function coverSvgForKey(key) {
  if (COVER_MAP.has(key)) return COVER_MAP.get(key);
  let hash = 0;
  for (const ch of String(key || "01")) {
    hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  }
  return renderCoverSvg(COVER_STYLES[hash % COVER_STYLES.length]);
}

function seedSyntheticDatabase(pythonBin, dbPath) {
  const seedScript = `
import asyncio
import json
import random
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

from src.database import init_db
from src.server_registry import save_server

DB_PATH = ${JSON.stringify(dbPath)}

# (ar_id, artist, alb_id, album, tr1, title1, dur1, tr2, title2, dur2, weight, server_idx)
# Each album lives on one dedicated Navidrome server so rankings stay 100% deduplicated.
CATALOG = [
    ("ar-01", "Vltava Quartet", "alb-01", "Prague Dusk Sessions", "tr-01", "Bohemian Nocturne", 312, "tr-01b", "Charles Bridge Rain", 268, 22, 0),
    ("ar-02", "Klara Novak", "alb-02", "Northern Light Analog", "tr-02", "Tape Loops in Winter", 248, "tr-02b", "Warm Static", 224, 18, 0),
    ("ar-03", "Sora Takahashi", "alb-03", "Midnight Shinkansen", "tr-03", "Neon Platform 9", 276, "tr-03b", "Kyoto Drift", 294, 16, 0),
    ("ar-04", "Lumen Collective", "alb-04", "Glass Greenhouse", "tr-04", "Morning Dew Synth", 232, "tr-04b", "Sunlit Arpeggio", 254, 14, 0),
    ("ar-05", "Marek & The Echoes", "alb-05", "Velvet Vinyl Vol. 2", "tr-05", "Analog Heartbeat", 298, "tr-05b", "Late Night B-Side", 264, 13, 1),
    ("ar-06", "Nadia Lindholm", "alb-06", "Fjord Reverie", "tr-06", "Silver Horizon", 342, "tr-06b", "Harbor Mist", 218, 11, 0),
    ("ar-07", "Studio Solis", "alb-07", "Botanical Beats", "tr-07", "Fern Canopy", 204, "tr-07b", "Cedar & Vinyl", 236, 10, 0),
    ("ar-08", "Tomasz Kowalski", "alb-08", "Ember Jazz Trio", "tr-08", "Espresso at 11 PM", 365, "tr-08b", "Brass & Smoke", 328, 9, 1),
    ("ar-09", "Aurelia Drift", "alb-09", "Coastal Telemetry", "tr-09", "Lighthouse Pulse", 252, "tr-09b", "Tidal Echo", 240, 8, 0),
    ("ar-10", "Helena Vance", "alb-10", "Cobalt Letters", "tr-10", "Postcard from Brno", 286, "tr-10b", "Paper Lanterns", 222, 7, 1),
]

CLIENTS = [
    ("Feishin", 42, 0.0),
    ("Symfonium", 28, 0.18),
    ("Supersonic", 18, 0.0),
    ("Navidrome Web", 12, 0.44),
]

SERVERS = [
    ("srv-studio", "Home Studio"),
    ("srv-flac", "Vinyl Archive"),
]

USERS = ["claire", "lukas"]

HOUR_WEIGHTS = [
    2, 1, 1, 0, 0, 1,
    3, 6, 9, 11, 10, 9,
    8, 9, 11, 12, 11, 10,
    13, 16, 19, 21, 17, 9,
]

async def main():
    await init_db(DB_PATH)
    # Keep enabled=False so Uvicorn never attempts background polling against fictional hosts.
    await save_server(
        {
            "id": "srv-studio",
            "display_name": "Home Studio",
            "url": "https://navidrome-studio.example.invalid",
            "username": "claire",
            "password": "synthetic-password-1",
            "enabled": False,
        },
        db_path=DB_PATH,
    )
    await save_server(
        {
            "id": "srv-flac",
            "display_name": "Vinyl Archive",
            "url": "https://navidrome-archive.example.invalid",
            "username": "lukas",
            "password": "synthetic-password-2",
            "enabled": False,
        },
        db_path=DB_PATH,
    )

    rng = random.Random(20260101)
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    current_year = now.year
    rows = []

    def pick_client():
        names = [c[0] for c in CLIENTS]
        weights = [c[1] for c in CLIENTS]
        chosen = rng.choices(names, weights=weights, k=1)[0]
        rate = next(c[2] for c in CLIENTS if c[0] == chosen)
        transcoded = 1 if rng.random() < rate else 0
        return chosen, transcoded

    def add_play(ts, entry, *, primary=True, user=None):
        ar_id, artist, alb_id, album, tr1, title1, dur1, tr2, title2, dur2, _w, server_idx = entry
        tid, title, dur = (tr1, title1, dur1) if primary else (tr2, title2, dur2)
        src_id, src_name = SERVERS[server_idx]
        uname = user or (USERS[0] if rng.random() < 0.74 else USERS[1])
        client, transcoded = pick_client()
        jitter_dur = max(60, int(dur + rng.randint(-12, 14)))
        artists_json = json.dumps([{"id": ar_id, "name": artist}], ensure_ascii=False)
        iso = ts.isoformat(timespec="seconds")
        epoch = int(ts.timestamp())
        rows.append((
            iso, epoch, uname, client, tid, title, artist, artists_json,
            album, transcoded, jitter_dur, "poller", src_id, src_name,
            f"seed-{uuid.uuid4().hex[:16]}", "reported", 1, iso, ar_id, alb_id,
            uuid.uuid4().hex,
        ))

    weights = [e[10] for e in CATALOG]

    # 1. Previous 30 days & current 30 days (rich Trends, Heatmap, Cross Analysis & 30+ day streak)
    for days_ago in range(59, -1, -1):
        day_base = now - timedelta(days=days_ago)
        base_plays = rng.randint(8, 13) if days_ago < 30 else rng.randint(6, 10)
        if day_base.weekday() >= 5:
            base_plays += 3
        for _ in range(base_plays):
            hour = rng.choices(range(24), weights=HOUR_WEIGHTS, k=1)[0]
            minute = rng.randint(0, 59)
            ts = day_base.replace(hour=hour, minute=minute, second=rng.randint(0, 59))
            if ts > now - timedelta(minutes=8):
                ts = now - timedelta(minutes=rng.randint(10, 55))
            # Keep entries 7, 8, 9 quiet during days_ago 15..59 so they qualify as Returning Albums (>90d gap)
            pool = CATALOG[:7] if days_ago >= 12 else CATALOG
            w_adj = [e[10] for e in pool]
            if days_ago < 30:
                w_adj[0] += 9
                w_adj[1] += 5
            entry = rng.choices(pool, weights=w_adj, k=1)[0]
            add_play(ts, entry, primary=(rng.random() < 0.68))

    # 2. Balanced monthly distribution across earlier months of current_year (~210-280 plays/month)
    # Leave occasional quiet days in Jan-Oct so longest streak is realistic (~40-60 days)
    monthly_targets = {
        1: 235, 2: 210, 3: 260, 4: 245, 5: 275, 6: 228,
        7: 252, 8: 268, 9: 290, 10: 280, 11: 260, 12: 288,
    }
    cutoff_recent = now - timedelta(days=59)
    for month in range(1, 13):
        month_start = datetime(current_year, month, 1, 0, 0, tzinfo=timezone.utc)
        if month_start >= cutoff_recent:
            continue
        target = monthly_targets.get(month, 250)
        next_month = datetime(current_year + (1 if month == 12 else 0), 1 if month == 12 else month + 1, 1, 0, 0, tzinfo=timezone.utc)
        end_bound = min(next_month, cutoff_recent)
        days_span = max(1, (end_bound - month_start).days)
        quiet_days = {4, 15, 24}
        active_day_offsets = [d for d in range(days_span) if (d + 1) not in quiet_days] or list(range(days_span))
        scaled_count = max(12, int(target * (days_span / 30.0)))
        for _ in range(scaled_count):
            offset_day = rng.choice(active_day_offsets)
            hour = rng.choices(range(24), weights=HOUR_WEIGHTS, k=1)[0]
            ts = (month_start + timedelta(days=offset_day)).replace(hour=hour, minute=rng.randint(0, 59), second=rng.randint(0, 59))
            # Keep entries 7, 8, 9 absent in Jan-Apr of current_year so they return after a >90d gap!
            pool = CATALOG[:7] if month <= 4 else CATALOG
            pool_w = [e[10] for e in pool]
            entry = rng.choices(pool, weights=pool_w, k=1)[0]
            add_play(ts, entry, primary=(rng.random() < 0.65))

    # 3. Previous calendar year (~2,450 plays) so Yearly Review shows realistic +25% growth,
    # Returning Albums (entries 7, 8, 9 silent after July of prev_year -> >180d gap before returning in May+),
    # and Fastest-rising artist.
    prev_year = current_year - 1
    for month in range(1, 13):
        for _ in range(205):
            day = rng.randint(1, 28)
            hour = rng.choices(range(24), weights=HOUR_WEIGHTS, k=1)[0]
            ts = datetime(prev_year, month, day, hour, rng.randint(0, 59), 15, tzinfo=timezone.utc)
            pool = CATALOG if month <= 7 else CATALOG[:7]
            prev_weights = [8, 15, 16, 14, 13, 11, 10, 9, 8, 7][:len(pool)]
            entry = rng.choices(pool, weights=prev_weights, k=1)[0]
            # Keep primary tracks of entries 0..4 strictly in current_year for New Discoveries
            primary = False if entry[0] in ("ar-01", "ar-02", "ar-03", "ar-04", "ar-05") else (rng.random() < 0.5)
            add_play(ts, entry, primary=primary)

    with sqlite3.connect(DB_PATH) as conn:
        conn.executemany(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, client_name, track_id,
                title, artist, artists, album, is_transcoding,
                listen_duration_sec, source, source_id, source_name,
                session_id, duration_confidence, finalized, finalized_at,
                artist_id, album_id, record_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
    print(f"Seeded {len(rows)} synthetic plays into {DB_PATH}")

asyncio.run(main())
`;

  const result = spawnSync(pythonBin, ["-c", seedScript], {
    cwd: ROOT,
    env: {
      ...process.env,
      PYTHON_DOTENV_DISABLED: "1",
      DATABASE_URL: dbPath,
    },
    encoding: "utf-8",
  });
  if (result.status !== 0) {
    throw new Error(`Seeding failed:\n${result.stdout}\n${result.stderr}`);
  }
  console.log(result.stdout.trim());
}

async function waitForHealth(url, timeoutMs = 20_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url);
      if (res.ok) return;
    } catch (_err) {
      // Server still booting
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`Timed out waiting for ${url}`);
}

async function waitForImages(page) {
  await page.evaluate(async () => {
    const imgs = [...document.querySelectorAll("img")];
    await Promise.all(
      imgs.map((img) => {
        if (img.complete && img.naturalWidth > 0) return Promise.resolve();
        return new Promise((resolve) => {
          img.addEventListener("load", resolve, { once: true });
          img.addEventListener("error", resolve, { once: true });
          setTimeout(resolve, 3000);
        });
      }),
    );
  });
}

async function settle(page, ms = 900) {
  await waitForImages(page);
  await page.waitForTimeout(ms);
}

/**
 * Compute a document-absolute bounding box covering all selectors (safe even after scroll).
 */
async function clipElements(page, selectors, padding = 20, paddingY = null) {
  const padY = paddingY ?? padding;
  const rect = await page.evaluate(
    ({ sels, padX, padY: py }) => {
      const boxes = [];
      for (const sel of sels) {
        const el = document.querySelector(sel);
        if (!el) continue;
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) continue;
        boxes.push({
          left: r.left + window.scrollX,
          top: r.top + window.scrollY,
          right: r.right + window.scrollX,
          bottom: r.bottom + window.scrollY,
        });
      }
      if (!boxes.length) return null;
      const docW = document.documentElement.scrollWidth;
      const docH = document.documentElement.scrollHeight;
      const x = Math.max(0, Math.floor(Math.min(...boxes.map((b) => b.left)) - padX));
      const y = Math.max(0, Math.floor(Math.min(...boxes.map((b) => b.top)) - py));
      const right = Math.min(docW, Math.ceil(Math.max(...boxes.map((b) => b.right)) + padX));
      const bottom = Math.min(docH, Math.ceil(Math.max(...boxes.map((b) => b.bottom)) + py));
      return { x, y, width: Math.max(100, right - x), height: Math.max(100, bottom - y) };
    },
    { sels: selectors, padX: padding, padY },
  );
  if (!rect) throw new Error(`No visible elements for ${selectors.join(", ")}`);
  return rect;
}

async function main() {
  fs.mkdirSync(OUTPUT_DIR, { recursive: true });
  const pythonBin = resolvePython();
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "navidrome-stat-shots-"));
  const dbPath = path.join(tmpDir, "synthetic.db");

  let serverProc = null;
  let browser = null;

  try {
    seedSyntheticDatabase(pythonBin, dbPath);

    serverProc = spawn(
      pythonBin,
      ["-m", "uvicorn", "src.main:app", "--host", "127.0.0.1", "--port", String(PORT), "--no-access-log"],
      {
        cwd: ROOT,
        env: {
          ...process.env,
          PYTHON_DOTENV_DISABLED: "1",
          DATABASE_URL: dbPath,
          NAVIDROME_URL: "",
          NAVIDROME_USER: "",
          NAVIDROME_PASS: "",
          STATS_API_TOKEN: "",
          STATS_READ_ONLY_TOKEN: "",
          LISTENBRAINZ_INGEST_TOKEN: "",
          LISTENBRAINZ_INGEST_USERNAME: "",
          STATS_SUPPORTER_KEY: "",
          STATS_SUPPORTER_SHOW_HEADER: "true",
        },
        stdio: ["ignore", "pipe", "pipe"],
      },
    );

    let serverLogs = "";
    serverProc.stderr.on("data", (chunk) => {
      serverLogs += chunk.toString();
    });

    await waitForHealth(`${BASE_URL}/health`);

    browser = await chromium.launch({ headless: true });
    const context = await browser.newContext({
      viewport: { width: 1440, height: 960 },
      deviceScaleFactor: 2,
      colorScheme: "dark",
      reducedMotion: "reduce",
    });

    await context.addInitScript(() => {
      window.localStorage.setItem("navidrome-language", "en");
      window.localStorage.setItem("navidrome-theme-mode", "dark");
      window.localStorage.setItem("navidrome-theme-palette", "catppuccin");
      window.localStorage.setItem("navidrome-theme", "frappe");
      window.localStorage.setItem("navidrome-timezone", "UTC");
    });

    const page = await context.newPage();

    // Serve bespoke record-sleeve SVG cover art on the same origin so canvas export stays untainted
    await page.route("**/api/coverart*", (route) => {
      const url = new URL(route.request().url());
      const id = url.searchParams.get("id") || url.searchParams.get("album") || "01";
      route.fulfill({
        status: 200,
        contentType: "image/svg+xml; charset=utf-8",
        body: coverSvgForKey(id),
      });
    });

    await page.route("**/api/stats/album-cover*", (route) => {
      const url = new URL(route.request().url());
      const album = url.searchParams.get("album") || "01";
      route.fulfill({
        status: 200,
        contentType: "image/svg+xml; charset=utf-8",
        body: coverSvgForKey(album),
      });
    });

    // Attach source_id onto all-servers artist items on /review so Top Artists & Share Card render cover art
    await page.route("**/api/stats/review*", async (route) => {
      const res = await route.fetch();
      const body = await res.json();
      if (Array.isArray(body.top_artists)) {
        body.top_artists = body.top_artists.map((entry) => ({
          ...entry,
          source_id: entry.source_id || "srv-studio",
        }));
      }
      if (body.rising_artist && !body.rising_artist.source_id) {
        body.rising_artist = { ...body.rising_artist, source_id: "srv-studio" };
      }
      route.fulfill({ status: 200, json: body });
    });

    // Enrich /api/about with active Gold Vinyl Supporter badge & seal
    await page.route("**/api/about", async (route) => {
      const res = await route.fetch();
      const body = await res.json();
      body.supporter = {
        active: true,
        tier: "personal",
        issued_at: "2026-10-15",
        show_in_header: true,
      };
      route.fulfill({ status: 200, json: body });
    });

    // Live Now Playing track with cover art
    await page.route("**/api/stats/now-playing*", (route) => {
      route.fulfill({
        status: 200,
        json: [
          {
            username: "claire",
            title: "Bohemian Nocturne",
            artist: "Vltava Quartet",
            client_name: "Feishin",
            seconds_elapsed: 142,
            source_name: "Home Studio",
            source_id: "srv-studio",
            track_id: "tr-01",
          },
        ],
      });
    });

    // Keep collection status calm & live
    await page.route("**/api/stats/collection-status*", (route) => {
      route.fulfill({
        status: 200,
        json: { status: "live", mixed_collection: false },
      });
    });

    // 1. Dashboard load (Catppuccin Frappé, 30 days, UTC)
    await page.goto(`${BASE_URL}/?days=30&timezone=UTC`, { waitUntil: "networkidle" });
    await page.locator("#topTracksChart .ranking-row").first().waitFor({ state: "visible" });
    await page.locator("#relationTrendChart canvas").first().waitFor({ state: "visible" });
    await settle(page, 1200);

    // 1) Hero top view: Header + Now Playing + Summary KPIs + Top Music rankings
    const topClip = await clipElements(page, [
      "header.dashboard-header",
      "#nowPlayingPanel",
      "#summarySection",
      'section[aria-label="Top Music"]',
    ], 24);
    await page.screenshot({
      path: path.join(OUTPUT_DIR, "dashboard-frappe-top.png"),
      clip: topClip,
      fullPage: true,
    });
    console.log("Captured dashboard-frappe-top.png");

    // 2) Server Sources + Recent Plays (scroll into view first so lazy cover images load)
    await page.locator('section[aria-label="Recent Plays"]').scrollIntoViewIfNeeded();
    await settle(page, 800);
    const rankingsClip = await clipElements(page, [
      'section[aria-label="Server source analysis"]',
      'section[aria-label="Recent Plays"]',
    ], 22);
    await page.screenshot({
      path: path.join(OUTPUT_DIR, "dashboard-frappe-rankings.png"),
      clip: rankingsClip,
      fullPage: true,
    });
    console.log("Captured dashboard-frappe-rankings.png");

    // 3) Charts: Clients/Transcoding + Playback by Hour + Daily Trend + Weekday x Hour Heatmap
    const chartsClip = await clipElements(page, [
      'section[aria-label="Charts"]',
      'section[aria-label="Hourly and daily trends"]',
      'section[aria-label="Weekday × Hour"]',
    ], 22);
    await page.screenshot({
      path: path.join(OUTPUT_DIR, "dashboard-frappe-charts.png"),
      clip: chartsClip,
      fullPage: true,
    });
    console.log("Captured dashboard-frappe-charts.png");

    // 4) Cross Analysis (Over time, Across the day, Current vs previous period)
    const relationsClip = await clipElements(page, ["#dataRelationsSection"], 22);
    await page.screenshot({
      path: path.join(OUTPUT_DIR, "data-relations.png"),
      clip: relationsClip,
      fullPage: true,
    });
    console.log("Captured data-relations.png");

    // 5) Scoped Client Detail drawer over dashboard
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.locator(".client-detail-button").first().click();
    await page.locator("#entityDetailContent").waitFor({ state: "visible" });
    await page.locator("#entityTrendChart canvas").first().waitFor({ state: "visible" });
    await settle(page, 900);
    await page.screenshot({
      path: path.join(OUTPUT_DIR, "client-detail.png"),
      fullPage: false,
    });
    console.log("Captured client-detail.png");

    // 6) Theme settings (/settings#preferences with expanded Advanced theme)
    await page.goto(`${BASE_URL}/settings#preferences`, { waitUntil: "networkidle" });
    await page.locator("#themeModePicker").waitFor({ state: "visible" });
    await page.locator("#themeCustomization summary").click();
    await page.locator("#themeCustomization[open]").waitFor({ state: "visible" });
    await settle(page, 600);
    const themeClip = await clipElements(page, [".theme-setting-row"], 28, 6);
    await page.screenshot({
      path: path.join(OUTPUT_DIR, "theme-settings.png"),
      clip: themeClip,
      fullPage: true,
    });
    console.log("Captured theme-settings.png");

    // 7) Listening Review (/review)
    const reviewYear = new Date().getUTCFullYear();
    await page.goto(`${BASE_URL}/review?year=${reviewYear}&timezone=UTC`, { waitUntil: "networkidle" });
    await page.locator("#reviewContent").waitFor({ state: "visible" });
    await page.locator("#reviewMonthlyChart canvas").first().waitFor({ state: "visible" });
    await page.locator("#reviewSupporterSeal").waitFor({ state: "visible" });
    await settle(page, 1200);
    await page.screenshot({
      path: path.join(OUTPUT_DIR, "listening-review.png"),
      fullPage: true,
    });
    console.log("Captured listening-review.png");

    // 8) Offline Listening Review Share Card (1080x1350 native canvas PNG)
    await page.locator("#reviewShareButton").click();
    await page.locator("#reviewShareDialog:not([hidden])").waitFor({ state: "visible" });
    await settle(page, 500);
    const dataUrl = await page.evaluate(() => {
      const canvas = document.getElementById("reviewShareCanvas");
      return canvas.toDataURL("image/png");
    });
    const base64 = dataUrl.replace(/^data:image\/png;base64,/, "");
    fs.writeFileSync(path.join(OUTPUT_DIR, "review-share-card.png"), Buffer.from(base64, "base64"));
    console.log("Captured review-share-card.png");

    if (serverLogs.includes("ERROR")) {
      console.warn("Server stderr excerpt:", serverLogs.slice(0, 600));
    }
  } finally {
    if (browser) await browser.close();
    if (serverProc && !serverProc.killed) {
      serverProc.kill("SIGTERM");
      await new Promise((resolve) => {
        serverProc.once("exit", resolve);
        setTimeout(() => {
          if (!serverProc.killed) serverProc.kill("SIGKILL");
          resolve();
        }, 3000);
      });
    }
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
