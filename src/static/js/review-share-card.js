/**
 * Offline HTML5 Canvas renderer for the 1080×1350 Listening Review share poster.
 *
 * Strictly privacy-safe by default: username, server ID, timezone, and host URL
 * are never drawn unless `includeUsername` is explicitly enabled (and even then
 * only the username is shown — never server/host/timezone).
 */

const CARD_WIDTH = 1080;
const CARD_HEIGHT = 1350;
const SANS_FONT = 'ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif';
const MONO_FONT = '"SF Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace';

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
    for (let size = startPx; size >= minPx; size -= 2) {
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

function drawVinylMotif(ctx, cx, cy, palette) {
    ctx.save();
    for (let r = 92; r <= 310; r += 16) {
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.strokeStyle = withAlpha(palette.accent, palette.isLight ? 0.08 : 0.11);
        ctx.lineWidth = 1.25;
        ctx.stroke();
    }
    // Inner pressed label
    ctx.beginPath();
    ctx.arc(cx, cy, 74, 0, Math.PI * 2);
    ctx.fillStyle = withAlpha(palette.accent, palette.isLight ? 0.12 : 0.16);
    ctx.fill();
    ctx.strokeStyle = withAlpha(palette.accent, 0.35);
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(cx, cy, 16, 0, Math.PI * 2);
    ctx.fillStyle = palette.pageBg;
    ctx.fill();
    ctx.restore();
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

function drawThumb(ctx, img, x, y, size, fallbackText, accentColor, palette) {
    ctx.save();
    drawRoundedRectPath(ctx, x, y, size, size, 10);
    ctx.fillStyle = palette.fieldBg;
    ctx.fill();
    let drewImage = false;
    if (img) {
        try {
            ctx.save();
            drawRoundedRectPath(ctx, x, y, size, size, 10);
            ctx.clip();
            ctx.drawImage(img, x, y, size, size);
            ctx.restore();
            drewImage = true;
        } catch (_err) {
            drewImage = false;
        }
    }
    if (!drewImage) {
        drawRoundedRectPath(ctx, x, y, size, size, 10);
        ctx.fillStyle = withAlpha(accentColor, palette.isLight ? 0.14 : 0.22);
        ctx.fill();
        ctx.strokeStyle = withAlpha(accentColor, 0.36);
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.fillStyle = accentColor;
        ctx.font = `700 22px ${SANS_FONT}`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        const initial = String(fallbackText || '?').trim().charAt(0).toUpperCase() || '?';
        ctx.fillText(initial, x + size / 2, y + size / 2 + 1);
    }
    ctx.restore();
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
    const chartColors = [
        palette.chart1,
        palette.chart2,
        palette.chart3,
        palette.chart4,
        palette.chart5,
    ];

    // 1. Background gradient + atmospheric radial accents
    const bgGrad = ctx.createLinearGradient(0, 0, CARD_WIDTH, CARD_HEIGHT);
    bgGrad.addColorStop(0, palette.pageBg);
    bgGrad.addColorStop(0.55, palette.surface);
    bgGrad.addColorStop(1, palette.pageBg);
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, CARD_WIDTH, CARD_HEIGHT);

    const glowTop = ctx.createRadialGradient(140, 80, 20, 140, 80, 560);
    glowTop.addColorStop(0, withAlpha(palette.accent, palette.isLight ? 0.14 : 0.2));
    glowTop.addColorStop(1, withAlpha(palette.accent, 0));
    ctx.fillStyle = glowTop;
    ctx.fillRect(0, 0, CARD_WIDTH, CARD_HEIGHT);

    const glowBottom = ctx.createRadialGradient(920, 1220, 20, 920, 1220, 520);
    glowBottom.addColorStop(0, withAlpha(palette.chart2, palette.isLight ? 0.1 : 0.15));
    glowBottom.addColorStop(1, withAlpha(palette.chart2, 0));
    ctx.fillStyle = glowBottom;
    ctx.fillRect(0, 0, CARD_WIDTH, CARD_HEIGHT);

    // Subtle concentric vinyl groove motif in top-right
    drawVinylMotif(ctx, 955, 145, palette);

    // Outer architectural frame
    drawRoundedRectPath(ctx, 28, 28, CARD_WIDTH - 56, CARD_HEIGHT - 56, 28);
    ctx.strokeStyle = withAlpha(palette.border, palette.isLight ? 0.28 : 0.35);
    ctx.lineWidth = 1.5;
    ctx.stroke();

    // 2. Editorial Header
    const leftX = 64;
    const contentW = CARD_WIDTH - 128;

    // Eyebrow badge
    ctx.save();
    ctx.font = `700 16px ${MONO_FONT}`;
    const eyebrowText = t('review.share.eyebrow').toUpperCase();
    const eyebrowW = Math.min(480, ctx.measureText(eyebrowText).width + 36);
    drawRoundedRectPath(ctx, leftX, 68, eyebrowW, 36, 18);
    ctx.fillStyle = withAlpha(palette.accent, palette.isLight ? 0.12 : 0.18);
    ctx.fill();
    ctx.strokeStyle = withAlpha(palette.accent, 0.35);
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillStyle = palette.isLight ? palette.accentStrong : palette.accent;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(truncateText(ctx, eyebrowText, eyebrowW - 28), leftX + 18, 87);

    // Optional opt-in username pill (strictly omitted by default!)
    if (includeUsername && review.username) {
        const userLabel = `@${String(review.username)}`;
        ctx.font = `600 16px ${SANS_FONT}`;
        const userW = Math.min(320, ctx.measureText(userLabel).width + 30);
        const userX = leftX + eyebrowW + 14;
        drawRoundedRectPath(ctx, userX, 68, userW, 36, 18);
        ctx.fillStyle = palette.surfaceRaised;
        ctx.fill();
        ctx.strokeStyle = withAlpha(palette.border, 0.35);
        ctx.stroke();
        ctx.fillStyle = palette.muted;
        ctx.fillText(truncateText(ctx, userLabel, userW - 24), userX + 15, 87);
    }
    ctx.restore();

    // Big Display Period Headline
    const periodHeadline = review.period === 'month' && review.month
        ? `${review.year} · ${String(review.month).padStart(2, '0')}`
        : String(review.year);
    ctx.save();
    ctx.fillStyle = palette.text;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    fitFont(ctx, periodHeadline, contentW - 220, 84, 54, '800', SANS_FONT);
    ctx.fillText(periodHeadline, leftX, 188);

    const periodSub = review.period === 'month' && review.month
        ? t('review.subtitleMonth', { month: `${review.year}-${String(review.month).padStart(2, '0')}` })
        : t('review.subtitle', { year: String(review.year) });
    const metricTag = t(metric === 'listen_time' ? 'metric.listenTime' : 'metric.plays');
    ctx.font = `500 22px ${SANS_FONT}`;
    ctx.fillStyle = palette.muted;
    ctx.fillText(truncateText(ctx, `${periodSub} · ${metricTag}`, contentW - 180), leftX, 224);
    ctx.restore();

    // 3. 4 KPI Cards
    const listenDisplay = Number(review.total_plays) > 0 && review.duration_quality === 'unknown'
        ? '—'
        : formatRecordedDuration(Number(review.total_listen_sec) || 0, t);
    const kpis = [
        {
            label: t('review.totalPlays'),
            value: formatNumber(review.total_plays),
            color: palette.chart1,
        },
        {
            label: t('review.listenTime'),
            value: listenDisplay,
            color: palette.chart3,
        },
        {
            label: t('review.uniqueTracks'),
            value: formatNumber(review.unique_tracks),
            color: palette.chart2,
        },
        {
            label: t('review.longestStreak'),
            value: t('review.streakDays', { count: formatNumber(review.longest_streak_days) }),
            color: palette.chart4,
        },
    ];
    const kpiGap = 18;
    const kpiW = (contentW - kpiGap * 3) / 4;
    const kpiY = 258;
    const kpiH = 144;

    kpis.forEach((kpi, index) => {
        const x = leftX + index * (kpiW + kpiGap);
        ctx.save();
        drawRoundedRectPath(ctx, x, kpiY, kpiW, kpiH, 18);
        ctx.fillStyle = palette.surface;
        ctx.fill();
        ctx.strokeStyle = withAlpha(palette.border, palette.isLight ? 0.25 : 0.3);
        ctx.lineWidth = 1.25;
        ctx.stroke();

        // Top color bar accent
        drawRoundedRectPath(ctx, x + 18, kpiY + 14, 34, 4, 2);
        ctx.fillStyle = kpi.color;
        ctx.fill();

        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.font = `600 14px ${SANS_FONT}`;
        ctx.fillStyle = palette.dim;
        ctx.fillText(truncateText(ctx, kpi.label.toUpperCase(), kpiW - 36), x + 18, kpiY + 30);

        ctx.fillStyle = palette.text;
        ctx.textBaseline = 'alphabetic';
        fitFont(ctx, kpi.value, kpiW - 36, 36, 20, '700', SANS_FONT);
        ctx.fillText(truncateText(ctx, kpi.value, kpiW - 36), x + 18, kpiY + 114);
        ctx.restore();
    });

    // 4. Two Side-by-Side Columns: Top Artists & Top Tracks
    const colGap = 24;
    const colW = (contentW - colGap) / 2;
    const colY = 430;
    const colH = 510;

    const artistCovers = collectDomCovers('reviewTopArtists');
    const trackCovers = collectDomCovers('reviewTopTracks');

    const columns = [
        {
            x: leftX,
            title: t('review.topArtists'),
            dotColor: palette.chart1,
            items: (review.top_artists || []).slice(0, 5),
            covers: artistCovers,
            showArtistSub: false,
        },
        {
            x: leftX + colW + colGap,
            title: t('review.topTracks'),
            dotColor: palette.chart5,
            items: (review.top_tracks || []).slice(0, 5),
            covers: trackCovers,
            showArtistSub: true,
        },
    ];

    columns.forEach((col) => {
        ctx.save();
        drawRoundedRectPath(ctx, col.x, colY, colW, colH, 20);
        ctx.fillStyle = palette.surface;
        ctx.fill();
        ctx.strokeStyle = withAlpha(palette.border, palette.isLight ? 0.25 : 0.3);
        ctx.lineWidth = 1.25;
        ctx.stroke();

        // Column heading
        ctx.beginPath();
        ctx.arc(col.x + 28, colY + 36, 5.5, 0, Math.PI * 2);
        ctx.fillStyle = col.dotColor;
        ctx.fill();

        ctx.fillStyle = palette.text;
        ctx.font = `700 22px ${SANS_FONT}`;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(truncateText(ctx, col.title, colW - 60), col.x + 44, colY + 36);

        // Horizontal divider
        ctx.beginPath();
        ctx.moveTo(col.x + 22, colY + 64);
        ctx.lineTo(col.x + colW - 22, colY + 64);
        ctx.strokeStyle = withAlpha(palette.border, 0.22);
        ctx.lineWidth = 1;
        ctx.stroke();

        // Rows (up to 5)
        const rowStartY = colY + 78;
        const rowH = 82;
        col.items.forEach((item, idx) => {
            const ry = rowStartY + idx * rowH;
            const thumbSize = 48;

            // Rank
            ctx.font = `700 17px ${MONO_FONT}`;
            ctx.fillStyle = idx === 0 ? col.dotColor : palette.dim;
            ctx.textAlign = 'right';
            ctx.textBaseline = 'middle';
            ctx.fillText(String(idx + 1).padStart(2, '0'), col.x + 44, ry + 34);

            // Cover or Initial Badge
            drawThumb(
                ctx,
                col.covers[idx] || null,
                col.x + 58,
                ry + 10,
                thumbSize,
                item.name,
                chartColors[idx % chartColors.length],
                palette,
            );

            // Right-side metric value
            const statText = metric === 'listen_time' && item.total_listen_sec != null
                ? formatDuration(item.total_listen_sec, t)
                : t('unit.plays', { count: formatNumber(item.count) });
            ctx.font = `600 15px ${MONO_FONT}`;
            ctx.fillStyle = palette.muted;
            ctx.textAlign = 'right';
            ctx.textBaseline = 'middle';
            const statW = Math.min(116, ctx.measureText(statText).width + 8);
            ctx.fillText(truncateText(ctx, statText, 114), col.x + colW - 22, ry + 34);

            // Text copy area
            const textX = col.x + 120;
            const textMaxW = colW - 120 - statW - 28;
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            ctx.font = `600 19px ${SANS_FONT}`;
            ctx.fillStyle = palette.text;
            const nameY = col.showArtistSub && item.artist ? ry + 23 : ry + 24;
            ctx.fillText(truncateText(ctx, item.name || '-', textMaxW), textX, nameY);

            ctx.font = `500 15px ${SANS_FONT}`;
            ctx.fillStyle = palette.dim;
            const subLine = col.showArtistSub && item.artist
                ? String(item.artist)
                : (item.total_listen_sec != null
                    ? (metric === 'listen_time'
                        ? t('unit.plays', { count: formatNumber(item.count) })
                        : formatDuration(item.total_listen_sec, t))
                    : '');
            if (subLine) {
                ctx.fillText(truncateText(ctx, subLine, textMaxW), textX, ry + 48);
            }
        });
        ctx.restore();
    });

    // 5. 24-Hour Listening Rhythm Mini Bar Chart
    const rhythmY = 966;
    const rhythmH = 228;
    ctx.save();
    drawRoundedRectPath(ctx, leftX, rhythmY, contentW, rhythmH, 20);
    ctx.fillStyle = palette.surface;
    ctx.fill();
    ctx.strokeStyle = withAlpha(palette.border, palette.isLight ? 0.25 : 0.3);
    ctx.lineWidth = 1.25;
    ctx.stroke();

    const hourlyBuckets = Array.from({ length: 24 }, (_, hour) => {
        const entry = (review.hourly || []).find((item) => Number(item.hour) === hour);
        const val = entry
            ? (metric === 'listen_time' ? Number(entry.total_listen_sec) || 0 : Number(entry.count) || 0)
            : 0;
        return { hour, value: val };
    });
    const peakBucket = hourlyBuckets.reduce(
        (best, bucket) => (bucket.value > best.value ? bucket : best),
        hourlyBuckets[0],
    );
    const maxHourValue = Math.max(1, peakBucket.value);

    ctx.fillStyle = palette.text;
    ctx.font = `700 20px ${SANS_FONT}`;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(t('review.hourly'), leftX + 26, rhythmY + 34);

    if (peakBucket.value > 0) {
        ctx.fillStyle = palette.accent;
        ctx.font = `600 16px ${MONO_FONT}`;
        ctx.textAlign = 'right';
        ctx.fillText(
            t('review.share.peakHour', { hour: String(peakBucket.hour).padStart(2, '0') }),
            leftX + contentW - 26,
            rhythmY + 34,
        );
    }

    const chartLeft = leftX + 28;
    const chartWidth = contentW - 56;
    const chartTop = rhythmY + 64;
    const chartHeight = 114;
    const chartBottom = chartTop + chartHeight;
    const slotW = chartWidth / 24;
    const barW = Math.max(12, slotW - 10);

    // Subtle baseline
    ctx.beginPath();
    ctx.moveTo(chartLeft, chartBottom);
    ctx.lineTo(chartLeft + chartWidth, chartBottom);
    ctx.strokeStyle = withAlpha(palette.border, 0.28);
    ctx.lineWidth = 1;
    ctx.stroke();

    hourlyBuckets.forEach((bucket, index) => {
        const bx = chartLeft + index * slotW + (slotW - barW) / 2;
        const bh = bucket.value > 0 ? Math.max(6, Math.round((bucket.value / maxHourValue) * chartHeight)) : 3;
        const by = chartBottom - bh;
        const isPeak = bucket.hour === peakBucket.hour && bucket.value > 0;

        drawRoundedRectPath(ctx, bx, by, barW, bh, 5);
        if (bucket.value === 0) {
            ctx.fillStyle = withAlpha(palette.border, 0.22);
        } else if (isPeak) {
            ctx.fillStyle = palette.accentStrong;
        } else {
            const barGrad = ctx.createLinearGradient(bx, by, bx, chartBottom);
            barGrad.addColorStop(0, palette.chart1);
            barGrad.addColorStop(1, withAlpha(palette.chart2, 0.72));
            ctx.fillStyle = barGrad;
        }
        ctx.fill();

        if (bucket.hour % 6 === 0 || bucket.hour === 23) {
            ctx.fillStyle = palette.dim;
            ctx.font = `500 14px ${MONO_FONT}`;
            ctx.textAlign = 'center';
            ctx.textBaseline = 'top';
            ctx.fillText(String(bucket.hour).padStart(2, '0'), bx + barW / 2, chartBottom + 10);
        }
    });
    ctx.restore();

    // 6. Footer Colophon & Gold Vinyl Supporter Seal
    const footerY = 1244;
    ctx.save();
    drawMiniVinyl(ctx, leftX + 18, footerY + 18, 16, palette.accent, palette.pageBg);
    ctx.fillStyle = palette.text;
    ctx.font = `700 22px ${SANS_FONT}`;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText('Navidrome Stat', leftX + 46, footerY + 11);

    ctx.fillStyle = palette.dim;
    ctx.font = `500 15px ${SANS_FONT}`;
    ctx.fillText(truncateText(ctx, t('review.share.colophon'), 420), leftX + 46, footerY + 35);

    const supporterActive = Boolean(supporter?.active) && supporter?.show_in_header !== false;
    if (supporterActive) {
        const tierLabel = t(
            supporter.tier === 'patron' ? 'supporter.tier.patron' : 'supporter.tier.personal',
        );
        const sealText = `${t('review.supporter.eyebrow')} · ${tierLabel}`;
        ctx.font = `700 14px ${MONO_FONT}`;
        const pillW = Math.min(460, ctx.measureText(sealText).width + 58);
        const pillX = leftX + contentW - pillW;
        const pillY = footerY;
        const pillH = 40;
        drawRoundedRectPath(ctx, pillX, pillY, pillW, pillH, 20);
        ctx.fillStyle = withAlpha(palette.supMain, palette.isLight ? 0.12 : 0.18);
        ctx.fill();
        ctx.strokeStyle = withAlpha(palette.supHi, 0.55);
        ctx.lineWidth = 1.5;
        ctx.stroke();

        drawMiniVinyl(ctx, pillX + 22, pillY + pillH / 2, 10, palette.supMain, '#111620');
        ctx.fillStyle = palette.supInk;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(truncateText(ctx, sealText, pillW - 48), pillX + 39, pillY + pillH / 2 + 1);
    }
    ctx.restore();
}
