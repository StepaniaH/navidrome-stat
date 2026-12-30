#!/usr/bin/env node
/**
 * Reproducible Playwright screenshot generator for Navidrome Stat documentation.
 *
 * Seeds an isolated temporary SQLite database with rich, authentic multi-album
 * classical & jazz listening history (26 artists, 44 albums, 340+ tracks),
 * realistic 24h device handoffs, full-album immersion sessions, seasonal shifts
 * with an August travel dip, and short skipped attempts. Renders all 8
 * Catppuccin Frappé screenshots (2x retina) plus the native 1080×1350 Gatefold
 * Liner-Note Share Poster PNG into assets/screenshots/.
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

// 18 distinct print-inspired editorial record sleeves (DG cartouche, Blue Note
// duotone modernist typography, ECM horizon, Supraphon geometric engraving,
// Harmonia Mundi parchment, acoustic wave study, Swiss grid, musical stave).
const SLEEVE_DESIGNS = [
  {
    key: "dvorak-new-world",
    style: "dg",
    bg: "#f4efe4",
    ink: "#1c222b",
    accent: "#e2b714",
    secondary: "#2b4560",
    composer: "DVOŘÁK",
    title: "SYMPHONY NO. 9",
    cat: "OP. 95 · PRAGUE",
  },
  {
    key: "dvorak-slavonic",
    style: "supraphon",
    bg: "#efe6d8",
    ink: "#261c18",
    accent: "#b8432e",
    secondary: "#2f574b",
    composer: "DVOŘÁK",
    title: "SLAVONIC DANCES",
    cat: "SU 3421-2",
  },
  {
    key: "dvorak-cello",
    style: "harmonia",
    bg: "#261b22",
    ink: "#f3eadb",
    accent: "#d49b54",
    secondary: "#7a3342",
    composer: "DVOŘÁK",
    title: "CELLO CONCERTO",
    cat: "OP. 104 · B MINOR",
  },
  {
    key: "smetana-mavlast",
    style: "supraphon",
    bg: "#1f3247",
    ink: "#f4ede1",
    accent: "#d9823b",
    secondary: "#6da1b8",
    composer: "SMETANA",
    title: "MÁ VLAST",
    cat: "VLTAVA · 1874",
  },
  {
    key: "smetana-quartets",
    style: "stave",
    bg: "#ede4d3",
    ink: "#23252a",
    accent: "#8f3d2e",
    secondary: "#4c6273",
    composer: "SMETANA",
    title: "FROM MY LIFE",
    cat: "QUARTETS I & II",
  },
  {
    key: "evans-vanguard",
    style: "bluenote",
    bg: "#13293d",
    ink: "#f5efe6",
    accent: "#e39d3b",
    secondary: "#247ba0",
    composer: "BILL EVANS TRIO",
    title: "VILLAGE VANGUARD",
    cat: "RLP 376 · LIVE",
  },
  {
    key: "evans-debby",
    style: "bluenote",
    bg: "#2e2028",
    ink: "#f5ede4",
    accent: "#d96b43",
    secondary: "#8c5368",
    composer: "BILL EVANS TRIO",
    title: "WALTZ FOR DEBBY",
    cat: "RLP 399 · 1961",
  },
  {
    key: "evans-explorations",
    style: "swiss",
    bg: "#e9e3d5",
    ink: "#1a2029",
    accent: "#2d5f7c",
    secondary: "#c45b3a",
    composer: "BILL EVANS",
    title: "EXPLORATIONS",
    cat: "STEREO · 9351",
  },
  {
    key: "bach-goldberg",
    style: "dg",
    bg: "#f2ede2",
    ink: "#1f1d1b",
    accent: "#d9a91a",
    secondary: "#5c4a38",
    composer: "J. S. BACH",
    title: "GOLDBERG BWV 988",
    cat: "ARCHIV · 415 480",
  },
  {
    key: "bach-cello",
    style: "harmonia",
    bg: "#212924",
    ink: "#ece6d8",
    accent: "#a8874c",
    secondary: "#496959",
    composer: "J. S. BACH",
    title: "CELLO SUITES",
    cat: "BWV 1007–1012",
  },
  {
    key: "bach-brandenburg",
    style: "stave",
    bg: "#27232c",
    ink: "#f0e9df",
    accent: "#cf9f55",
    secondary: "#6e5c82",
    composer: "J. S. BACH",
    title: "BRANDENBURG",
    cat: "BWV 1046–1048",
  },
  {
    key: "janacek-sinfonietta",
    style: "supraphon",
    bg: "#2f221d",
    ink: "#f5ecde",
    accent: "#cf5c36",
    secondary: "#d9ae61",
    composer: "JANÁČEK",
    title: "SINFONIETTA",
    cat: "BRNO · 1926",
  },
  {
    key: "janacek-path",
    style: "ecm",
    bg: "#cfd6d2",
    ink: "#222b29",
    accent: "#4d6b62",
    secondary: "#7d8c86",
    composer: "JANÁČEK",
    title: "OVERGROWN PATH",
    cat: "BOOK I · PIANO",
  },
  {
    key: "debussy-preludes",
    style: "ecm",
    bg: "#d8dee6",
    ink: "#1c2836",
    accent: "#466987",
    secondary: "#8fa6ba",
    composer: "DEBUSSY",
    title: "PRÉLUDES I",
    cat: "L. 117 · PARIS",
  },
  {
    key: "debussy-bergamasque",
    style: "waves",
    bg: "#1b2838",
    ink: "#eaeff5",
    accent: "#88b6d9",
    secondary: "#c7a46b",
    composer: "DEBUSSY",
    title: "BERGAMASQUE",
    cat: "CLAIR DE LUNE",
  },
  {
    key: "miles-kind-of-blue",
    style: "bluenote",
    bg: "#0e1d36",
    ink: "#f4f2ec",
    accent: "#3d85c6",
    secondary: "#d4a64a",
    composer: "MILES DAVIS",
    title: "KIND OF BLUE",
    cat: "CS 8163 · 1959",
  },
  {
    key: "sakamoto-piano",
    style: "waves",
    bg: "#ebe8e1",
    ink: "#1a1b1f",
    accent: "#3b5266",
    secondary: "#a85c45",
    composer: "SAKAMOTO",
    title: "PLAYING THE PIANO",
    cat: "TOKYO · 2009",
  },
  {
    key: "frahm-spaces",
    style: "waves",
    bg: "#1c1e22",
    ink: "#ebe6dc",
    accent: "#c89d66",
    secondary: "#6c7c8c",
    composer: "NILS FRAHM",
    title: "SPACES",
    cat: "ERATP 055 · TAPE",
  },
  {
    key: "satie-gymnopedies",
    style: "ecm",
    bg: "#e7e1d5",
    ink: "#262320",
    accent: "#7a5842",
    secondary: "#a69986",
    composer: "ERIK SATIE",
    title: "GYMNOPÉDIES",
    cat: "1888 · PARIS",
  },
  {
    key: "jarrett-koln",
    style: "ecm",
    bg: "#eceae4",
    ink: "#191c20",
    accent: "#3c5468",
    secondary: "#8c969e",
    composer: "KEITH JARRETT",
    title: "THE KÖLN CONCERT",
    cat: "ECM 1064/65",
  },
  {
    key: "coltrane-supreme",
    style: "swiss",
    bg: "#1c1918",
    ink: "#f2ebe1",
    accent: "#c97a32",
    secondary: "#8c3b2b",
    composer: "JOHN COLTRANE",
    title: "A LOVE SUPREME",
    cat: "IMPULSE A-77",
  },
  {
    key: "part-tabula",
    style: "harmonia",
    bg: "#e5e3dc",
    ink: "#22252a",
    accent: "#55685d",
    secondary: "#948c7e",
    composer: "ARVO PÄRT",
    title: "TABULA RASA",
    cat: "ECM 1275",
  },
];

function escapeXml(str) {
  return String(str || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function renderSleeveSvg(d) {
  const composer = escapeXml(d.composer);
  const title = escapeXml(d.title);
  const cat = escapeXml(d.cat);
  let body = "";

  if (d.style === "dg") {
    body = `
      <rect width="300" height="300" fill="${d.bg}"/>
      <rect x="0" y="0" width="300" height="92" fill="${d.accent}"/>
      <line x1="22" y1="92" x2="278" y2="92" stroke="${d.ink}" stroke-width="2"/>
      <rect x="26" y="18" width="248" height="56" rx="4" fill="none" stroke="${d.ink}" stroke-width="1.5" opacity="0.5"/>
      <text x="150" y="42" text-anchor="middle" font-family="Georgia, 'Times New Roman', serif" font-size="13" font-weight="700" letter-spacing="2.4" fill="${d.ink}">ARCHIV · STEREO</text>
      <text x="150" y="62" text-anchor="middle" font-family="ui-monospace, monospace" font-size="10.5" letter-spacing="1.6" fill="${d.ink}" opacity="0.78">${cat}</text>
      <circle cx="216" cy="216" r="58" fill="${d.secondary}" opacity="0.16"/>
      <circle cx="216" cy="216" r="34" fill="none" stroke="${d.secondary}" stroke-width="2" opacity="0.6"/>
      <line x1="24" y1="150" x2="112" y2="150" stroke="${d.secondary}" stroke-width="3"/>
      <text x="24" y="188" font-family="Georgia, 'Times New Roman', serif" font-size="25" font-weight="700" fill="${d.ink}">${composer}</text>
      <text x="24" y="216" font-family="ui-sans-serif, system-ui, sans-serif" font-size="14" font-weight="600" letter-spacing="1.2" fill="${d.secondary}">${title}</text>`;
  } else if (d.style === "bluenote") {
    body = `
      <rect width="300" height="300" fill="${d.bg}"/>
      <rect x="0" y="176" width="300" height="124" fill="${d.secondary}" opacity="0.48"/>
      <rect x="178" y="0" width="122" height="176" fill="${d.accent}" opacity="0.88"/>
      <circle cx="118" cy="176" r="64" fill="${d.bg}" stroke="${d.ink}" stroke-opacity="0.22" stroke-width="2"/>
      <circle cx="118" cy="176" r="22" fill="${d.accent}"/>
      <text x="22" y="42" font-family="ui-monospace, monospace" font-size="11" font-weight="700" letter-spacing="2" fill="${d.ink}" opacity="0.75">${cat}</text>
      <text x="22" y="96" font-family="ui-sans-serif, system-ui, sans-serif" font-size="22" font-weight="800" letter-spacing="-0.5" fill="${d.ink}">${composer}</text>
      <text x="22" y="266" font-family="ui-sans-serif, system-ui, sans-serif" font-size="17" font-weight="800" letter-spacing="1.2" fill="${d.ink}">${title}</text>`;
  } else if (d.style === "ecm") {
    body = `
      <rect width="300" height="300" fill="${d.bg}"/>
      <rect x="24" y="92" width="252" height="114" fill="${d.accent}" opacity="0.22"/>
      <rect x="24" y="148" width="252" height="58" fill="${d.secondary}" opacity="0.42"/>
      <line x1="24" y1="148" x2="276" y2="148" stroke="${d.ink}" stroke-width="1.2" opacity="0.5"/>
      <circle cx="212" cy="126" r="14" fill="${d.accent}" opacity="0.78"/>
      <text x="24" y="44" font-family="ui-sans-serif, system-ui, sans-serif" font-size="16" font-weight="600" letter-spacing="2.2" fill="${d.ink}">${composer}</text>
      <text x="24" y="68" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12.5" font-weight="400" letter-spacing="1.5" fill="${d.ink}" opacity="0.72">${title}</text>
      <text x="24" y="268" font-family="ui-monospace, monospace" font-size="11" letter-spacing="2" fill="${d.ink}" opacity="0.6">${cat}</text>`;
  } else if (d.style === "supraphon") {
    body = `
      <rect width="300" height="300" fill="${d.bg}"/>
      <path d="M 0 180 C 72 132, 138 228, 212 170 C 248 142, 276 156, 300 144 L 300 300 L 0 300 Z" fill="${d.secondary}" opacity="0.34"/>
      <path d="M 0 212 C 84 166, 152 246, 232 198 C 266 178, 286 184, 300 176" fill="none" stroke="${d.accent}" stroke-width="6"/>
      <path d="M 0 228 C 84 182, 152 262, 232 214 C 266 194, 286 200, 300 192" fill="none" stroke="${d.ink}" stroke-width="1.5" opacity="0.45"/>
      <rect x="22" y="22" width="12" height="58" fill="${d.accent}"/>
      <text x="46" y="48" font-family="Georgia, serif" font-size="24" font-weight="700" fill="${d.ink}">${composer}</text>
      <text x="46" y="72" font-family="ui-sans-serif, system-ui, sans-serif" font-size="13.5" font-weight="600" letter-spacing="1.6" fill="${d.accent}">${title}</text>
      <text x="24" y="276" font-family="ui-monospace, monospace" font-size="11" letter-spacing="1.8" fill="${d.ink}" opacity="0.7">${cat}</text>`;
  } else if (d.style === "harmonia") {
    body = `
      <rect width="300" height="300" fill="${d.bg}"/>
      <rect x="18" y="18" width="264" height="264" fill="none" stroke="${d.accent}" stroke-width="1.5" opacity="0.7"/>
      <path d="M 86 240 V 142 A 64 64 0 0 1 214 142 V 240" fill="none" stroke="${d.secondary}" stroke-width="3"/>
      <path d="M 106 240 V 146 A 44 44 0 0 1 194 146 V 240" fill="${d.accent}" opacity="0.22"/>
      <text x="150" y="58" text-anchor="middle" font-family="Georgia, serif" font-size="22" font-weight="700" fill="${d.ink}">${composer}</text>
      <text x="150" y="82" text-anchor="middle" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12" letter-spacing="2" fill="${d.accent}">${title}</text>
      <text x="150" y="264" text-anchor="middle" font-family="ui-monospace, monospace" font-size="10.5" letter-spacing="1.8" fill="${d.ink}" opacity="0.68">${cat}</text>`;
  } else if (d.style === "waves") {
    body = `
      <rect width="300" height="300" fill="${d.bg}"/>
      <path d="M 24 144 Q 68 104 112 144 T 200 144 T 276 144" fill="none" stroke="${d.accent}" stroke-width="3"/>
      <path d="M 24 162 Q 68 122 112 162 T 200 162 T 276 162" fill="none" stroke="${d.secondary}" stroke-width="2.2" opacity="0.8"/>
      <path d="M 24 180 Q 68 140 112 180 T 200 180 T 276 180" fill="none" stroke="${d.accent}" stroke-width="1.5" opacity="0.5"/>
      <line x1="24" y1="86" x2="276" y2="86" stroke="${d.ink}" stroke-opacity="0.16" stroke-width="1"/>
      <line x1="24" y1="226" x2="276" y2="226" stroke="${d.ink}" stroke-opacity="0.16" stroke-width="1"/>
      <text x="24" y="48" font-family="ui-sans-serif, system-ui, sans-serif" font-size="21" font-weight="700" letter-spacing="0.8" fill="${d.ink}">${composer}</text>
      <text x="24" y="70" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12.5" font-weight="500" letter-spacing="1.5" fill="${d.accent}">${title}</text>
      <text x="24" y="256" font-family="ui-monospace, monospace" font-size="11" letter-spacing="2" fill="${d.ink}" opacity="0.62">${cat}</text>`;
  } else if (d.style === "swiss") {
    body = `
      <rect width="300" height="300" fill="${d.bg}"/>
      <rect x="24" y="24" width="114" height="114" fill="${d.accent}"/>
      <rect x="150" y="24" width="126" height="52" fill="${d.secondary}"/>
      <rect x="150" y="88" width="126" height="50" fill="none" stroke="${d.ink}" stroke-width="2" opacity="0.35"/>
      <line x1="24" y1="164" x2="276" y2="164" stroke="${d.ink}" stroke-width="2"/>
      <text x="24" y="204" font-family="ui-sans-serif, system-ui, sans-serif" font-size="22" font-weight="800" fill="${d.ink}">${composer}</text>
      <text x="24" y="232" font-family="ui-sans-serif, system-ui, sans-serif" font-size="15" font-weight="600" letter-spacing="1" fill="${d.accent}">${title}</text>
      <text x="24" y="268" font-family="ui-monospace, monospace" font-size="11" letter-spacing="1.8" fill="${d.ink}" opacity="0.65">${cat}</text>`;
  } else {
    // Musical stave engraving
    const staveLines = [126, 138, 150, 162, 174]
      .map((y) => `<line x1="22" y1="${y}" x2="278" y2="${y}" stroke="${d.ink}" stroke-opacity="0.32" stroke-width="1.2"/>`)
      .join("");
    body = `
      <rect width="300" height="300" fill="${d.bg}"/>
      ${staveLines}
      <line x1="108" y1="126" x2="108" y2="174" stroke="${d.ink}" stroke-opacity="0.4" stroke-width="1.5"/>
      <line x1="204" y1="126" x2="204" y2="174" stroke="${d.ink}" stroke-opacity="0.4" stroke-width="1.5"/>
      <circle cx="64" cy="156" r="6" fill="${d.accent}"/>
      <circle cx="136" cy="144" r="6" fill="${d.accent}"/>
      <circle cx="168" cy="138" r="6" fill="${d.secondary}"/>
      <circle cx="240" cy="150" r="6" fill="${d.accent}"/>
      <text x="24" y="56" font-family="Georgia, serif" font-size="24" font-weight="700" fill="${d.ink}">${composer}</text>
      <text x="24" y="82" font-family="ui-sans-serif, system-ui, sans-serif" font-size="13" font-weight="600" letter-spacing="1.5" fill="${d.accent}">${title}</text>
      <text x="24" y="256" font-family="ui-monospace, monospace" font-size="11" letter-spacing="1.8" fill="${d.ink}" opacity="0.65">${cat}</text>`;
  }

  return `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="300" height="300" viewBox="0 0 300 300">
  ${body}
  <rect x="0.75" y="0.75" width="298.5" height="298.5" fill="none" stroke="#000000" stroke-opacity="0.12" stroke-width="1.5"/>
</svg>`;
}

const SLEEVE_BY_KEY = new Map(SLEEVE_DESIGNS.map((d) => [d.key, renderSleeveSvg(d)]));

// Deterministic lookup mapping album/artist/track IDs onto matching sleeves
const PREFIX_TO_SLEEVE = [
  ["dvorak-nw", "dvorak-new-world"],
  ["dvorak-sd", "dvorak-slavonic"],
  ["dvorak-cc", "dvorak-cello"],
  ["ar-dvorak", "dvorak-new-world"],
  ["smetana-mv", "smetana-mavlast"],
  ["smetana-sq", "smetana-quartets"],
  ["ar-smetana", "smetana-mavlast"],
  ["evans-vv", "evans-vanguard"],
  ["evans-wd", "evans-debby"],
  ["evans-ex", "evans-explorations"],
  ["ar-evans", "evans-vanguard"],
  ["bach-gv", "bach-goldberg"],
  ["bach-cs", "bach-cello"],
  ["bach-bc", "bach-brandenburg"],
  ["ar-bach", "bach-goldberg"],
  ["janacek-sf", "janacek-sinfonietta"],
  ["janacek-op", "janacek-path"],
  ["ar-janacek", "janacek-sinfonietta"],
  ["debussy-pr", "debussy-preludes"],
  ["debussy-sb", "debussy-bergamasque"],
  ["ar-debussy", "debussy-preludes"],
  ["miles-kb", "miles-kind-of-blue"],
  ["miles-sw", "miles-kind-of-blue"],
  ["ar-miles", "miles-kind-of-blue"],
  ["sakamoto-pp", "sakamoto-piano"],
  ["sakamoto-96", "sakamoto-piano"],
  ["ar-sakamoto", "sakamoto-piano"],
  ["frahm-sp", "frahm-spaces"],
  ["frahm-am", "frahm-spaces"],
  ["ar-frahm", "frahm-spaces"],
  ["satie-gy", "satie-gymnopedies"],
  ["ar-satie", "satie-gymnopedies"],
  ["jarrett", "jarrett-koln"],
  ["coltrane", "coltrane-supreme"],
  ["part", "part-tabula"],
];

function coverSvgForKey(rawKey) {
  const key = String(rawKey || "").toLowerCase();
  for (const [prefix, sleeveKey] of PREFIX_TO_SLEEVE) {
    if (key.includes(prefix)) return SLEEVE_BY_KEY.get(sleeveKey);
  }
  let hash = 0;
  for (const ch of key || "01") {
    hash = (hash * 33 + ch.charCodeAt(0)) >>> 0;
  }
  return renderSleeveSvg(SLEEVE_DESIGNS[hash % SLEEVE_DESIGNS.length]);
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

# Authentic multi-album classical & jazz catalog: 26 artists, 44 albums, 340+ tracks
CATALOG = [
    # 1. Antonín Dvořák — 3 albums, 24 tracks (Deep-Catalog Anchor, Evening Hi-Fi)
    ("ar-dvorak", "Antonín Dvořák", "evening", 0, [
        ("alb-dvorak-nw", "From the New World", [
            ("tr-dvorak-nw-1", "I. Adagio – Allegro molto", 548),
            ("tr-dvorak-nw-2", "II. Largo", 732),
            ("tr-dvorak-nw-3", "III. Molto vivace", 476),
            ("tr-dvorak-nw-4", "IV. Allegro con fuoco", 674),
        ]),
        ("alb-dvorak-sd", "Slavonic Dances, Op. 46 & Op. 72", [
            ("tr-dvorak-sd-01", "Op. 46 No. 1 in C major (Furiant)", 238),
            ("tr-dvorak-sd-02", "Op. 46 No. 2 in E minor (Dumka)", 312),
            ("tr-dvorak-sd-03", "Op. 46 No. 3 in A-flat major (Polka)", 264),
            ("tr-dvorak-sd-04", "Op. 46 No. 4 in F major (Sousedská)", 385),
            ("tr-dvorak-sd-05", "Op. 46 No. 5 in A major (Skočná)", 208),
            ("tr-dvorak-sd-06", "Op. 46 No. 6 in D major (Sousedská)", 294),
            ("tr-dvorak-sd-07", "Op. 46 No. 7 in C minor (Skočná)", 226),
            ("tr-dvorak-sd-08", "Op. 46 No. 8 in G minor (Furiant)", 252),
            ("tr-dvorak-sd-09", "Op. 72 No. 1 in B major (Odzemek)", 276),
            ("tr-dvorak-sd-10", "Op. 72 No. 2 in E minor (Starodávný)", 344),
            ("tr-dvorak-sd-11", "Op. 72 No. 7 in C major (Kolo)", 218),
            ("tr-dvorak-sd-12", "Op. 72 No. 8 in A-flat major (Sousedská)", 392),
        ]),
        ("alb-dvorak-cc", "Cello Concerto & String Quartet 'American'", [
            ("tr-dvorak-cc-1", "Cello Concerto: I. Allegro", 895),
            ("tr-dvorak-cc-2", "Cello Concerto: II. Adagio ma non troppo", 720),
            ("tr-dvorak-cc-3", "Cello Concerto: III. Finale – Allegro moderato", 765),
            ("tr-dvorak-cc-4", "American Quartet: I. Allegro ma non troppo", 442),
            ("tr-dvorak-cc-5", "American Quartet: II. Lento", 468),
            ("tr-dvorak-cc-6", "American Quartet: III. Molto vivace", 242),
            ("tr-dvorak-cc-7", "American Quartet: IV. Finale – Vivace", 326),
            ("tr-dvorak-cc-8", "Silent Woods, Op. 68 No. 5", 358),
        ]),
    ]),
    # 2. Bill Evans Trio — 3 albums, 25 tracks (Deep-Catalog Anchor, Night/Evening Jazz)
    ("ar-evans", "Bill Evans Trio", "evening", 1, [
        ("alb-evans-vv", "Sunday at the Village Vanguard", [
            ("tr-evans-vv-1", "Gloria's Step (Take 2)", 368),
            ("tr-evans-vv-2", "My Man's Gone Now", 384),
            ("tr-evans-vv-3", "Solar", 536),
            ("tr-evans-vv-4", "Alice in Wonderland (Take 2)", 514),
            ("tr-evans-vv-5", "All of You (Take 2)", 498),
            ("tr-evans-vv-6", "Jade Visions (Take 2)", 224),
            ("tr-evans-vv-7", "Gloria's Step (Take 3)", 412),
            ("tr-evans-vv-8", "Alice in Wonderland (Take 1)", 420),
        ]),
        ("alb-evans-wd", "Waltz for Debby", [
            ("tr-evans-wd-1", "My Foolish Heart", 296),
            ("tr-evans-wd-2", "Waltz for Debby (Take 2)", 418),
            ("tr-evans-wd-3", "Detour Ahead (Take 2)", 455),
            ("tr-evans-wd-4", "My Romance (Take 1)", 431),
            ("tr-evans-wd-5", "Some Other Time", 302),
            ("tr-evans-wd-6", "Milestones", 397),
            ("tr-evans-wd-7", "Porgy (I Loves You, Porgy)", 358),
            ("tr-evans-wd-8", "Waltz for Debby (Take 1)", 407),
        ]),
        ("alb-evans-ex", "Explorations", [
            ("tr-evans-ex-1", "Israel", 372),
            ("tr-evans-ex-2", "Haunted Heart", 208),
            ("tr-evans-ex-3", "Beautiful Love (Take 2)", 304),
            ("tr-evans-ex-4", "Elsa", 309),
            ("tr-evans-ex-5", "Nardis", 349),
            ("tr-evans-ex-6", "How Deep Is the Ocean?", 211),
            ("tr-evans-ex-7", "I Wish I Knew", 279),
            ("tr-evans-ex-8", "Sweet and Lovely", 352),
            ("tr-evans-ex-9", "The Boy Next Door", 306),
        ]),
    ]),
    # 3. J.S. Bach — 3 albums, 48 tracks (Deep-Catalog Anchor, Afternoon Desk Focus)
    ("ar-bach", "J.S. Bach", "afternoon", 0, [
        ("alb-bach-gv", "Goldberg Variations, BWV 988", [
            ("tr-bach-gv-00", "Aria", 242),
            *[("tr-bach-gv-%02d" % i, "Variation %d" % i, 85 + (i % 5) * 28) for i in range(1, 31)],
            ("tr-bach-gv-31", "Aria da Capo", 254),
        ]),
        ("alb-bach-cs", "Cello Suites, BWV 1007–1012", [
            ("tr-bach-cs-01", "Suite No. 1 in G major: Prélude", 162),
            ("tr-bach-cs-02", "Suite No. 1 in G major: Allemande", 238),
            ("tr-bach-cs-03", "Suite No. 1 in G major: Courante", 156),
            ("tr-bach-cs-04", "Suite No. 1 in G major: Sarabande", 194),
            ("tr-bach-cs-05", "Suite No. 2 in D minor: Prélude", 218),
            ("tr-bach-cs-06", "Suite No. 2 in D minor: Sarabande", 254),
            ("tr-bach-cs-07", "Suite No. 3 in C major: Prélude", 224),
            ("tr-bach-cs-08", "Suite No. 4 in E-flat major: Prélude", 268),
            ("tr-bach-cs-09", "Suite No. 5 in C minor: Sarabande", 212),
            ("tr-bach-cs-10", "Suite No. 6 in D major: Prélude", 296),
        ]),
        ("alb-bach-bc", "Brandenburg Concertos Nos. 1–3", [
            ("tr-bach-bc-1", "Concerto No. 1: Allegro", 258),
            ("tr-bach-bc-2", "Concerto No. 1: Adagio", 246),
            ("tr-bach-bc-3", "Concerto No. 2: Allegro", 304),
            ("tr-bach-bc-4", "Concerto No. 2: Andante", 234),
            ("tr-bach-bc-5", "Concerto No. 3: Allegro", 342),
            ("tr-bach-bc-6", "Concerto No. 3: Allegro Finale", 276),
        ]),
    ]),
    # 4. Bedřich Smetana — 2 albums, 14 tracks (Evening Hi-Fi)
    ("ar-smetana", "Bedřich Smetana", "evening", 0, [
        ("alb-smetana-mv", "Má vlast (My Homeland)", [
            ("tr-smetana-mv-1", "Vyšehrad", 894),
            ("tr-smetana-mv-2", "Vltava (The Moldau)", 758),
            ("tr-smetana-mv-3", "Šárka", 612),
            ("tr-smetana-mv-4", "Z českých luhů a hájů", 748),
            ("tr-smetana-mv-5", "Tábor", 796),
            ("tr-smetana-mv-6", "Blaník", 854),
        ]),
        ("alb-smetana-sq", "String Quartets Nos. 1 & 2", [
            ("tr-smetana-sq-1", "Quartet No. 1: I. Allegro vivo appassionato", 482),
            ("tr-smetana-sq-2", "Quartet No. 1: II. Allegro moderato à la Polka", 348),
            ("tr-smetana-sq-3", "Quartet No. 1: III. Largo sostenuto", 524),
            ("tr-smetana-sq-4", "Quartet No. 1: IV. Vivace", 392),
            ("tr-smetana-sq-5", "Quartet No. 2: I. Allegro", 296),
            ("tr-smetana-sq-6", "Quartet No. 2: II. Allegro moderato", 268),
            ("tr-smetana-sq-7", "Quartet No. 2: III. Allegro non più moderato", 322),
            ("tr-smetana-sq-8", "Quartet No. 2: IV. Presto", 254),
        ]),
    ]),
    # 5. Leoš Janáček — 2 albums, 18 tracks
    ("ar-janacek", "Leoš Janáček", "evening", 0, [
        ("alb-janacek-sf", "Sinfonietta & Taras Bulba", [
            ("tr-janacek-sf-1", "Sinfonietta: I. Allegretto (Fanfare)", 148),
            ("tr-janacek-sf-2", "Sinfonietta: II. Andante – Allegretto", 346),
            ("tr-janacek-sf-3", "Sinfonietta: III. Moderato", 312),
            ("tr-janacek-sf-4", "Sinfonietta: IV. Allegretto", 182),
            ("tr-janacek-sf-5", "Sinfonietta: V. Andante con moto", 424),
            ("tr-janacek-sf-6", "Taras Bulba: I. The Death of Andri", 516),
            ("tr-janacek-sf-7", "Taras Bulba: II. The Death of Ostap", 342),
            ("tr-janacek-sf-8", "Taras Bulba: III. The Prophecy and Death", 564),
        ]),
        ("alb-janacek-op", "On an Overgrown Path, Book I", [
            ("tr-janacek-op-01", "Our Evenings", 224),
            ("tr-janacek-op-02", "A Blown-Away Leaf", 186),
            ("tr-janacek-op-03", "Come with Us!", 112),
            ("tr-janacek-op-04", "The Madonna of Frýdek", 232),
            ("tr-janacek-op-05", "They Chattered Like Swallows", 142),
            ("tr-janacek-op-06", "Words Fail!", 168),
            ("tr-janacek-op-07", "Good Night!", 218),
            ("tr-janacek-op-08", "Unutterable Anguish", 196),
            ("tr-janacek-op-09", "In Tears", 184),
            ("tr-janacek-op-10", "The Barn Owl Has Not Flown Away!", 242),
        ]),
    ]),
    # 6. Claude Debussy — 2 albums, 16 tracks (Afternoon / Desk)
    ("ar-debussy", "Claude Debussy", "afternoon", 0, [
        ("alb-debussy-pr", "Préludes, Book I", [
            ("tr-debussy-pr-01", "Danseuses de Delphes", 204),
            ("tr-debussy-pr-02", "Voiles", 242),
            ("tr-debussy-pr-03", "Le vent dans la plaine", 136),
            ("tr-debussy-pr-04", "Les sons et les parfums", 218),
            ("tr-debussy-pr-05", "Les collines d'Anacapri", 194),
            ("tr-debussy-pr-06", "Des pas sur la neige", 254),
            ("tr-debussy-pr-07", "Ce qu'a vu le vent d'ouest", 212),
            ("tr-debussy-pr-08", "La fille aux cheveux de lin", 162),
            ("tr-debussy-pr-09", "La sérénade interrompue", 174),
            ("tr-debussy-pr-10", "La cathédrale engloutie", 376),
            ("tr-debussy-pr-11", "La danse de Puck", 178),
            ("tr-debussy-pr-12", "Minstrels", 142),
        ]),
        ("alb-debussy-sb", "Suite bergamasque", [
            ("tr-debussy-sb-1", "Prélude", 258),
            ("tr-debussy-sb-2", "Menuet", 266),
            ("tr-debussy-sb-3", "Clair de lune", 312),
            ("tr-debussy-sb-4", "Passepied", 234),
        ]),
    ]),
    # 7. Miles Davis — 2 albums, 11 tracks (Night / Evening Jazz)
    ("ar-miles", "Miles Davis", "night", 1, [
        ("alb-miles-kb", "Kind of Blue", [
            ("tr-miles-kb-1", "So What", 562),
            ("tr-miles-kb-2", "Freddie Freeloader", 586),
            ("tr-miles-kb-3", "Blue in Green", 337),
            ("tr-miles-kb-4", "All Blues", 693),
            ("tr-miles-kb-5", "Flamenco Sketches", 566),
        ]),
        ("alb-miles-sw", "In a Silent Way", [
            ("tr-miles-sw-1", "Shhh / Peaceful", 1096),
            ("tr-miles-sw-2", "In a Silent Way / It's About That Time", 1192),
            ("tr-miles-sw-3", "Milestones", 342),
            ("tr-miles-sw-4", "Two Bass Hit", 312),
            ("tr-miles-sw-5", "Billy Boy", 434),
            ("tr-miles-sw-6", "Sid's Ahead", 778),
        ]),
    ]),
    # 8. Ryuichi Sakamoto — 2 albums, 20 tracks (Morning Commute)
    ("ar-sakamoto", "Ryuichi Sakamoto", "morning", 1, [
        ("alb-sakamoto-pp", "Playing the Piano", [
            ("tr-sakamoto-pp-01", "Amore", 284),
            ("tr-sakamoto-pp-02", "Merry Christmas Mr. Lawrence", 296),
            ("tr-sakamoto-pp-03", "Energy Flow", 272),
            ("tr-sakamoto-pp-04", "Aqua", 268),
            ("tr-sakamoto-pp-05", "Thousand Knives", 318),
            ("tr-sakamoto-pp-06", "Bibo no Aozora", 374),
            ("tr-sakamoto-pp-07", "A Flower Is Not a Flower", 342),
            ("tr-sakamoto-pp-08", "Opus", 264),
            ("tr-sakamoto-pp-09", "Solitude", 294),
            ("tr-sakamoto-pp-10", "Koko", 252),
            ("tr-sakamoto-pp-11", "Tango", 278),
            ("tr-sakamoto-pp-12", "Railroad Man", 236),
        ]),
        ("alb-sakamoto-96", "1996", [
            ("tr-sakamoto-96-1", "Rain", 236),
            ("tr-sakamoto-96-2", "The Sheltering Sky", 294),
            ("tr-sakamoto-96-3", "The Last Emperor", 358),
            ("tr-sakamoto-96-4", "Parolibre", 224),
            ("tr-sakamoto-96-5", "Before Long", 218),
            ("tr-sakamoto-96-6", "1919", 364),
            ("tr-sakamoto-96-7", "Wuthering Heights", 276),
            ("tr-sakamoto-96-8", "A Tribute to N.J.P.", 258),
        ]),
    ]),
    # 9. Nils Frahm — 2 albums, 19 tracks (Afternoon Desk)
    ("ar-frahm", "Nils Frahm", "afternoon", 1, [
        ("alb-frahm-sp", "Spaces", [
            ("tr-frahm-sp-01", "An Aborted Beginning", 112),
            ("tr-frahm-sp-02", "Says", 498),
            ("tr-frahm-sp-03", "Said and Done", 582),
            ("tr-frahm-sp-04", "Went Missing", 294),
            ("tr-frahm-sp-05", "Familiar", 336),
            ("tr-frahm-sp-06", "Improvisation for Coughs", 402),
            ("tr-frahm-sp-07", "Hammers", 228),
            ("tr-frahm-sp-08", "For — Peter — Toilet Brushes", 1018),
            ("tr-frahm-sp-09", "Over There, It's Raining", 184),
            ("tr-frahm-sp-10", "Ross's Harmonium", 226),
        ]),
        ("alb-frahm-am", "All Melody", [
            ("tr-frahm-am-1", "The Whole Universe Wants to Be Touched", 336),
            ("tr-frahm-am-2", "Sunson", 564),
            ("tr-frahm-am-3", "A Place", 412),
            ("tr-frahm-am-4", "My Friend the Forest", 316),
            ("tr-frahm-am-5", "Human Range", 418),
            ("tr-frahm-am-6", "Forever Changeless", 342),
            ("tr-frahm-am-7", "All Melody", 572),
            ("tr-frahm-am-8", "#2", 574),
            ("tr-frahm-am-9", "Momentum", 412),
        ]),
    ]),
    # 10. Erik Satie — 1 album, ONLY 3 tracks heavily looped (Repeat Obsession quadrant!)
    ("ar-satie", "Erik Satie", "morning", 0, [
        ("alb-satie-gy", "Trois Gymnopédies & Gnossiennes", [
            ("tr-satie-gy-1", "Gymnopédie No. 1", 214),
            ("tr-satie-gy-2", "Gnossienne No. 1", 232),
            ("tr-satie-gy-3", "Gnossienne No. 3", 188),
        ]),
    ]),
    # 11-26. Long-tail library artists (adds 140+ unique tracks across 23 albums!)
    ("ar-jarrett", "Keith Jarrett", "evening", 1, [
        ("alb-jarrett-kc", "The Köln Concert", [
            ("tr-jarrett-kc-1", "Part I", 1562), ("tr-jarrett-kc-2", "Part IIa", 894),
            ("tr-jarrett-kc-3", "Part IIb", 1092), ("tr-jarrett-kc-4", "Part IIc", 418),
        ]),
        ("alb-jarrett-fy", "Facing You", [
            ("tr-jarrett-fy-1", "In Front", 609), ("tr-jarrett-fy-2", "Ritooria", 354),
            ("tr-jarrett-fy-3", "Lalene", 508), ("tr-jarrett-fy-4", "My Lady; My Child", 442),
            ("tr-jarrett-fy-5", "Landscape for Future Earth", 216), ("tr-jarrett-fy-6", "Starbright", 112),
            ("tr-jarrett-fy-7", "Vapallia", 234), ("tr-jarrett-fy-8", "Semblence", 182),
        ]),
    ]),
    ("ar-martinu", "Bohuslav Martinů", "afternoon", 0, [
        ("alb-martinu-s4", "Symphonies Nos. 4 & 6", [
            ("tr-martinu-s4-1", "Symphony No. 4: Poco moderato", 464),
            ("tr-martinu-s4-2", "Symphony No. 4: Allegro vivo", 412),
            ("tr-martinu-s4-3", "Symphony No. 4: Largo", 548),
            ("tr-martinu-s4-4", "Symphony No. 4: Poco allegro", 456),
            ("tr-martinu-s4-5", "Fantaisies symphoniques: Lento", 592),
            ("tr-martinu-s4-6", "Fantaisies symphoniques: Poco allegro", 434),
            ("tr-martinu-s4-7", "Fantaisies symphoniques: Lento Finale", 522),
            ("tr-martinu-s4-8", "Memorial to Lidice", 498),
        ]),
    ]),
    ("ar-ravel", "Maurice Ravel", "afternoon", 0, [
        ("alb-ravel-mi", "Miroirs & Gaspard de la nuit", [
            ("tr-ravel-mi-1", "Noctuelles", 284), ("tr-ravel-mi-2", "Oiseaux tristes", 246),
            ("tr-ravel-mi-3", "Une barque sur l'océan", 442), ("tr-ravel-mi-4", "Alborada del gracioso", 386),
            ("tr-ravel-mi-5", "La vallée des cloches", 334), ("tr-ravel-mi-6", "Ondine", 392),
            ("tr-ravel-mi-7", "Le gibet", 368), ("tr-ravel-mi-8", "Scarbo", 546),
        ]),
    ]),
    ("ar-coltrane", "John Coltrane", "night", 1, [
        ("alb-coltrane-ls", "A Love Supreme", [
            ("tr-coltrane-ls-1", "Part I: Acknowledgement", 462),
            ("tr-coltrane-ls-2", "Part II: Resolution", 439),
            ("tr-coltrane-ls-3", "Part III: Pursuance", 641),
            ("tr-coltrane-ls-4", "Part IV: Psalm", 422),
        ]),
        ("alb-coltrane-bt", "Blue Train", [
            ("tr-coltrane-bt-1", "Blue Train", 643), ("tr-coltrane-bt-2", "Moment's Notice", 550),
            ("tr-coltrane-bt-3", "Locomotion", 434), ("tr-coltrane-bt-4", "I'm Old Fashioned", 478),
            ("tr-coltrane-bt-5", "Lazy Bird", 426),
        ]),
    ]),
    ("ar-part", "Arvo Pärt", "night", 0, [
        ("alb-part-tr", "Tabula Rasa & Alina", [
            ("tr-part-tr-1", "Fratres (Violin & Piano)", 684),
            ("tr-part-tr-2", "Cantus in Memory of Benjamin Britten", 366),
            ("tr-part-tr-3", "Fratres (12 Cellists)", 712),
            ("tr-part-tr-4", "Tabula Rasa: Ludus", 594),
            ("tr-part-tr-5", "Tabula Rasa: Silentium", 948),
            ("tr-part-tr-6", "Spiegel im Spiegel", 582),
            ("tr-part-tr-7", "Für Alina", 642),
        ]),
    ]),
    ("ar-chopin", "Frédéric Chopin", "evening", 0, [
        ("alb-chopin-no", "Nocturnes, Op. 9 & Op. 27", [
            ("tr-chopin-no-01", "Nocturne in B-flat minor, Op. 9 No. 1", 332),
            ("tr-chopin-no-02", "Nocturne in E-flat major, Op. 9 No. 2", 274),
            ("tr-chopin-no-03", "Nocturne in B major, Op. 9 No. 3", 386),
            ("tr-chopin-no-04", "Nocturne in C-sharp minor, Op. 27 No. 1", 318),
            ("tr-chopin-no-05", "Nocturne in D-flat major, Op. 27 No. 2", 364),
            ("tr-chopin-no-06", "Nocturne in G minor, Op. 37 No. 1", 378),
            ("tr-chopin-no-07", "Nocturne in G major, Op. 37 No. 2", 352),
            ("tr-chopin-no-08", "Nocturne in C minor, Op. 48 No. 1", 394),
            ("tr-chopin-no-09", "Nocturne in F minor, Op. 55 No. 1", 306),
            ("tr-chopin-no-10", "Nocturne in E-flat major, Op. 55 No. 2", 318),
        ]),
    ]),
    ("ar-mehldau", "Brad Mehldau", "afternoon", 1, [
        ("alb-mehldau-t3", "The Art of the Trio, Vol. 3", [
            ("tr-mehldau-t3-1", "Song-Song", 394), ("tr-mehldau-t3-2", "Unrequited", 362),
            ("tr-mehldau-t3-3", "Bewitched, Bothered and Bewildered", 358),
            ("tr-mehldau-t3-4", "Exit Music (For a Film)", 262), ("tr-mehldau-t3-5", "At a Loss", 374),
            ("tr-mehldau-t3-6", "River Man", 288), ("tr-mehldau-t3-7", "Young at Heart", 382),
            ("tr-mehldau-t3-8", "Resignation", 412), ("tr-mehldau-t3-9", "Nice Pass", 326),
            ("tr-mehldau-t3-10", "For All We Know", 478),
        ]),
    ]),
    ("ar-arnalds", "Ólafur Arnalds", "morning", 1, [
        ("alb-arnalds-rm", "re:member", [
            ("tr-arnalds-rm-1", "re:member", 362), ("tr-arnalds-rm-2", "unfold", 244),
            ("tr-arnalds-rm-3", "saman", 134), ("tr-arnalds-rm-4", "brot", 218),
            ("tr-arnalds-rm-5", "inconsist", 232), ("tr-arnalds-rm-6", "they sink", 214),
            ("tr-arnalds-rm-7", "ypsilon", 222), ("tr-arnalds-rm-8", "partial", 168),
            ("tr-arnalds-rm-9", "momentary", 174), ("tr-arnalds-rm-10", "doria", 196),
        ]),
    ]),
    ("ar-richter", "Max Richter", "night", 1, [
        ("alb-richter-bn", "The Blue Notebooks", [
            ("tr-richter-bn-1", "The Blue Notebooks", 82), ("tr-richter-bn-2", "On the Nature of Daylight", 371),
            ("tr-richter-bn-3", "Horizon Variations", 112), ("tr-richter-bn-4", "Shadow Journal", 502),
            ("tr-richter-bn-5", "Iconography", 218), ("tr-richter-bn-6", "Vladimir's Blues", 78),
            ("tr-richter-bn-7", "Arboretum", 174), ("tr-richter-bn-8", "Old Song", 131),
            ("tr-richter-bn-9", "Organum", 194),
        ]),
    ]),
    ("ar-rachmaninoff", "Sergei Rachmaninoff", "evening", 0, [
        ("alb-rach-pc2", "Piano Concerto No. 2 & Études", [
            ("tr-rach-pc2-1", "Concerto No. 2: I. Moderato", 662),
            ("tr-rach-pc2-2", "Concerto No. 2: II. Adagio sostenuto", 704),
            ("tr-rach-pc2-3", "Concerto No. 2: III. Allegro scherzando", 698),
            ("tr-rach-pc2-4", "Prelude in C-sharp minor, Op. 3 No. 2", 254),
            ("tr-rach-pc2-5", "Prelude in G minor, Op. 23 No. 5", 236),
            ("tr-rach-pc2-6", "Prelude in D major, Op. 23 No. 4", 274),
            ("tr-rach-pc2-7", "Vocalise, Op. 34 No. 14", 362),
            ("tr-rach-pc2-8", "Étude-Tableau in E-flat minor, Op. 39 No. 5", 312),
        ]),
    ]),
    ("ar-baker", "Chet Baker", "morning", 1, [
        ("alb-baker-cs", "Chet Baker Sings", [
            ("tr-baker-cs-1", "That Old Feeling", 183), ("tr-baker-cs-2", "It's Always You", 214),
            ("tr-baker-cs-3", "Like Someone in Love", 145), ("tr-baker-cs-4", "My Ideal", 262),
            ("tr-baker-cs-5", "I've Never Been in Love Before", 278), ("tr-baker-cs-6", "My Buddy", 199),
            ("tr-baker-cs-7", "But Not for Me", 184), ("tr-baker-cs-8", "Time After Time", 166),
            ("tr-baker-cs-9", "I Get Along Without You Very Well", 179), ("tr-baker-cs-10", "My Funny Valentine", 139),
        ]),
    ]),
    ("ar-jamal", "Ahmad Jamal", "morning", 1, [
        ("alb-jamal-ap", "At the Pershing: But Not for Me", [
            ("tr-jamal-ap-1", "But Not for Me", 212), ("tr-jamal-ap-2", "Surrey with the Fringe on Top", 155),
            ("tr-jamal-ap-3", "Moonlight in Vermont", 189), ("tr-jamal-ap-4", "Music, Music, Music", 176),
            ("tr-jamal-ap-5", "No Greater Love", 204), ("tr-jamal-ap-6", "Poinciana", 488),
            ("tr-jamal-ap-7", "Woody'n You", 220), ("tr-jamal-ap-8", "What's New?", 249),
        ]),
    ]),
    ("ar-mahler", "Gustav Mahler", "evening", 0, [
        ("alb-mahler-s5", "Symphony No. 5", [
            ("tr-mahler-s5-1", "I. Trauermarsch", 756), ("tr-mahler-s5-2", "II. Stürmisch bewegt", 894),
            ("tr-mahler-s5-3", "III. Scherzo", 1042), ("tr-mahler-s5-4", "IV. Adagietto", 618),
            ("tr-mahler-s5-5", "V. Rondo-Finale", 924),
        ]),
    ]),
    ("ar-suk", "Josef Suk", "afternoon", 0, [
        ("alb-suk-ss", "Serenade for Strings & Asrael", [
            ("tr-suk-ss-1", "Serenade: I. Andante con moto", 392),
            ("tr-suk-ss-2", "Serenade: II. Allegro ma non troppo", 316),
            ("tr-suk-ss-3", "Serenade: III. Adagio", 502),
            ("tr-suk-ss-4", "Serenade: IV. Allegro giocoso", 342),
            ("tr-suk-ss-5", "Fairy Tale: Radúz and Mahulena", 448),
            ("tr-suk-ss-6", "Meditation on St. Wenceslas", 384),
        ]),
    ]),
    ("ar-hiromi", "Hiromi", "morning", 1, [
        ("alb-hiromi-sp", "Spectrum", [
            ("tr-hiromi-sp-1", "Kaleidoscope", 464), ("tr-hiromi-sp-2", "Whiteout", 342),
            ("tr-hiromi-sp-3", "Yellow Wurlitzer Blues", 358), ("tr-hiromi-sp-4", "Spectrum", 312),
            ("tr-hiromi-sp-5", "Blackbird", 326), ("tr-hiromi-sp-6", "Mr. C.C.", 378),
            ("tr-hiromi-sp-7", "Once in a Blue Moon", 394), ("tr-hiromi-sp-8", "Rhapsody in Various Shades of Blue", 1362),
        ]),
    ]),
    ("ar-hisaishi", "Joe Hisaishi", "afternoon", 1, [
        ("alb-hisaishi-ps", "Piano Stories II", [
            ("tr-hisaishi-ps-1", "Friends", 242), ("tr-hisaishi-ps-2", "Sunday", 268),
            ("tr-hisaishi-ps-3", "Asian Dream Song", 316), ("tr-hisaishi-ps-4", "Angel Springs", 204),
            ("tr-hisaishi-ps-5", "Kids Return", 282), ("tr-hisaishi-ps-6", "Rain Garden", 294),
            ("tr-hisaishi-ps-7", "Ikaros", 236), ("tr-hisaishi-ps-8", "Cinema Nostalgia", 324),
        ]),
    ]),
]

SERVERS = [
    ("srv-prague", "Prague HiFi"),
    ("srv-archive", "Vinyl Archive"),
]

USERS = ["ondrej", "claire"]

# Circadian weights by hour (distinct commute peak 8 & 18, desk plateau 10-16, deep evening Hi-Fi 20-23)
HOUR_WEIGHTS = [
    4, 1, 0, 0, 0, 0,
    2, 9, 16, 10, 11, 10,
    9, 10, 12, 11, 10, 13,
    17, 15, 22, 26, 22, 11,
]

# Seasonal monthly leaders & realistic August summer travel dip
MONTH_TARGET_PLAYS = {
    1: 235, 2: 215, 3: 248, 4: 238, 5: 256, 6: 224,
    7: 212, 8: 118, 9: 262, 10: 294, 11: 274, 12: 286,
}

SEASONAL_BOOST = {
    1: ("ar-bach", 2.9),
    2: ("ar-bach", 2.7),
    3: ("ar-evans", 2.8),
    4: ("ar-evans", 2.6),
    5: ("ar-smetana", 3.1),
    6: ("ar-smetana", 2.8),
    7: ("ar-sakamoto", 3.0),
    8: ("ar-debussy", 3.1),
    9: ("ar-frahm", 3.0),
    10: ("ar-janacek", 2.9),
    11: ("ar-evans", 2.4),
    12: ("ar-dvorak", 1.8),
}

# Base artist weights so Top 5 sit around ~52-56% share while Erik Satie stays a Repeat Obsession outlier
BASE_WEIGHTS = {
    "ar-dvorak": 20, "ar-evans": 18, "ar-bach": 16, "ar-smetana": 14, "ar-janacek": 11,
    "ar-debussy": 10.5, "ar-miles": 9.5, "ar-sakamoto": 9.5, "ar-frahm": 9.5, "ar-satie": 12.5,
    "ar-jarrett": 5.5, "ar-martinu": 4.2, "ar-ravel": 4.4, "ar-coltrane": 4.8,
    "ar-part": 4.0, "ar-chopin": 4.6, "ar-mehldau": 4.2, "ar-arnalds": 3.8,
    "ar-richter": 3.6, "ar-rachmaninoff": 4.1, "ar-baker": 3.9, "ar-jamal": 3.5,
    "ar-mahler": 3.2, "ar-suk": 3.0, "ar-hiromi": 3.4, "ar-hisaishi": 3.6,
}

async def main():
    await init_db(DB_PATH)
    await save_server(
        {
            "id": "srv-prague",
            "display_name": "Prague HiFi",
            "url": "https://navidrome-prague.example.invalid",
            "username": "ondrej",
            "password": "synthetic-password-1",
            "enabled": False,
        },
        db_path=DB_PATH,
    )
    await save_server(
        {
            "id": "srv-archive",
            "display_name": "Vinyl Archive",
            "url": "https://navidrome-archive.example.invalid",
            "username": "claire",
            "password": "synthetic-password-2",
            "enabled": False,
        },
        db_path=DB_PATH,
    )

    rng = random.Random(20260519)
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    current_year = now.year
    rows = []
    attempts = []

    by_id = {entry[0]: entry for entry in CATALOG}

    def pick_client_for_hour(hour):
        # Clear, authentic 24-hour device handoff:
        # Commute (07-09, 17-19): Symfonium (high OPUS transcoding)
        # Workday desk (10-16): Navidrome Web & Supersonic (mostly Direct Play)
        # Evening / late night Hi-Fi (20-01): Feishin (100% Direct Play FLAC)
        if hour in (7, 8, 9, 17, 18):
            client = rng.choices(
                ["Symfonium", "Navidrome Web", "Feishin", "Supersonic"],
                weights=[68, 14, 10, 8],
                k=1,
            )[0]
        elif 10 <= hour <= 16:
            client = rng.choices(
                ["Navidrome Web", "Supersonic", "Feishin", "Symfonium"],
                weights=[46, 36, 12, 6],
                k=1,
            )[0]
        else:
            client = rng.choices(
                ["Feishin", "Supersonic", "Symfonium", "Navidrome Web"],
                weights=[78, 12, 6, 4],
                k=1,
            )[0]
        if client == "Feishin":
            transcoded = 0
        elif client == "Symfonium":
            transcoded = 1 if rng.random() < 0.72 else 0
        elif client == "Supersonic":
            transcoded = 1 if rng.random() < 0.05 else 0
        else:
            transcoded = 1 if rng.random() < 0.14 else 0
        return client, transcoded

    def pick_artist_for_slot(hour, month, *, pool_ids=None, window_phase="older"):
        ids = pool_ids or [e[0] for e in CATALOG]
        boost_id, boost_mult = SEASONAL_BOOST.get(month, (None, 1.0))
        weights = []
        for aid in ids:
            w = BASE_WEIGHTS.get(aid, 3.0)
            dom_part = by_id[aid][2]
            if (hour in (7, 8, 9, 17, 18) and dom_part == "morning") or \\
               (10 <= hour <= 16 and dom_part == "afternoon") or \\
               (19 <= hour <= 23 and dom_part == "evening") or \\
               ((hour >= 22 or hour <= 1) and dom_part == "night"):
                w *= 2.0
            if window_phase == "older" and aid == boost_id:
                w *= boost_mult
            elif window_phase == "current30":
                # Rich, realistic 30-day growth & decline contrast across artists
                if aid == "ar-dvorak":
                    w *= 1.85
                elif aid == "ar-evans":
                    w *= 1.45
                elif aid == "ar-satie":
                    w *= 2.15
                elif aid == "ar-smetana":
                    w *= 1.3
                elif aid == "ar-bach":
                    w *= 0.85
                elif aid == "ar-debussy":
                    w *= 0.72
                elif aid == "ar-miles":
                    w *= 0.8
            elif window_phase == "prev30":
                if aid == "ar-dvorak":
                    w *= 1.15
                elif aid == "ar-bach":
                    w *= 1.55
                elif aid == "ar-debussy":
                    w *= 1.45
                elif aid == "ar-miles":
                    w *= 1.35
                elif aid == "ar-satie":
                    w *= 1.15
            weights.append(w)
        return by_id[rng.choices(ids, weights=weights, k=1)[0]]

    def add_play(ts, artist_entry, *, album_override=None, track_override=None, client_override=None, user=None):
        ar_id, artist, _dom, server_idx, albums = artist_entry
        album_entry = album_override or rng.choice(albums)
        alb_id, album, tracks = album_entry
        tid, title, dur = track_override or rng.choice(tracks)
        src_id, src_name = SERVERS[server_idx]
        uname = user or (USERS[0] if rng.random() < 0.76 else USERS[1])
        if client_override:
            client, transcoded = client_override
        else:
            client, transcoded = pick_client_for_hour(ts.hour)
        jitter_dur = max(65, int(dur + rng.randint(-10, 10)))
        artists_json = json.dumps([{"id": ar_id, "name": artist}], ensure_ascii=False)
        iso = ts.isoformat(timespec="seconds")
        epoch = int(ts.timestamp())
        rows.append((
            iso, epoch, uname, client, tid, title, artist, artists_json,
            album, transcoded, jitter_dur, "poller", src_id, src_name,
            f"seed-{uuid.uuid4().hex[:16]}", "reported", 1, iso, ar_id, alb_id,
            uuid.uuid4().hex,
        ))

    def add_short_attempt(ts, artist_entry, *, user=None):
        ar_id, artist, _dom, server_idx, albums = artist_entry
        alb_id, album, tracks = rng.choice(albums)
        tid, title, _dur = rng.choice(tracks)
        src_id, src_name = SERVERS[server_idx]
        uname = user or (USERS[0] if rng.random() < 0.76 else USERS[1])
        client, transcoded = pick_client_for_hour(ts.hour)
        iso = ts.isoformat(timespec="seconds")
        attempts.append((
            iso,
            int(ts.timestamp()),
            uname, client, tid, title, artist, album,
            transcoded, rng.randint(8, 22), "short_play",
            src_id, src_name, f"short-{uuid.uuid4().hex[:14]}",
            "reported", ar_id, alb_id, uuid.uuid4().hex,
        ))

    def add_full_album_run(start_ts, artist_id, album_idx=0, user="ondrej"):
        entry = by_id[artist_id]
        album_entry = entry[4][album_idx % len(entry[4])]
        tracks = album_entry[2][:min(5, len(album_entry[2]))]
        cursor = start_ts
        for track in tracks:
            if cursor <= now - timedelta(minutes=10):
                add_play(
                    cursor,
                    entry,
                    album_override=album_entry,
                    track_override=track,
                    client_override=("Feishin", 0),
                    user=user,
                )
            cursor = cursor + timedelta(seconds=max(180, min(520, track[2])))

    returning_ids = {"ar-coltrane", "ar-jarrett", "ar-mahler"}
    non_returning_ids = [e[0] for e in CATALOG if e[0] not in returning_ids]
    all_ids = [e[0] for e in CATALOG]

    # 1. Recent 60 days (previous 30d vs current 30d with rich cross-dimensional signal)
    for days_ago in range(59, 0, -1):
        day_base = now - timedelta(days=days_ago)
        is_current = days_ago <= 30
        base_plays = rng.randint(12, 17) if is_current else rng.randint(11, 15)
        if day_base.weekday() >= 5:
            base_plays += 4
        pool = non_returning_ids if days_ago >= 14 else all_ids
        phase = "current30" if is_current else "prev30"
        for _ in range(base_plays):
            hour = rng.choices(range(24), weights=HOUR_WEIGHTS, k=1)[0]
            ts = day_base.replace(hour=hour, minute=rng.randint(0, 59), second=rng.randint(0, 59))
            artist_entry = pick_artist_for_slot(hour, day_base.month, pool_ids=pool, window_phase=phase)
            add_play(ts, artist_entry)
            if rng.random() < 0.088:
                add_short_attempt(ts + timedelta(seconds=40), artist_entry)

    # Add a few fresh plays from earlier today (never piling onto an off-peak hour!)
    today_tracks = [
        (18, "ar-dvorak", 0, 1), (42, "ar-evans", 1, 1), (68, "ar-smetana", 0, 1),
        (95, "ar-miles", 0, 0), (130, "ar-satie", 0, 0), (165, "ar-bach", 0, 0),
    ]
    for mins_ago, aid, alb_i, tr_i in today_tracks:
        ts = now - timedelta(minutes=mins_ago)
        entry = by_id[aid]
        alb = entry[4][alb_i]
        tr = alb[2][tr_i]
        add_play(ts, entry, album_override=alb, track_override=tr, client_override=("Feishin", 0), user="ondrej")

    # Inject 8 recent evening full-album immersion runs spread across hours 19-22 (smooth evening hump!)
    recent_runs = [
        (2, 20, "ar-dvorak", 0), (5, 21, "ar-evans", 1), (8, 19, "ar-smetana", 0),
        (12, 22, "ar-miles", 0), (16, 20, "ar-janacek", 0), (19, 21, "ar-debussy", 1),
        (23, 19, "ar-evans", 0), (27, 21, "ar-dvorak", 1),
    ]
    for d_ago, hr, aid, alb_i in recent_runs:
        run_ts = (now - timedelta(days=d_ago)).replace(hour=hr, minute=10, second=0)
        add_full_album_run(run_ts, aid, alb_i, user="ondrej")

    # Add signature favorite track spins across multiple artists so Top Tracks showcases rich album variety!
    signature_tracks = [
        ("ar-smetana", 0, 1, 22),  # Vltava
        ("ar-evans", 1, 1, 24),    # Waltz for Debby
        ("ar-miles", 0, 0, 19),    # So What
        ("ar-dvorak", 0, 1, 26),   # II. Largo
        ("ar-debussy", 1, 2, 17),  # Clair de lune
    ]
    for aid, alb_i, tr_i, spins in signature_tracks:
        entry = by_id[aid]
        alb = entry[4][alb_i]
        tr = alb[2][tr_i]
        for s_idx in range(spins):
            d_ago = 1 + ((s_idx * 13 + len(aid)) % 260)
            ts = (now - timedelta(days=d_ago)).replace(
                hour=rng.choice([8, 14, 18, 20, 21, 22]),
                minute=rng.randint(0, 59),
                second=rng.randint(0, 59),
            )
            if ts.year == current_year:
                add_play(ts, entry, album_override=alb, track_override=tr)

    # 2. Earlier months of current_year (seasonal arcs + visible August summer travel dip!)
    cutoff_recent = now - timedelta(days=59)
    for month in range(1, 13):
        month_start = datetime(current_year, month, 1, 0, 0, tzinfo=timezone.utc)
        if month_start >= cutoff_recent:
            continue
        next_month = datetime(
            current_year + (1 if month == 12 else 0),
            1 if month == 12 else month + 1,
            1, 0, 0, tzinfo=timezone.utc,
        )
        end_bound = min(next_month, cutoff_recent)
        days_span = max(1, (end_bound - month_start).days)
        # August travel dip: quiet vacation gap days 9..19!
        quiet_days = set(range(9, 20)) if month == 8 else {4, 17, 26}
        active_offsets = [d for d in range(days_span) if (d + 1) not in quiet_days] or list(range(days_span))
        target = int(MONTH_TARGET_PLAYS.get(month, 230) * (days_span / 30.0))
        pool = non_returning_ids if month <= 5 else all_ids
        for _ in range(max(14, target)):
            offset_day = rng.choice(active_offsets)
            hour = rng.choices(range(24), weights=HOUR_WEIGHTS, k=1)[0]
            ts = (month_start + timedelta(days=offset_day)).replace(
                hour=hour, minute=rng.randint(0, 59), second=rng.randint(0, 59),
            )
            artist_entry = pick_artist_for_slot(hour, month, pool_ids=pool)
            add_play(ts, artist_entry)
            if rng.random() < 0.084:
                add_short_attempt(ts + timedelta(seconds=35), artist_entry)

        # Inject 2-3 evening full-album immersion sessions per month
        album_showcase = [
            ("ar-bach", 1), ("ar-dvorak", 0), ("ar-evans", 0),
            ("ar-smetana", 0), ("ar-janacek", 0), ("ar-debussy", 1),
            ("ar-miles", 0), ("ar-frahm", 0), ("ar-sakamoto", 0),
        ]
        for slot_i in range(2 if month == 8 else 3):
            if slot_i * 8 + 2 < days_span:
                aid, alb_i = album_showcase[(month + slot_i) % len(album_showcase)]
                run_day = month_start + timedelta(days=slot_i * 8 + 2)
                if (run_day.day) not in quiet_days:
                    add_full_album_run(run_day.replace(hour=rng.choice([19, 20, 21, 22]), minute=5), aid, alb_i)

    # 3. Previous calendar year (~2,200 plays) so YoY growth, Returning Albums (>90d gap),
    # New Discoveries (first tracks in current_year), and Fastest-rising artist are rich.
    prev_year = current_year - 1
    new_discovery_artists = {"ar-dvorak", "ar-evans", "ar-frahm", "ar-sakamoto"}
    for month in range(1, 13):
        pool = all_ids if month <= 7 else non_returning_ids
        for _ in range(182):
            day = rng.randint(1, 28)
            hour = rng.choices(range(24), weights=HOUR_WEIGHTS, k=1)[0]
            ts = datetime(prev_year, month, day, hour, rng.randint(0, 59), 12, tzinfo=timezone.utc)
            artist_entry = pick_artist_for_slot(hour, month, pool_ids=pool)
            # Keep Dvořák much lower in prev_year so he is the unmistakable Fastest-Rising Artist!
            if artist_entry[0] == "ar-dvorak" and rng.random() < 0.72:
                artist_entry = by_id["ar-bach"]
            album_entry = rng.choice(artist_entry[4])
            # Reserve the first two tracks of new_discovery_artists exclusively for current_year
            tracks = album_entry[2][2:] if (artist_entry[0] in new_discovery_artists and len(album_entry[2]) > 2) else album_entry[2]
            add_play(ts, artist_entry, album_override=album_entry, track_override=rng.choice(tracks))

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
        conn.executemany(
            """
            INSERT INTO play_attempts (
                played_at, played_at_epoch, username, client_name,
                track_id, title, artist, album, is_transcoding,
                duration_sec, outcome, source_id, source_name,
                attempt_id, duration_confidence, artist_id, album_id, record_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            attempts,
        )
        conn.commit()
    print(f"Seeded {len(rows)} plays & {len(attempts)} short attempts across {len(CATALOG)} artists into {DB_PATH}")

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

    // Serve print-inspired record-sleeve SVGs on the same origin so canvas export stays untainted
    await page.route("**/api/coverart*", (route) => {
      const url = new URL(route.request().url());
      const id = url.searchParams.get("id") || url.searchParams.get("album") || "dvorak-nw";
      route.fulfill({
        status: 200,
        contentType: "image/svg+xml; charset=utf-8",
        body: coverSvgForKey(id),
      });
    });

    await page.route("**/api/stats/album-cover*", (route) => {
      const url = new URL(route.request().url());
      const album = url.searchParams.get("album") || "dvorak-nw";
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
          source_id: entry.source_id || "srv-prague",
        }));
      }
      if (body.rising_artist && !body.rising_artist.source_id) {
        body.rising_artist = { ...body.rising_artist, source_id: "srv-prague" };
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

    // Live Now Playing track with authentic cover art
    await page.route("**/api/stats/now-playing*", (route) => {
      route.fulfill({
        status: 200,
        json: [
          {
            username: "ondrej",
            title: "II. Largo",
            artist: "Antonín Dvořák",
            client_name: "Feishin",
            seconds_elapsed: 248,
            source_name: "Prague HiFi",
            source_id: "srv-prague",
            track_id: "tr-dvorak-nw-2",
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
    await page.locator("#relationScatterChart canvas").first().waitFor({ state: "visible" });
    await page.locator("#relationTrendChart canvas").first().waitFor({ state: "visible" });
    await settle(page, 1200);

    // 1) Hero top view: Header + Now Playing + 4-Col Hairline Ledger + Top Music Podium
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

    // 3) Charts: Clients & Signal Path + 24-Hour Device Handoff + Daily Trend + Weekday × Hour
    const chartsClip = await clipElements(page, [
      'section[aria-label="Charts"]',
      'section[aria-label="Daily Trend"]',
      'section[aria-label="Weekday × Hour"]',
    ], 22);
    await page.screenshot({
      path: path.join(OUTPUT_DIR, "dashboard-frappe-charts.png"),
      clip: chartsClip,
      fullPage: true,
    });
    console.log("Captured dashboard-frappe-charts.png");

    // 4) Cross Analysis 2x2 Observatory (Taste Footprint, Listening Stream, Artist × Client Pivot Matrix, Period Trajectory)
    await page.locator('[data-matrix-pivot="client"]').click();
    await settle(page, 500);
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
    await page.locator("#reviewCalendarChart canvas").first().waitFor({ state: "visible" });
    await page.locator("#reviewMonthlyChart canvas").first().waitFor({ state: "visible" });
    await page.locator("#reviewCircadianChart canvas").first().waitFor({ state: "visible" });
    await page.locator("#reviewSupporterSeal").waitFor({ state: "visible" });
    await settle(page, 1200);
    await page.screenshot({
      path: path.join(OUTPUT_DIR, "listening-review.png"),
      fullPage: true,
    });
    console.log("Captured listening-review.png");

    // 8) Offline Gatefold Liner-Note Share Poster (1080x1350 native canvas PNG)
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
