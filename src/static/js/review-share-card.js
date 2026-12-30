/**
 * Offline HTML5 Canvas renderer for the 1080×1350 Archival Gatefold Liner-Note
 * Listening Review share poster.
 *
 * Strictly privacy-safe by default: username, server ID, timezone, and host URL
 * are never drawn unless `includeUsername` is explicitly enabled (and even then
 * only the username is shown — never server/host/timezone).
 */

const CARD_WIDTH = 1080;
const CARD_HEIGHT = 1350;
const SANS_FONT = 'ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif';
const MONO_FONT = '"SF Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace';
const WEEKDAY_KEYS = Object.freeze(['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']);

function readThemePalette() {
    const styles = getComputedStyle(document.documentElement);
    const read = (prop, fallback) => styles.getPropertyValue(prop).trim() || fallback;
    const isLight = document.documentElement.dataset.scheme === 'light';
    return {
        isLight,
        pageBg: read('--page-bg', isLight ? '#f5f7fa' : '#0f141b'),
        surface: read('--surface', isLight ? '#ffffff' : '#171e27'),
        surfaceRaised: read('--surface-raised', isLight ? '#f0f3f7' : '#1d2631'),
        fieldBg: read('--field-bg', isLight ? '#e8edf3' : '#222c38'),
        border: read('--border', isLight ? '#7a899a' : '#607086'),
        text: read('--text', isLight ? '#182230' : '#f1f5f9'),
        muted: read('--text-muted', isLight ? '#465568' : '#b9c4d0'),
        dim: read('--text-dim', isLight ? '#56677a' : '#93a1b1'),
        accent: read('--accent', isLight ? '#0369a1' : '#38bdf8'),
        accentStrong: read('--accent-strong', isLight ? '#075985' : '#7dd3fc'),
        accentContrast: read('--accent-contrast', isLight ? '#ffffff' : '#082331'),
        chart1: read('--chart-1', '#38bdf8'),
        chart2: read('--chart-2', '#a78bfa'),
        chart3: read('--chart-3', '#9bd65d'),
        chart4: read('--chart-4', '#f7c65c'),
        chart5: read('--chart-5', '#fb923c'),
        supHi: read('--sup-hi', '#bae6fd'),
        supMain: read('--sup-main', '#38bdf8'),
        supSec: read('--sup-sec', '#818cf8'),
        supInk: read('--sup-ink', isLight ? '#0c4a6e' : '#f0f9ff'),
    };
}

function withAlpha(color, alpha) {
    const trimmed = String(color || '').trim();
    if (trimmed.startsWith('#')) {
        let hex = trimmed.slice(1);
        if (hex.length === 3) hex = hex.split('').map((c) => c + c).join('');
        if (hex.length === 6) {
            const r = Number.parseInt(hex.slice(0, 2), 16);
            const g = Number.parseInt(hex.slice(2, 4), 16);
            const b = Number.parseInt(hex.slice(4, 6), 16);
            return `rgba(${r}, ${g}, ${b}, ${alpha})`;
        }
    }
    const rgbMatch = trimmed.match(/rgba?\(([^)]+)\)/);
    if (rgbMatch) {
        const parts = rgbMatch[1].split(',').map((s) => Number.parseFloat(s.trim()));
        if (parts.length >= 3) {
            return `rgba(${parts[0]}, ${parts[1]}, ${parts[2]}, ${alpha})`;
        }
    }
    return trimmed;
}

function drawRoundedRectPath(ctx, x, y, w, h, r) {
    const radius = Math.max(0, Math.min(r, w / 2, h / 2));
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.arcTo(x + w, y, x + w, y + h, radius);
    ctx.arcTo(x + w, y + h, x, y + h, radius);
    ctx.arcTo(x, y + h, x, y, radius);
    ctx.arcTo(x, y, x + w, y, radius);
    ctx.closePath();
}

function drawHairline(ctx, x1, y1, x2, y2, color, width = 1) {
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();
    ctx.restore();
}

function truncateText(ctx, text, maxWidth) {
    const value = String(text || '');
    if (ctx.measureText(value).width <= maxWidth) return value;
    const ellipsis = '…';
    let low = 0;
    let high = value.length;
    while (low < high) {
        const mid = Math.ceil((low + high) / 2);
        if (ctx.measureText(value.slice(0, mid) + ellipsis).width <= maxWidth) {
            low = mid;
        } else {
            high = mid - 1;
        }
    }
    return low > 0 ? value.slice(0, low) + ellipsis : ellipsis;
}

function fitFont(ctx, text, maxWidth, startPx, minPx, weight = '700', family = SANS_FONT) {
    const step = startPx - minPx <= 4 ? 0.5 : 2;
    for (let size = startPx; size >= minPx; size -= step) {
        ctx.font = `${weight} ${size}px ${family}`;
        if (ctx.measureText(text).width <= maxWidth) return size;
    }
    ctx.font = `${weight} ${minPx}px ${family}`;
    return minPx;
}

function collectDomCovers(listId) {
    const list = document.getElementById(listId);
    if (!list) return [];
    return [...list.querySelectorAll('li.review-top-item')].map((li) => {
        const img = li.querySelector('img.review-top-cover');
        if (img && img.complete && img.naturalWidth > 0) return img;
        return null;
    });
}

function drawMiniVinyl(ctx, cx, cy, radius, color, centerColor) {
    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    ctx.fillStyle = '#111620';
    ctx.fill();
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = withAlpha(color, 0.72);
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(cx, cy, radius * 0.44, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.fill();

    ctx.beginPath();
    ctx.arc(cx, cy, radius * 0.14, 0, Math.PI * 2);
    ctx.fillStyle = centerColor;
    ctx.fill();
    ctx.restore();
}

function drawPeekingVinylDisc(ctx, cx, cy, radius, palette) {
    ctx.save();
    // Subtle cast shadow
    ctx.shadowColor = 'rgba(0, 0, 0, 0.34)';
    ctx.shadowBlur = 20;
    ctx.shadowOffsetX = 4;
    ctx.shadowOffsetY = 8;
    ctx.beginPath();
    ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    ctx.fillStyle = '#12151e';
    ctx.fill();
    ctx.restore();

    // Micro-grooves
    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    ctx.strokeStyle = palette.isLight ? 'rgba(15, 23, 42, 0.22)' : 'rgba(255, 255, 255, 0.2)';
    ctx.lineWidth = 1.5;
    ctx.stroke();
    for (let r = radius - 8; r >= radius * 0.44; r -= 5.5) {
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.055)';
        ctx.lineWidth = 1;
        ctx.stroke();
    }
    // Specular light arc
    ctx.beginPath();
    ctx.arc(cx, cy, radius * 0.74, -0.7, 0.45);
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.18)';
    ctx.lineWidth = 2.5;
    ctx.stroke();

    // Pressed center label
    ctx.beginPath();
    ctx.arc(cx, cy, radius * 0.36, 0, Math.PI * 2);
    ctx.fillStyle = palette.accent;
    ctx.fill();
    ctx.beginPath();
    ctx.arc(cx, cy, radius * 0.25, 0, Math.PI * 2);
    ctx.strokeStyle = withAlpha(palette.accentContrast, 0.4);
    ctx.lineWidth = 1;
    ctx.stroke();

    // Spindle hole
    ctx.beginPath();
    ctx.arc(cx, cy, 6, 0, Math.PI * 2);
    ctx.fillStyle = palette.pageBg;
    ctx.fill();
    ctx.restore();
}

function drawSleeve(ctx, img, x, y, size, radius, fallbackText, accentColor, palette, { shadow = false, alpha = 1 } = {}) {
    ctx.save();
    ctx.globalAlpha = alpha;
    if (shadow) {
        ctx.shadowColor = 'rgba(0, 0, 0, 0.36)';
        ctx.shadowBlur = 24;
        ctx.shadowOffsetX = 0;
        ctx.shadowOffsetY = 10;
    }
    drawRoundedRectPath(ctx, x, y, size, size, radius);
    ctx.fillStyle = palette.fieldBg;
    ctx.fill();
    ctx.shadowColor = 'transparent';

    let drewImage = false;
    if (img) {
        try {
            ctx.save();
            drawRoundedRectPath(ctx, x, y, size, size, radius);
            ctx.clip();
            ctx.drawImage(img, x, y, size, size);
            ctx.restore();
            drewImage = true;
        } catch (_err) {
            drewImage = false;
        }
    }
    if (!drewImage) {
        drawRoundedRectPath(ctx, x, y, size, size, radius);
        ctx.fillStyle = withAlpha(accentColor, palette.isLight ? 0.14 : 0.22);
        ctx.fill();
        // Archival typographic monogram fallback
        ctx.strokeStyle = withAlpha(accentColor, 0.32);
        ctx.lineWidth = 1;
        drawRoundedRectPath(ctx, x + 6, y + 6, size - 12, size - 12, Math.max(2, radius - 3));
        ctx.stroke();
        ctx.fillStyle = accentColor;
        const fontSize = Math.max(18, Math.round(size * 0.34));
        ctx.font = `700 ${fontSize}px ${SANS_FONT}`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        const initial = String(fallbackText || '?').trim().charAt(0).toUpperCase() || '?';
        ctx.fillText(initial, x + size / 2, y + size / 2 + 1);
    }

    // Crisp hairline sleeve edge
    drawRoundedRectPath(ctx, x, y, size, size, radius);
    ctx.strokeStyle = withAlpha(palette.border, palette.isLight ? 0.3 : 0.38);
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.restore();
}

function buildCircadianGrid(review, metric) {
    const grid = Array.from({ length: 7 }, () => Array(24).fill(0));
    const raw = Array.isArray(review.weekday_hourly) ? review.weekday_hourly : [];
    if (raw.length > 0) {
        raw.forEach((cell) => {
            const w = Number(cell.weekday);
            const h = Number(cell.hour);
            if (w >= 0 && w < 7 && h >= 0 && h < 24) {
                grid[w][h] = metric === 'listen_time'
                    ? (Number(cell.total_listen_sec) || 0)
                    : (Number(cell.count) || 0);
            }
        });
        return grid;
    }
    const weekdays = Array.isArray(review.weekday) ? review.weekday : [];
    const hours = Array.isArray(review.hourly) ? review.hourly : [];
    const field = metric === 'listen_time' ? 'total_listen_sec' : 'count';
    const hourSum = hours.reduce((s, item) => s + (Number(item[field]) || 0), 0) || 1;
    for (let w = 0; w < 7; w += 1) {
        const wVal = Number(weekdays.find((i) => Number(i.weekday) === w)?.[field]) || 0;
        for (let h = 0; h < 24; h += 1) {
            const hVal = Number(hours.find((i) => Number(i.hour) === h)?.[field]) || 0;
            grid[w][h] = (wVal * hVal) / hourSum;
        }
    }
    return grid;
}

export function shareCardFilename(review) {
    if (!review) return 'navidrome-stat-review.png';
    const period = review.period === 'month' && review.month
        ? `${review.year}-${String(review.month).padStart(2, '0')}`
        : String(review.year || 'review');
    return `navidrome-stat-review-${period}.png`;
}

export function renderReviewShareCard({
    canvas,
    review,
    metric = 'plays',
    supporter = null,
    includeUsername = false,
    covers = null,
    t,
    formatNumber,
    formatDuration,
    formatRecordedDuration,
}) {
    if (!canvas || !review) return;
    canvas.width = CARD_WIDTH;
    canvas.height = CARD_HEIGHT;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const palette = readThemePalette();
    const hairline = withAlpha(palette.border, palette.isLight ? 0.28 : 0.34);
    const softHairline = withAlpha(palette.border, palette.isLight ? 0.16 : 0.2);
    const chartColors = [
        palette.chart1,
        palette.chart2,
        palette.chart3,
        palette.chart4,
        palette.chart5,
    ];

    // 1. Archival matte paper / studio pressing sheet ground (zero neon blobs)
    const bgGrad = ctx.createLinearGradient(0, 0, 0, CARD_HEIGHT);
    bgGrad.addColorStop(0, palette.pageBg);
    bgGrad.addColorStop(0.5, palette.surface);
    bgGrad.addColorStop(1, palette.pageBg);
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, CARD_WIDTH, CARD_HEIGHT);

    // Subtle tonal header band
    ctx.fillStyle = withAlpha(palette.surfaceRaised, palette.isLight ? 0.45 : 0.28);
    ctx.fillRect(36, 36, CARD_WIDTH - 72, 378);

    // Outer archival registration frame
    ctx.strokeStyle = hairline;
    ctx.lineWidth = 1.25;
    ctx.strokeRect(36, 36, CARD_WIDTH - 72, CARD_HEIGHT - 72);

    const leftX = 68;
    const rightX = CARD_WIDTH - 68;
    const contentW = rightX - leftX;

    // 2. Band 1: Top Masthead + 2×2 Hairline Ledger (left) & Album Sleeve Triptych + Vinyl Disc (right)
    ctx.save();
    ctx.font = `600 13px ${MONO_FONT}`;
    ctx.fillStyle = palette.dim;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    let catalogLine = t('review.share.archiveLine');
    if (includeUsername && review.username) {
        catalogLine = `${catalogLine}  ·  @${String(review.username)}`;
    }
    ctx.fillText(truncateText(ctx, catalogLine, 540), leftX, 68);
    ctx.restore();

    drawHairline(ctx, leftX, 88, 616, 88, hairline, 1);

    // Big Display Period Headline
    const periodHeadline = review.period === 'month' && review.month
        ? `${review.year} · ${String(review.month).padStart(2, '0')}`
        : String(review.year);
    ctx.save();
    ctx.fillStyle = palette.text;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    fitFont(ctx, periodHeadline, 540, 82, 52, '800', SANS_FONT);
    ctx.fillText(periodHeadline, leftX, 174);

    const periodSub = review.period === 'month' && review.month
        ? t('review.subtitleMonth', { month: `${review.year}-${String(review.month).padStart(2, '0')}` })
        : t('review.subtitle', { year: String(review.year) });
    const metricTag = t(metric === 'listen_time' ? 'metric.listenTime' : 'metric.plays');
    ctx.font = `500 18px ${SANS_FONT}`;
    ctx.fillStyle = palette.muted;
    ctx.fillText(truncateText(ctx, `${periodSub} · ${metricTag}`, 540), leftX, 206);
    ctx.restore();

    // 2×2 Hairline-Divided Typographic Figure Grid (NO rounded SaaS boxes!)
    const totalListenSec = Number(review.total_listen_sec) || 0;
    const listenDisplay = Number(review.total_plays) > 0 && review.duration_quality === 'unknown'
        ? '—'
        : (totalListenSec >= 3600
            ? formatDuration(totalListenSec, t)
            : formatRecordedDuration(totalListenSec, t));
    const ledgerFigures = [
        { label: t('review.totalPlays'), value: formatNumber(review.total_plays) },
        { label: t('review.listenTime'), value: listenDisplay },
        { label: t('review.uniqueTracks'), value: formatNumber(review.unique_tracks) },
        {
            label: t('review.longestStreak'),
            value: t('review.streakDays', { count: formatNumber(review.longest_streak_days) }),
        },
    ];
    const gridX = leftX;
    const gridY = 232;
    const gridW = 548;
    const gridH = 160;
    const cellW = gridW / 2;
    const cellH = gridH / 2;

    drawHairline(ctx, gridX, gridY, gridX + gridW, gridY, hairline, 1);
    drawHairline(ctx, gridX, gridY + cellH, gridX + gridW, gridY + cellH, softHairline, 1);
    drawHairline(ctx, gridX + cellW, gridY + 8, gridX + cellW, gridY + gridH - 4, softHairline, 1);

    ledgerFigures.forEach((fig, idx) => {
        const col = idx % 2;
        const row = Math.floor(idx / 2);
        const cx = gridX + col * cellW + (col === 1 ? 22 : 0);
        const cy = gridY + row * cellH;
        const availW = cellW - (col === 1 ? 24 : 18);

        ctx.save();
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.font = `500 14px ${SANS_FONT}`;
        ctx.fillStyle = palette.dim;
        ctx.fillText(truncateText(ctx, fig.label, availW), cx, cy + 12);

        ctx.fillStyle = palette.text;
        ctx.textBaseline = 'alphabetic';
        fitFont(ctx, fig.value, availW, 34, 20, '700', SANS_FONT);
        ctx.fillText(truncateText(ctx, fig.value, availW), cx, cy + 68);
        ctx.restore();
    });

    // Right Column: Overlapping Top-3 Album Sleeve Triptych + Peeking Vinyl Disc
    const albumCovers = Array.isArray(covers?.albums) ? covers.albums : collectDomCovers('reviewTopAlbums');
    const artistCovers = Array.isArray(covers?.artists) ? covers.artists : collectDomCovers('reviewTopArtists');
    const topAlbums = review.top_albums || [];
    const topArtists = review.top_artists || [];
    const sleeveImg = (idx) => albumCovers[idx] || artistCovers[idx] || null;
    const sleeveTitle = (idx) => topAlbums[idx]?.name || topArtists[idx]?.name || '?';

    // #3 sleeve (back-left)
    drawSleeve(ctx, sleeveImg(2), 656, 134, 118, 8, sleeveTitle(2), palette.chart3, palette, {
        alpha: 0.72,
    });
    // #2 sleeve (mid-left)
    drawSleeve(ctx, sleeveImg(1), 686, 114, 142, 9, sleeveTitle(1), palette.chart2, palette, {
        shadow: true,
        alpha: 0.9,
    });
    // Peeking dark micro-grooved vinyl record disc to the right of #1 sleeve
    drawPeekingVinylDisc(ctx, 916, 192, 94, palette);
    // Hero #1 album sleeve (196×196)
    drawSleeve(ctx, sleeveImg(0), 720, 94, 196, 10, sleeveTitle(0), palette.chart1, palette, {
        shadow: true,
        alpha: 1,
    });

    // #1 Pressing / Artist Caption beneath triptych
    const hasHeroAlbum = topAlbums.length > 0;
    const heroAlbum = topAlbums[0] || topArtists[0];
    const heroEyebrow = hasHeroAlbum
        ? t('review.share.no1Pressing')
        : t('review.share.no1Artist');
    ctx.save();
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.font = `600 11.5px ${MONO_FONT}`;
    ctx.fillStyle = palette.accent;
    ctx.fillText(truncateText(ctx, heroEyebrow, 340), 660, 314);
    ctx.font = `700 19px ${SANS_FONT}`;
    ctx.fillStyle = palette.text;
    ctx.fillText(truncateText(ctx, heroAlbum?.name || '—', 350), 660, 336);
    if (heroAlbum?.artist) {
        ctx.font = `500 15px ${SANS_FONT}`;
        ctx.fillStyle = palette.muted;
        ctx.fillText(truncateText(ctx, heroAlbum.artist, 350), 660, 364);
    }
    ctx.restore();

    // 3. Band 2: Gatefold Tracklist (SIDE A · TOP ARTISTS | SIDE B · TOP TRACKS)
    const gateY = 432;
    const gateH = 480;
    const midX = CARD_WIDTH / 2;
    const sideW = contentW / 2;

    ctx.save();
    ctx.fillStyle = palette.surface;
    ctx.fillRect(leftX, gateY, contentW, gateH);
    ctx.strokeStyle = hairline;
    ctx.lineWidth = 1.25;
    ctx.strokeRect(leftX, gateY, contentW, gateH);

    // Center fold vertical hairline & header horizontal hairline
    drawHairline(ctx, midX, gateY, midX, gateY + gateH, hairline, 1);
    drawHairline(ctx, leftX, gateY + 52, rightX, gateY + 52, hairline, 1);

    const trackCovers = Array.isArray(covers?.tracks) ? covers.tracks : collectDomCovers('reviewTopTracks');
    const sides = [
        {
            x: leftX,
            heading: t('review.share.sideA'),
            dotColor: palette.chart1,
            items: (review.top_artists || []).slice(0, 5),
            covers: artistCovers,
            isArtist: true,
        },
        {
            x: midX,
            heading: t('review.share.sideB'),
            dotColor: palette.chart5,
            items: (review.top_tracks || []).slice(0, 5),
            covers: trackCovers,
            isArtist: false,
        },
    ];

    sides.forEach((side) => {
        // Side header
        ctx.beginPath();
        ctx.arc(side.x + 26, gateY + 26, 4.5, 0, Math.PI * 2);
        ctx.fillStyle = side.dotColor;
        ctx.fill();

        ctx.fillStyle = palette.muted;
        ctx.font = `700 13px ${MONO_FONT}`;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(truncateText(ctx, side.heading, sideW - 56), side.x + 40, gateY + 26);

        const maxMetric = Math.max(
            1,
            ...side.items.map((it) => (metric === 'listen_time' ? Number(it.total_listen_sec) || 0 : Number(it.count) || 0)),
        );

        const rowStartY = gateY + 58;
        const rowH = 83;
        side.items.forEach((item, idx) => {
            const ry = rowStartY + idx * rowH;
            if (idx > 0) {
                drawHairline(ctx, side.x + 20, ry, side.x + sideW - 20, ry, softHairline, 1);
            }

            // Monospace Rank
            ctx.font = `700 15px ${MONO_FONT}`;
            ctx.fillStyle = idx === 0 ? side.dotColor : palette.dim;
            ctx.textAlign = 'right';
            ctx.textBaseline = 'middle';
            ctx.fillText(String(idx + 1).padStart(2, '0'), side.x + 40, ry + 38);

            // 46×46 Sleeve Thumb
            drawSleeve(
                ctx,
                side.covers[idx] || null,
                side.x + 54,
                ry + 16,
                46,
                6,
                item.name,
                chartColors[idx % chartColors.length],
                palette,
            );

            // Right-aligned tabular stat
            const statText = metric === 'listen_time' && item.total_listen_sec != null
                ? formatDuration(item.total_listen_sec, t)
                : t('unit.plays', { count: formatNumber(item.count) });
            const maxStatCap = 148;
            fitFont(ctx, statText, maxStatCap, 14, 11.5, '600', SANS_FONT);
            ctx.fillStyle = idx === 0 ? palette.text : palette.muted;
            ctx.textAlign = 'right';
            ctx.textBaseline = 'middle';
            const statW = Math.min(152, Math.ceil(ctx.measureText(statText).width) + 8);
            ctx.fillText(truncateText(ctx, statText, maxStatCap), side.x + sideW - 22, ry + 34);

            // Title & Cross-Dimensional Subtitle
            const textX = side.x + 114;
            const textMaxW = sideW - 114 - statW - 22;
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            ctx.font = `${idx === 0 ? '700' : '600'} 17.5px ${SANS_FONT}`;
            ctx.fillStyle = palette.text;
            ctx.fillText(truncateText(ctx, item.name || '-', textMaxW), textX, ry + 27);

            const subParts = [];
            if (side.isArtist) {
                if (Number(item.unique_tracks) > 0) {
                    subParts.push(t('review.tracksCount', { count: formatNumber(item.unique_tracks) }));
                }
                if (item.total_listen_sec != null) {
                    subParts.push(
                        metric === 'listen_time'
                            ? t('unit.plays', { count: formatNumber(item.count) })
                            : formatDuration(item.total_listen_sec, t),
                    );
                }
            } else if (item.artist) {
                subParts.push(String(item.artist));
            }
            const subLine = subParts.join(' · ');
            if (subLine) {
                ctx.font = `500 13.5px ${SANS_FONT}`;
                ctx.fillStyle = palette.dim;
                ctx.fillText(truncateText(ctx, subLine, textMaxW), textX, ry + 50);
            }

            // Razor-thin 2px hairline proportion rule
            const itemVal = metric === 'listen_time' ? Number(item.total_listen_sec) || 0 : Number(item.count) || 0;
            const ratio = Math.max(0.03, Math.min(1, itemVal / maxMetric));
            const ruleW = sideW - 136;
            ctx.fillStyle = softHairline;
            ctx.fillRect(textX, ry + 67, ruleW, 2);
            ctx.fillStyle = side.dotColor;
            ctx.fillRect(textX, ry + 67, Math.round(ruleW * ratio), 2);
        });
    });
    ctx.restore();

    // 4. Band 3: 7×24 Circadian Listening Matrix (62% left) + Listening Signature Spec Column (38% right)
    const band3Y = 934;
    const band3H = 292;
    const splitX = leftX + Math.round(contentW * 0.61);

    ctx.save();
    ctx.fillStyle = palette.surface;
    ctx.fillRect(leftX, band3Y, contentW, band3H);
    ctx.strokeStyle = hairline;
    ctx.lineWidth = 1.25;
    ctx.strokeRect(leftX, band3Y, contentW, band3H);

    drawHairline(ctx, splitX, band3Y, splitX, band3Y + band3H, hairline, 1);
    drawHairline(ctx, leftX, band3Y + 48, rightX, band3Y + 48, hairline, 1);

    // Left panel: 7×24 Circadian Listening Matrix
    const matrixGrid = buildCircadianGrid(review, metric);
    let peakVal = 0;
    let peakW = 0;
    let peakH = 0;
    for (let w = 0; w < 7; w += 1) {
        for (let h = 0; h < 24; h += 1) {
            if (matrixGrid[w][h] > peakVal) {
                peakVal = matrixGrid[w][h];
                peakW = w;
                peakH = h;
            }
        }
    }

    ctx.fillStyle = palette.muted;
    ctx.font = `700 12.5px ${MONO_FONT}`;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(truncateText(ctx, t('review.share.rhythmTitle'), 280), leftX + 22, band3Y + 24);

    if (peakVal > 0) {
        const sigPeak = review.signature?.peak_window;
        const pw = sigPeak?.weekday != null ? Number(sigPeak.weekday) : peakW;
        const ph = sigPeak?.hour != null ? Number(sigPeak.hour) : peakH;
        const peakText = t('review.share.peakSlot', {
            weekday: t(`weekday.${WEEKDAY_KEYS[pw] || 'mon'}`),
            hour: String(ph).padStart(2, '0'),
        });
        ctx.fillStyle = palette.accent;
        ctx.font = `600 12.5px ${MONO_FONT}`;
        ctx.textAlign = 'right';
        ctx.fillText(truncateText(ctx, peakText, 240), splitX - 20, band3Y + 24);
    }

    const matLeft = leftX + 64;
    const matTop = band3Y + 68;
    const matW = splitX - matLeft - 22;
    const matH = 176;
    const gap = 3;
    const tileW = (matW - gap * 23) / 24;
    const tileH = (matH - gap * 6) / 7;
    const maxHeat = Math.max(1, peakVal);

    for (let w = 0; w < 7; w += 1) {
        const ty = matTop + w * (tileH + gap);
        ctx.fillStyle = palette.dim;
        ctx.font = `500 11.5px ${MONO_FONT}`;
        ctx.textAlign = 'right';
        ctx.textBaseline = 'middle';
        ctx.fillText(
            truncateText(ctx, t(`weekday.${WEEKDAY_KEYS[w]}`), 42),
            matLeft - 10,
            ty + tileH / 2,
        );

        for (let h = 0; h < 24; h += 1) {
            const tx = matLeft + h * (tileW + gap);
            const val = matrixGrid[w][h];
            const ratio = val > 0 ? Math.min(1, val / maxHeat) : 0;
            drawRoundedRectPath(ctx, tx, ty, tileW, tileH, 3);
            if (ratio === 0) {
                ctx.fillStyle = withAlpha(palette.border, palette.isLight ? 0.14 : 0.16);
            } else if (ratio < 0.28) {
                ctx.fillStyle = withAlpha(palette.chart1, 0.26);
            } else if (ratio < 0.56) {
                ctx.fillStyle = withAlpha(palette.chart1, 0.54);
            } else if (ratio < 0.84) {
                ctx.fillStyle = withAlpha(palette.chart1, 0.82);
            } else {
                ctx.fillStyle = palette.chart2;
            }
            ctx.fill();
        }
    }

    // Hour axis ticks below matrix
    [0, 6, 12, 18, 23].forEach((hour) => {
        const tx = matLeft + hour * (tileW + gap) + tileW / 2;
        ctx.fillStyle = palette.dim;
        ctx.font = `500 11.5px ${MONO_FONT}`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'top';
        ctx.fillText(String(hour).padStart(2, '0'), tx, matTop + matH + 10);
    });

    // Right panel: Listening Signature Spec Column
    const sigX = splitX + 24;
    const sigW = rightX - sigX - 22;
    ctx.fillStyle = palette.muted;
    ctx.font = `700 12.5px ${MONO_FONT}`;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(truncateText(ctx, t('review.share.signatureTitle'), sigW), sigX, band3Y + 24);

    const sig = review.signature || {};
    const top5Share = sig.top5_artist_share_pct != null ? Number(sig.top5_artist_share_pct) : Number.NaN;
    const albumRuns = Number(sig.album_session_runs);
    const completionPct = sig.completion_rate_pct != null ? Number(sig.completion_rate_pct) : Number.NaN;
    const directPct = sig.direct_play_pct != null ? Number(sig.direct_play_pct) : Number.NaN;

    const isMonthly = review.period === 'month';
    let peakRowLabel = t('review.share.crownedMonth');
    let peakRowValue = '—';
    if (isMonthly) {
        peakRowLabel = t('review.share.peakDay');
        const dailyRows = Array.isArray(review.daily) ? review.daily : [];
        const bestDay = dailyRows.reduce((best, row) => {
            const val = metric === 'listen_time'
                ? (Number(row.total_listen_sec) || 0)
                : (Number(row.count) || 0);
            const bestVal = best
                ? (metric === 'listen_time'
                    ? (Number(best.total_listen_sec) || 0)
                    : (Number(best.count) || 0))
                : 0;
            return val > bestVal ? row : best;
        }, null);
        peakRowValue = bestDay?.date || '—';
    } else {
        const leaders = Array.isArray(review.monthly_leaders) ? review.monthly_leaders : [];
        const crownedLeader = leaders.find((l) => l.month === review.biggest_month) || leaders[0];
        peakRowValue = crownedLeader
            ? `${crownedLeader.month} · ${crownedLeader.artist}`
            : (review.biggest_month || '—');
    }

    const sigRows = [
        {
            label: t('review.signature.top5Share'),
            value: Number.isFinite(top5Share) ? `${top5Share.toFixed(1)}%` : '—',
            barPct: Number.isFinite(top5Share) ? top5Share : null,
        },
        {
            label: t('review.signature.albumImmersion'),
            value: Number.isFinite(albumRuns) && review.signature
                ? t('review.share.albumRunsShort', { count: formatNumber(albumRuns) })
                : `${formatNumber(review.active_days)} ${t('review.activeDays')}`,
        },
        {
            label: Number.isFinite(completionPct) ? t('review.signature.completionRate') : t('label.directPlay'),
            value: Number.isFinite(completionPct)
                ? `${completionPct.toFixed(1)}%`
                : (Number.isFinite(directPct) ? `${directPct.toFixed(1)}%` : '—'),
        },
        {
            label: peakRowLabel,
            value: peakRowValue,
        },
    ];

    const sigStartY = band3Y + 56;
    const sigRowH = 57;
    sigRows.forEach((row, idx) => {
        const sy = sigStartY + idx * sigRowH;
        if (idx > 0) {
            drawHairline(ctx, sigX, sy, sigX + sigW, sy, softHairline, 1);
        }
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.font = `500 12px ${SANS_FONT}`;
        ctx.fillStyle = palette.dim;
        ctx.fillText(truncateText(ctx, row.label, sigW), sigX, sy + 7);

        ctx.font = `700 16.5px ${SANS_FONT}`;
        ctx.fillStyle = palette.text;
        ctx.fillText(truncateText(ctx, row.value, sigW), sigX, sy + 26);

        if (row.barPct != null) {
            const by = sy + 49;
            ctx.fillStyle = softHairline;
            ctx.fillRect(sigX, by, sigW, 3);
            ctx.fillStyle = palette.accent;
            ctx.fillRect(sigX, by, Math.round(sigW * Math.max(0, Math.min(1, row.barPct / 100))), 3);
        }
    });
    ctx.restore();

    // 5. Band 4: Archival Colophon Footer & Gold Vinyl Supporter Seal
    const footerY = 1254;
    drawHairline(ctx, leftX, footerY - 10, rightX, footerY - 10, hairline, 1);

    ctx.save();
    drawMiniVinyl(ctx, leftX + 16, footerY + 20, 14, palette.accent, palette.pageBg);
    ctx.fillStyle = palette.text;
    ctx.font = `700 19px ${SANS_FONT}`;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText('Navidrome Stat', leftX + 40, footerY + 12);

    ctx.fillStyle = palette.dim;
    ctx.font = `500 13.5px ${SANS_FONT}`;
    ctx.fillText(truncateText(ctx, t('review.share.colophon'), 420), leftX + 40, footerY + 33);

    const supporterActive = Boolean(supporter?.active) && supporter?.show_in_header !== false;
    if (supporterActive) {
        const tierBadge = t(
            supporter.tier === 'patron' ? 'supporter.badge.patron' : 'supporter.badge.personal',
        );
        const sealText = supporter.tier === 'patron'
            ? `${t('review.supporter.eyebrow')} · ${tierBadge}`
            : t('review.supporter.eyebrow');
        fitFont(ctx, sealText, 396, 12.5, 10.5, '700', MONO_FONT);
        const pillW = Math.min(440, Math.ceil(ctx.measureText(sealText).width) + 52);
        const pillX = rightX - pillW;
        const pillY = footerY + 4;
        const pillH = 34;
        drawRoundedRectPath(ctx, pillX, pillY, pillW, pillH, 6);
        ctx.fillStyle = withAlpha(palette.supMain, palette.isLight ? 0.1 : 0.14);
        ctx.fill();
        ctx.strokeStyle = withAlpha(palette.supHi, 0.5);
        ctx.lineWidth = 1.25;
        ctx.stroke();

        drawMiniVinyl(ctx, pillX + 19, pillY + pillH / 2, 8.5, palette.supMain, palette.surface);
        ctx.fillStyle = palette.supInk;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(truncateText(ctx, sealText, pillW - 42), pillX + 35, pillY + pillH / 2 + 0.5);
    }
    ctx.restore();
}
