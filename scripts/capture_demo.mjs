#!/usr/bin/env node
/**
 * Reproducible animated product-intro generator for Navidrome Stat README.
 *
 * Captures a 6-scene interactive walkthrough (~14s seamless loop) at 1280×800
 * (2x retina downsampled via Lanczos) with a tasteful visual pointer & click
 * ring overlay, then encodes:
 *   - assets/screenshots/demo.webp (animated WebP via img2webp, target 0.8–2.8 MB)
 *   - optional H.264 MP4 when --mp4-out <path> or DEMO_MP4_OUT is provided.
 *
 * Reuses the synthetic Prague HiFi / Vinyl Archive classical & jazz database
 * and archival record sleeves from scripts/capture_screenshots.mjs.
 */

import { chromium } from "@playwright/test";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  OUTPUT_DIR,
  resolvePython,
  seedSyntheticDatabase,
  settle,
  setupDemoRoutes,
  startDemoServer,
  stopDemoServer,
  waitForImages,
} from "./capture_screenshots.mjs";

const PORT = Number(process.env.DEMO_PORT || 39431);
const VIEWPORT = { width: 1280, height: 800 };
const WEBP_OUT = path.join(OUTPUT_DIR, "demo.webp");

function parseArgs(argv) {
  let mp4Out = process.env.DEMO_MP4_OUT || "";
  let webpOut = WEBP_OUT;
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === "--mp4-out" && argv[i + 1]) {
      mp4Out = path.resolve(argv[i + 1]);
      i += 1;
    } else if (argv[i] === "--webp-out" && argv[i + 1]) {
      webpOut = path.resolve(argv[i + 1]);
      i += 1;
    }
  }
  return { mp4Out, webpOut };
}

function easeInOutCubic(t) {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

export async function installPointerOverlay(page) {
  await page.evaluate(() => {
    if (document.getElementById("__demoPointerRoot")) return;
    const style = document.createElement("style");
    style.id = "__demoPointerStyle";
    style.textContent = `
      #__demoPointerRoot {
        position: fixed;
        inset: 0;
        pointer-events: none;
        z-index: 2147483646;
      }
      #__demoPointerDot {
        position: fixed;
        left: -100px;
        top: -100px;
        width: 18px;
        height: 18px;
        border-radius: 9999px;
        transform: translate(-50%, -50%) scale(1);
        background: color-mix(in srgb, var(--accent, #ca9ee6) 92%, #ffffff 8%);
        border: 2.5px solid rgba(255, 255, 255, 0.96);
        box-shadow: 0 3px 12px rgba(0, 0, 0, 0.42), 0 0 0 1px rgba(0, 0, 0, 0.2);
        opacity: 0;
      }
      #__demoPointerRing {
        position: fixed;
        left: -100px;
        top: -100px;
        width: 24px;
        height: 24px;
        border-radius: 9999px;
        transform: translate(-50%, -50%) scale(1);
        border: 2.5px solid color-mix(in srgb, var(--accent, #ca9ee6) 85%, #ffffff 15%);
        box-shadow: 0 0 10px color-mix(in srgb, var(--accent, #ca9ee6) 45%, transparent);
        opacity: 0;
      }
    `;
    document.head.appendChild(style);
    const root = document.createElement("div");
    root.id = "__demoPointerRoot";
    const ring = document.createElement("div");
    ring.id = "__demoPointerRing";
    const dot = document.createElement("div");
    dot.id = "__demoPointerDot";
    root.append(ring, dot);
    document.body.appendChild(root);
  });
}

export async function setPointerState(page, { x, y, visible = true, pressed = false, ring = 0 }) {
  await installPointerOverlay(page);
  await page.evaluate(
    ({ px, py, vis, down, rp }) => {
      const dot = document.getElementById("__demoPointerDot");
      const ringEl = document.getElementById("__demoPointerRing");
      if (!dot || !ringEl) return;
      dot.style.left = `${px}px`;
      dot.style.top = `${py}px`;
      dot.style.opacity = vis ? "1" : "0";
      dot.style.transform = `translate(-50%, -50%) scale(${down ? 0.78 : 1})`;

      ringEl.style.left = `${px}px`;
      ringEl.style.top = `${py}px`;
      if (rp > 0 && vis) {
        const scale = 1 + rp * 2.1;
        const opacity = Math.max(0, (1 - rp) * 0.92);
        ringEl.style.opacity = opacity.toFixed(3);
        ringEl.style.transform = `translate(-50%, -50%) scale(${scale.toFixed(3)})`;
      } else {
        ringEl.style.opacity = "0";
      }
    },
    { px: x, py: y, vis: visible, down: pressed, rp: ring },
  );
}

export async function elementCenter(page, selector) {
  const box = await page.locator(selector).first().boundingBox();
  if (!box) throw new Error(`Element not visible for pointer target: ${selector}`);
  return {
    x: Math.round(box.x + box.width / 2),
    y: Math.round(box.y + box.height / 2),
  };
}

export function createTimelineRecorder(rawDir) {
  const frames = [];
  let seq = 0;
  let lastPointer = { x: 640, y: 360, visible: false };

  async function snap(page, durationMs, meta = {}) {
    seq += 1;
    const filename = `raw_${String(seq).padStart(4, "0")}.png`;
    const filePath = path.join(rawDir, filename);
    await page.screenshot({ path: filePath, fullPage: false });
    frames.push({ file: filePath, durationMs, ...meta });
    return filePath;
  }

  async function hidePointer(page) {
    lastPointer.visible = false;
    await setPointerState(page, { ...lastPointer, visible: false, ring: 0 });
  }

  async function movePointer(page, target, { steps = 5, stepMs = 65, from = null } = {}) {
    const start = from || (lastPointer.visible ? { x: lastPointer.x, y: lastPointer.y } : { x: target.x - 110, y: target.y - 60 });
    for (let i = 1; i <= steps; i += 1) {
      const t = easeInOutCubic(i / steps);
      const x = Math.round(start.x + (target.x - start.x) * t);
      const y = Math.round(start.y + (target.y - start.y) * t);
      lastPointer = { x, y, visible: true };
      await setPointerState(page, { x, y, visible: true, pressed: false, ring: 0 });
      await snap(page, stepMs);
    }
  }

  async function clickPulse(page, target, { stepMs = 75 } = {}) {
    lastPointer = { x: target.x, y: target.y, visible: true };
    await setPointerState(page, { x: target.x, y: target.y, visible: true, pressed: true, ring: 0.15 });
    await snap(page, stepMs);
    await setPointerState(page, { x: target.x, y: target.y, visible: true, pressed: false, ring: 0.58 });
    await snap(page, stepMs);
    await setPointerState(page, { x: target.x, y: target.y, visible: true, pressed: false, ring: 0.92 });
    await snap(page, stepMs);
  }

  async function smoothScrollTo(page, targetY, { steps = 7, stepMs = 65 } = {}) {
    const startY = await page.evaluate(() => window.scrollY);
    const maxY = await page.evaluate(
      () => Math.max(0, document.documentElement.scrollHeight - window.innerHeight),
    );
    const clamped = Math.max(0, Math.min(maxY, Math.round(targetY)));
    for (let i = 1; i <= steps; i += 1) {
      const y = Math.round(startY + (clamped - startY) * easeInOutCubic(i / steps));
      await page.evaluate((pos) => window.scrollTo(0, pos), y);
      await page.waitForTimeout(30);
      await snap(page, stepMs);
    }
  }

  async function scrollTargetY(page, selector, offsetTop = 24) {
    return page.evaluate(
      ({ sel, offset }) => {
        const el = document.querySelector(sel);
        if (!el) return 0;
        const rect = el.getBoundingClientRect();
        return Math.max(0, Math.round(rect.top + window.scrollY - offset));
      },
      { sel: selector, offset: offsetTop },
    );
  }

  function addDissolve(fromFile, toFile, steps = 2, stepMs = 70) {
    frames.push({
      type: "dissolve",
      from: fromFile,
      to: toFile,
      steps,
      stepMs,
    });
  }

  return {
    frames,
    snap,
    hidePointer,
    movePointer,
    clickPulse,
    smoothScrollTo,
    scrollTargetY,
    addDissolve,
  };
}

export function compileFramesToMedia({
  timeline,
  workDir,
  width = 1280,
  height = 800,
  webpOut = "",
  mp4Out = "",
  webpMaxBytes = 2_800_000,
  webpQuality = 82,
}) {
  const manifestPath = path.join(workDir, "manifest.json");
  fs.writeFileSync(
    manifestPath,
    JSON.stringify({
      timeline,
      workDir,
      width,
      height,
      webpOut,
      mp4Out,
      webpMaxBytes,
      webpQuality,
    }),
  );

  const compilerPy = `
import json
import os
import subprocess
import sys
from pathlib import Path
from PIL import Image

cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
work_dir = Path(cfg["workDir"])
scaled_dir = work_dir / "scaled"
scaled_dir.mkdir(parents=True, exist_ok=True)
W, H = int(cfg["width"]), int(cfg["height"])

cache = {}
def load_scaled(raw_path):
    if raw_path in cache:
        return cache[raw_path]
    out_path = scaled_dir / Path(raw_path).name
    with Image.open(raw_path) as im:
        rgb = im.convert("RGB")
        if rgb.size != (W, H):
            rgb = rgb.resize((W, H), Image.Resampling.LANCZOS)
        rgb.save(out_path, format="PNG")
    cache[raw_path] = out_path
    return out_path

final_frames = []
blend_idx = 0
for item in cfg["timeline"]:
    if item.get("type") == "dissolve":
        a_path = load_scaled(item["from"])
        b_path = load_scaled(item["to"])
        steps = int(item.get("steps", 2))
        step_ms = int(item.get("stepMs", 70))
        with Image.open(a_path) as im_a, Image.open(b_path) as im_b:
            for s in range(1, steps + 1):
                alpha = s / (steps + 1)
                blend_idx += 1
                out_path = scaled_dir / f"blend_{blend_idx:04d}.png"
                Image.blend(im_a, im_b, alpha).save(out_path, format="PNG")
                final_frames.append((str(out_path), step_ms))
    else:
        out_path = load_scaled(item["file"])
        final_frames.append((str(out_path), int(item["durationMs"])))

total_ms = sum(d for _, d in final_frames)
print(f"Prepared {len(final_frames)} frames ({total_ms / 1000:.2f}s total) at {W}x{H}")

webp_out = cfg.get("webpOut") or ""
if webp_out:
    Path(webp_out).parent.mkdir(parents=True, exist_ok=True)
    max_bytes = int(cfg.get("webpMaxBytes", 2_800_000))
    qualities = [int(cfg.get("webpQuality", 82)), 76, 70, 64]
    chosen_size = 0
    chosen_q = qualities[0]
    for q in qualities:
        cmd = ["img2webp", "-loop", "0"]
        for fpath, dur in final_frames:
            cmd.extend(["-d", str(dur), "-lossy", "-q", str(q), "-m", "4", fpath])
        cmd.extend(["-o", webp_out])
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"img2webp failed (q={q}): {res.stderr}")
        size = os.path.getsize(webp_out)
        chosen_size = size
        chosen_q = q
        if size <= max_bytes:
            break
    print(f"Encoded WebP: {webp_out} ({chosen_size:,} bytes, q={chosen_q})")

mp4_out = cfg.get("mp4Out") or ""
if mp4_out:
    Path(mp4_out).parent.mkdir(parents=True, exist_ok=True)
    concat_file = work_dir / "concat.txt"
    lines = []
    for fpath, dur in final_frames:
        lines.append(f"file '{fpath}'")
        lines.append(f"duration {dur / 1000.0:.4f}")
    if final_frames:
        lines.append(f"file '{final_frames[-1][0]}'")
    concat_file.write_text("\\n".join(lines) + "\\n", encoding="utf-8")
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-r", "30",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        mp4_out,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {res.stderr}")
    print(f"Encoded MP4: {mp4_out} ({os.path.getsize(mp4_out):,} bytes)")
`;

  const result = spawnSync("python3", ["-c", compilerPy, manifestPath], {
    encoding: "utf-8",
  });
  if (result.status !== 0) {
    throw new Error(`Media compilation failed:\n${result.stdout}\n${result.stderr}`);
  }
  console.log(result.stdout.trim());
}

export async function switchLiveAppearanceAndLocale(page, {
  locale = null,
  mode = null,
  palette = null,
  theme = null,
}) {
  await page.evaluate(
    ({ loc, m, pal, th }) => {
      if (m) window.localStorage.setItem("navidrome-theme-mode", m);
      if (pal) window.localStorage.setItem("navidrome-theme-palette", pal);
      if (th) window.localStorage.setItem("navidrome-theme", th);
      if (m || pal || th) {
        window.dispatchEvent(new StorageEvent("storage", {
          key: "navidrome-theme-palette",
          newValue: pal || window.localStorage.getItem("navidrome-theme-palette"),
        }));
      }
      if (loc) {
        window.localStorage.setItem("navidrome-language", loc);
        window.dispatchEvent(new StorageEvent("storage", {
          key: "navidrome-language",
          newValue: loc,
        }));
      }
    },
    { loc: locale, m: mode, pal: palette, th: theme },
  );
}

async function main() {
  const { mp4Out, webpOut } = parseArgs(process.argv.slice(2));
  fs.mkdirSync(path.dirname(webpOut), { recursive: true });
  if (mp4Out) fs.mkdirSync(path.dirname(mp4Out), { recursive: true });

  const pythonBin = resolvePython();
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "navidrome-stat-demo-"));
  const rawDir = path.join(tmpDir, "raw");
  fs.mkdirSync(rawDir, { recursive: true });
  const dbPath = path.join(tmpDir, "synthetic.db");

  let server = null;
  let browser = null;

  try {
    seedSyntheticDatabase(pythonBin, dbPath);
    server = await startDemoServer(pythonBin, dbPath, PORT);
    const { baseUrl } = server;

    browser = await chromium.launch({ headless: true });
    const context = await browser.newContext({
      viewport: VIEWPORT,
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
    await setupDemoRoutes(page);

    const rec = createTimelineRecorder(rawDir);

    // -----------------------------------------------------------------------
    // SCENE 1: Dashboard Overview (Catppuccin Frappé, English, ~2.2s)
    // -----------------------------------------------------------------------
    await page.goto(`${baseUrl}/?days=30&timezone=UTC`, { waitUntil: "networkidle" });
    await page.locator("#topTracksChart .ranking-row").first().waitFor({ state: "visible" });
    await page.locator("#relationScatterChart canvas").first().waitFor({ state: "visible" });
    await page.locator("#relationTrendChart canvas").first().waitFor({ state: "visible" });
    await settle(page, 1000);

    const firstHeroFrame = await rec.snap(page, 1250);

    const topTrackCenter = await elementCenter(page, "#topTracksChart .ranking-row");
    await rec.movePointer(page, topTrackCenter, {
      steps: 6,
      stepMs: 65,
      from: { x: 640, y: 280 },
    });
    await rec.clickPulse(page, topTrackCenter, { stepMs: 75 });
    const preDrawerFrame = rec.frames[rec.frames.length - 1].file;

    // -----------------------------------------------------------------------
    // SCENE 2: Scoped Track Detail Drawer (~2.2s)
    // -----------------------------------------------------------------------
    await page.locator("#topTracksChart .ranking-row").first().click();
    await page.locator("#entityDetailContent").waitFor({ state: "visible" });
    await page.locator("#entityTrendChart canvas").first().waitFor({ state: "visible" });
    await settle(page, 700);
    await rec.hidePointer(page);

    const drawerOpenFile = path.join(rawDir, "stage_drawer_open.png");
    await page.screenshot({ path: drawerOpenFile, fullPage: false });
    rec.addDissolve(preDrawerFrame, drawerOpenFile, 2, 65);
    await rec.snap(page, 1150);

    const drawerCloseCenter = await elementCenter(page, "#entityDetailClose");
    await rec.movePointer(page, drawerCloseCenter, {
      steps: 5,
      stepMs: 65,
      from: { x: 960, y: 340 },
    });
    await rec.clickPulse(page, drawerCloseCenter, { stepMs: 70 });
    const preCloseFrame = rec.frames[rec.frames.length - 1].file;

    await page.locator("#entityDetailClose").click();
    await page.locator("#entityDetailLayer.hidden").waitFor({ state: "attached" });
    await rec.hidePointer(page);
    await page.waitForTimeout(200);
    const afterCloseFile = path.join(rawDir, "stage_after_close.png");
    await page.screenshot({ path: afterCloseFile, fullPage: false });
    rec.addDissolve(preCloseFrame, afterCloseFile, 2, 60);
    await rec.snap(page, 160);

    // -----------------------------------------------------------------------
    // SCENE 3: 24h Device Handoff & Cross Analysis (~2.5s)
    // -----------------------------------------------------------------------
    const handoffY = await rec.scrollTargetY(page, 'section[aria-label="Charts"]', 22);
    await rec.smoothScrollTo(page, handoffY, { steps: 6, stepMs: 65 });
    await rec.snap(page, 560);

    const relationsY = await rec.scrollTargetY(page, "#dataRelationsSection", 18);
    await rec.smoothScrollTo(page, relationsY, { steps: 6, stepMs: 65 });
    await rec.snap(page, 260);

    const clientPivotCenter = await elementCenter(page, '[data-matrix-pivot="client"]');
    await rec.movePointer(page, clientPivotCenter, {
      steps: 5,
      stepMs: 65,
      from: { x: 640, y: 460 },
    });
    await rec.clickPulse(page, clientPivotCenter, { stepMs: 70 });
    await page.locator('[data-matrix-pivot="client"]').click();
    await settle(page, 450);
    await rec.hidePointer(page);
    await rec.snap(page, 620);

    // -----------------------------------------------------------------------
    // SCENE 4: Top-Bar ◎ Review -> Yearly Listening Review (~2.6s)
    // -----------------------------------------------------------------------
    await rec.smoothScrollTo(page, 0, { steps: 5, stepMs: 60 });
    const reviewLinkCenter = await elementCenter(page, "#reviewLink");
    await rec.movePointer(page, reviewLinkCenter, {
      steps: 5,
      stepMs: 60,
      from: { x: 760, y: 200 },
    });
    await rec.clickPulse(page, reviewLinkCenter, { stepMs: 70 });
    const preReviewFrame = rec.frames[rec.frames.length - 1].file;

    await page.locator("#reviewLink").click();
    await page.locator("#reviewContent").waitFor({ state: "visible" });
    await page.locator("#reviewCalendarChart canvas").first().waitFor({ state: "visible" });
    await page.locator("#reviewMonthlyChart canvas").first().waitFor({ state: "visible" });
    await page.locator("#reviewCircadianChart canvas").first().waitFor({ state: "visible" });
    await settle(page, 900);
    await rec.hidePointer(page);

    const reviewTopFile = path.join(rawDir, "stage_review_top.png");
    await page.screenshot({ path: reviewTopFile, fullPage: false });
    rec.addDissolve(preReviewFrame, reviewTopFile, 2, 70);
    await rec.snap(page, 680);

    // Toggle Listening time metric
    const listenTimeCenter = await elementCenter(page, '[data-review-metric="listen_time"]');
    await rec.movePointer(page, listenTimeCenter, {
      steps: 4,
      stepMs: 60,
      from: { x: 420, y: 290 },
    });
    await rec.clickPulse(page, listenTimeCenter, { stepMs: 65 });
    await page.locator('[data-review-metric="listen_time"]').click();
    await settle(page, 500);
    await rec.hidePointer(page);

    // Briefly glide down to Per month + Top artist by month + 7x24 circadian rhythm
    const monthlyY = await rec.scrollTargetY(page, "#reviewMonthlyChart", 92);
    await rec.smoothScrollTo(page, monthlyY, { steps: 5, stepMs: 65 });
    await rec.snap(page, 520);
    await rec.smoothScrollTo(page, 0, { steps: 4, stepMs: 55 });

    // -----------------------------------------------------------------------
    // SCENE 5: 1080×1350 Offline Share Card (~2.2s)
    // -----------------------------------------------------------------------
    const shareBtnCenter = await elementCenter(page, "#reviewShareButton");
    await rec.movePointer(page, shareBtnCenter, {
      steps: 4,
      stepMs: 60,
      from: { x: 820, y: 310 },
    });
    await rec.clickPulse(page, shareBtnCenter, { stepMs: 70 });
    const preShareFrame = rec.frames[rec.frames.length - 1].file;

    await page.locator("#reviewShareButton").click();
    await page.locator("#reviewShareDialog:not([hidden])").waitFor({ state: "visible" });
    await settle(page, 700);
    await rec.hidePointer(page);

    const shareDarkFile = path.join(rawDir, "stage_share_dark.png");
    await page.screenshot({ path: shareDarkFile, fullPage: false });
    rec.addDissolve(preShareFrame, shareDarkFile, 2, 70);
    await rec.snap(page, 1380);
    const lastDarkShareFrame = rec.frames[rec.frames.length - 1].file;

    // -----------------------------------------------------------------------
    // SCENE 6: Instant Light-Theme (Catppuccin Latte) & 简体中文 Adaptation (~2.4s)
    // -----------------------------------------------------------------------
    await switchLiveAppearanceAndLocale(page, {
      locale: "zh-CN",
      mode: "light",
      palette: "catppuccin",
      theme: "latte",
    });
    await settle(page, 800);

    const shareLightZhFile = path.join(rawDir, "stage_share_light_zh.png");
    await page.screenshot({ path: shareLightZhFile, fullPage: false });
    rec.addDissolve(lastDarkShareFrame, shareLightZhFile, 3, 75);
    await rec.snap(page, 1150);
    const lastLightShareFrame = rec.frames[rec.frames.length - 1].file;

    // Close modal to reveal Catppuccin Latte + 简体中文 Listening Review
    await page.locator("#reviewShareClose").click();
    await page.locator("#reviewShareDialog[hidden]").waitFor({ state: "attached" });
    await settle(page, 450);

    const reviewLightZhFile = path.join(rawDir, "stage_review_light_zh.png");
    await page.screenshot({ path: reviewLightZhFile, fullPage: false });
    rec.addDissolve(lastLightShareFrame, reviewLightZhFile, 2, 70);
    await rec.snap(page, 950);
    const finalFrame = rec.frames[rec.frames.length - 1].file;

    // Smooth cross-dissolve back into Scene 1 for a seamless infinite loop
    rec.addDissolve(finalFrame, firstHeroFrame, 3, 80);

    compileFramesToMedia({
      timeline: rec.frames,
      workDir: tmpDir,
      width: VIEWPORT.width,
      height: VIEWPORT.height,
      webpOut,
      mp4Out,
    });

    const serverLogs = server.getLogs();
    if (serverLogs.includes("ERROR")) {
      console.warn("Server stderr excerpt:", serverLogs.slice(0, 600));
    }
  } finally {
    if (browser) await browser.close();
    if (server) await stopDemoServer(server.proc);
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  main().catch((err) => {
    console.error(err);
    process.exit(1);
  });
}
