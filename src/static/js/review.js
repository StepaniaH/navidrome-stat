import { apiFetch, isAbortError } from './http.js';
import { createLoginController } from './auth.js';
import { UNAUTHORIZED_EVENT } from './http.js';
import { readPreference } from './prefs.js';
import { createI18n } from '../localization.js';
import { ensureLocaleLoaded, loadPageMessages } from './i18n/index.js';
import { colorWithAlpha, createThemeTokens } from './charts.js';
import { albumCoverUrl, coverArtUrl, entityDetailUrl, formatDuration, formatRecordedDuration } from './format.js';
import { createListbox } from './listbox.js';
import { THEME_CHANGE_EVENT } from '../theme-bootstrap.js';
import { SUPPORTER_SYNC_STORAGE_KEY, fetchAppInfo } from './app-info.js';
import { renderReviewShareCard, shareCardFilename } from './review-share-card.js';

const initialLocale = readPreference('navidrome-language', 'en');
const i18n = createI18n({
    messages: await loadPageMessages(initialLocale, 'dashboard', 'review'),
    fallbackLocale: 'en',
    initialLocale,
});
const t = (key, values) => i18n.t(key, values);
const num = (value) => i18n.formatNumber(value);

const WEEKDAY_KEYS = Object.freeze(['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']);
const HOUR_LABELS = Object.freeze(Array.from({ length: 24 }, (_, h) => String(h).padStart(2, '0')));

let browserTimezone = null;
try {
    browserTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone || null;
} catch (_error) {
    browserTimezone = null;
}
function resolveArtistMode() {
    const requested = new URLSearchParams(window.location.search).get('artist_mode');
    const mode = requested ?? readPreference('navidrome-artist-mode', 'combined');
    return mode === 'separate' ? 'separate' : 'combined';
}

function resolveTimezone() {
    const requested = new URLSearchParams(window.location.search).get('timezone');
    if (requested) return requested === 'browser' ? (browserTimezone || 'UTC') : requested;
    const saved = readPreference('navidrome-timezone', 'browser');
    if (saved === 'browser' || saved === 'UTC') return saved === 'browser' ? (browserTimezone || 'UTC') : saved;
    return saved || 'UTC';
}

const REVIEW_YEAR_MIN = 1970;
const REVIEW_YEAR_MAX = 2075;

function currentLocalCalendar(timezoneName = resolveTimezone()) {
    try {
        const parts = new Intl.DateTimeFormat('en-CA', {
            timeZone: timezoneName,
            year: 'numeric',
            month: '2-digit',
        }).formatToParts(new Date());
        const year = Number(parts.find((part) => part.type === 'year')?.value);
        const month = Number(parts.find((part) => part.type === 'month')?.value);
        if (Number.isInteger(year) && Number.isInteger(month)) {
            return {
                year: Math.min(REVIEW_YEAR_MAX, Math.max(REVIEW_YEAR_MIN, year)),
                month: Math.min(12, Math.max(1, month)),
            };
        }
    } catch (_error) {
        // Fallback to device clock if timezone string is unsupported.
    }
    const now = new Date();
    return {
        year: Math.min(REVIEW_YEAR_MAX, Math.max(REVIEW_YEAR_MIN, now.getFullYear())),
        month: now.getMonth() + 1,
    };
}

function requestedReviewYear() {
    const raw = new URLSearchParams(window.location.search).get('year');
    if (raw === null || raw === '') return null;
    const requested = Number(raw);
    return Number.isInteger(requested) && requested >= REVIEW_YEAR_MIN && requested <= REVIEW_YEAR_MAX
        ? requested
        : null;
}

function initialReviewMonth() {
    const requested = Number(new URLSearchParams(window.location.search).get('month'));
    return Number.isInteger(requested) && requested >= 1 && requested <= 12
        ? requested
        : currentLocalCalendar().month;
}

function initialReviewPeriod() {
    const params = new URLSearchParams(window.location.search);
    return params.get('period') === 'month' || params.has('month') ? 'month' : 'year';
}

function initialReviewMetric() {
    return new URLSearchParams(window.location.search).get('metric') === 'listen_time'
        ? 'listen_time'
        : 'plays';
}

let calendarChart = null;
let monthlyChart = null;
let circadianChart = null;
let hasExplicitYear = requestedReviewYear() !== null;
let currentYear = requestedReviewYear() ?? currentLocalCalendar().year;
let currentMonth = initialReviewMonth();
let currentPeriod = initialReviewPeriod();
let selectedSourceId = new URLSearchParams(window.location.search).get('source_id') || '';
let selectedUsername = new URLSearchParams(window.location.search).get('username') || '';
let currentAccessLevel = null;
let lockedSourceId = '';
let lockedUsername = '';
let reviewRequestController = null;
let reviewRequestGeneration = 0;
let yearListbox = null;
let monthListbox = null;
let sourceListbox = null;
let userListbox = null;
const knownSources = new Map();
let knownUsers = [];
let shareTriggerFocus = null;
let shareExportGeneration = 0;
let localizeSeq = 0;
let shareCoverState = {
    review: null,
    sourceId: '',
    covers: { albums: [], artists: [], tracks: [] },
    promise: null,
};

function initCharts() {
    const mount = (id) => {
        const el = document.getElementById(id);
        return el ? echarts.init(el, null, { renderer: 'canvas' }) : null;
    };
    calendarChart = mount('reviewCalendarChart');
    monthlyChart = mount('reviewMonthlyChart');
    circadianChart = mount('reviewCircadianChart');
}

function formatAxisUnit(amount, unit, fallbackSuffix, maximumFractionDigits = 0) {
    try {
        return new Intl.NumberFormat(i18n.getLocale(), {
            style: 'unit',
            unit,
            unitDisplay: 'narrow',
            maximumFractionDigits,
        }).format(amount);
    } catch (_error) {
        const formatted = maximumFractionDigits > 0
            ? Number(amount.toFixed(maximumFractionDigits)).toString()
            : String(Math.round(amount));
        return `${formatted}${fallbackSuffix}`;
    }
}

function axisDuration(value) {
    const seconds = Math.max(0, Number(value) || 0);
    if (seconds >= 3600) {
        const hours = seconds / 3600;
        return hours >= 10
            ? formatAxisUnit(Math.round(hours), 'hour', 'h', 0)
            : formatAxisUnit(Number(hours.toFixed(1)), 'hour', 'h', 1);
    }
    if (seconds >= 60) return formatAxisUnit(Math.round(seconds / 60), 'minute', 'm', 0);
    return formatAxisUnit(Math.round(seconds), 'second', 's', 0);
}

function lineWaveOption(
    categories,
    values,
    { seriesName = '', valueFormatter = null, axisFormatter = null } = {},
) {
    const theme = createThemeTokens();
    const base = theme.base;
    const primary = theme.palette[0];
    return {
        ...base,
        tooltip: {
            ...base.tooltip,
            trigger: 'axis',
            ...(valueFormatter ? { valueFormatter } : {}),
        },
        grid: { left: 10, right: 18, top: 18, bottom: 10, containLabel: true },
        xAxis: {
            type: 'category',
            boundaryGap: false,
            data: categories,
            axisLine: { lineStyle: { color: theme.axisLine } },
            axisLabel: {
                color: theme.axisText,
                fontSize: 11,
                hideOverlap: true,
            },
            axisTick: { show: false },
        },
        yAxis: {
            type: 'value',
            min: 0,
            axisLabel: {
                color: theme.axisText,
                fontSize: 11,
                hideOverlap: true,
                ...(axisFormatter ? { formatter: axisFormatter } : {}),
            },
            splitLine: { lineStyle: { color: theme.gridLine } },
        },
        series: [{
            type: 'line',
            ...(seriesName ? { name: seriesName } : {}),
            smooth: 0.36,
            showSymbol: values.length <= 31,
            symbol: 'circle',
            symbolSize: 6,
            data: values,
            itemStyle: { color: primary },
            lineStyle: { width: 2.2, color: primary },
            areaStyle: {
                color: {
                    type: 'linear',
                    x: 0,
                    y: 0,
                    x2: 0,
                    y2: 1,
                    colorStops: [
                        { offset: 0, color: colorWithAlpha(primary, 0.3) },
                        { offset: 1, color: colorWithAlpha(primary, 0.02) },
                    ],
                },
            },
        }],
    };
}

let reviewMetric = initialReviewMetric();
let lastReview = null;
let supporterSummary = null;

function renderSupporterSeal() {
    const seal = document.getElementById('reviewSupporterSeal');
    if (!seal) return;
    const active = Boolean(supporterSummary?.active) && supporterSummary?.show_in_header !== false;
    seal.hidden = !active;
    if (!active) return;
    const tierKey = supporterSummary.tier === 'patron' ? 'supporter.tier.patron' : 'supporter.tier.personal';
    setText('reviewSupporterSealTier', t(tierKey));
    setText(
        'reviewSupporterSealSince',
        supporterSummary.issued_at
            ? t('footer.supportingSince', { date: supporterSummary.issued_at })
            : t('footer.supporting'),
    );
}

async function refreshSupporterSummary({ force = false } = {}) {
    const info = await fetchAppInfo({ force });
    supporterSummary = info?.supporter || null;
    renderSupporterSeal();
}

function metricValue(entry) {
    return reviewMetric === 'listen_time' ? Number(entry.total_listen_sec) || 0 : Number(entry.count) || 0;
}

function metricValueFormatter(value) {
    return reviewMetric === 'listen_time'
        ? formatDuration(Number(value) || 0, t)
        : t('unit.plays', { count: num(value) });
}

function setChartSummary(id, messageKey, entries, labelForEntry) {
    if (!entries.length) {
        setText(id, '');
        return;
    }
    const peak = entries.reduce((best, entry) => (
        metricValue(entry) > metricValue(best) ? entry : best
    ));
    setText(id, t(messageKey, {
        label: labelForEntry(peak),
        value: metricValueFormatter(metricValue(peak)),
    }));
}

function buildYearCalendarData(year, entries) {
    const byDate = new Map();
    entries.forEach((entry) => {
        if (entry?.date) byDate.set(String(entry.date), metricValue(entry));
    });
    const cells = [];
    const cursor = new Date(Date.UTC(year, 0, 1));
    const end = new Date(Date.UTC(year + 1, 0, 1));
    while (cursor < end) {
        const y = cursor.getUTCFullYear();
        const m = String(cursor.getUTCMonth() + 1).padStart(2, '0');
        const d = String(cursor.getUTCDate()).padStart(2, '0');
        const iso = `${y}-${m}-${d}`;
        cells.push([iso, byDate.get(iso) || 0]);
        cursor.setUTCDate(cursor.getUTCDate() + 1);
    }
    return cells;
}

function renderCalendarChart(review) {
    const card = document.getElementById('reviewCalendarCard');
    const daily = Array.isArray(review.calendar_daily) ? review.calendar_daily : [];
    const showCalendar = review.period === 'year' && daily.length > 0 && daily.some((e) => metricValue(e) > 0);
    card.classList.toggle('hidden', !showCalendar);
    if (!showCalendar || !calendarChart) {
        calendarChart?.clear();
        setText('reviewCalendarSummary', '');
        setText('reviewCalendarMeta', '');
        return;
    }
    const theme = createThemeTokens();
    const cells = buildYearCalendarData(review.year, daily);
    const maxVal = Math.max(1, ...cells.map((c) => c[1]));
    const weekdayLabels = WEEKDAY_KEYS.map((key) => t(`weekday.${key}`));
    const monthFormatter = new Intl.DateTimeFormat(i18n.getLocale(), { month: 'short', timeZone: 'UTC' });
    const monthLabels = Array.from({ length: 12 }, (_, m) => monthFormatter.format(new Date(Date.UTC(2024, m, 1))));
    const activeCount = daily.filter((e) => metricValue(e) > 0).length;
    setText('reviewCalendarMeta', t('summary.activeDays', { count: num(activeCount) }));

    calendarChart.setOption({
        ...theme.base,
        animationDurationUpdate: 350,
        tooltip: {
            ...theme.base.tooltip,
            formatter: (params) => {
                const [dateStr, val] = params.value || [];
                return `${dateStr}<br/>${metricValueFormatter(val)}`;
            },
        },
        visualMap: {
            show: false,
            min: 0,
            max: maxVal,
            inRange: {
                color: [
                    colorWithAlpha(theme.axisLine, 0.14),
                    ...theme.heatmap.slice(1),
                ],
            },
        },
        calendar: {
            range: String(review.year),
            top: 26,
            left: 34,
            right: 12,
            bottom: 10,
            cellSize: ['auto', 14],
            splitLine: { show: false },
            yearLabel: { show: false },
            itemStyle: {
                color: colorWithAlpha(theme.axisLine, 0.12),
                borderWidth: 2.5,
                borderColor: theme.surface || 'transparent',
                borderRadius: 3,
            },
            dayLabel: {
                firstDay: 1,
                color: theme.axisText,
                fontSize: 10,
                nameMap: [weekdayLabels[6], ...weekdayLabels.slice(0, 6)],
            },
            monthLabel: {
                color: theme.axisText,
                fontSize: 10.5,
                nameMap: monthLabels,
            },
        },
        series: [{
            type: 'heatmap',
            coordinateSystem: 'calendar',
            data: cells,
            emphasis: {
                itemStyle: {
                    borderColor: theme.palette[0],
                    borderWidth: 1.5,
                },
            },
        }],
    }, true);

    setChartSummary('reviewCalendarSummary', 'review.aria.calendarSummary', daily, (entry) => entry.date);
}

function renderMonthlyLeaders(review) {
    const wrap = document.getElementById('reviewMonthlyLeadersWrap');
    const list = document.getElementById('reviewMonthlyLeaders');
    const leaders = Array.isArray(review.monthly_leaders) ? review.monthly_leaders : [];
    const showLeaders = review.period === 'year' && leaders.length > 0;
    wrap.classList.toggle('hidden', !showLeaders);
    list.replaceChildren();
    if (!showLeaders) return;

    const monthFormatter = new Intl.DateTimeFormat(i18n.getLocale(), { month: 'short', timeZone: 'UTC' });
    leaders.forEach((entry) => {
        const li = document.createElement('li');
        li.className = 'review-leader-card';
        const monthIdx = Math.max(0, Math.min(11, Number(String(entry.month || '').slice(5, 7)) - 1));
        const monthLabel = Number.isFinite(monthIdx)
            ? monthFormatter.format(new Date(Date.UTC(2024, monthIdx, 1)))
            : String(entry.month || '');
        const sharePct = Math.max(0, Math.min(100, Number(entry.share_pct) || 0));

        const head = document.createElement('div');
        head.className = 'review-leader-head';
        const mSpan = document.createElement('span');
        mSpan.className = 'review-leader-month';
        mSpan.textContent = `${String(monthIdx + 1).padStart(2, '0')} · ${monthLabel}`;
        const shareSpan = document.createElement('span');
        shareSpan.className = 'review-leader-share';
        shareSpan.textContent = `${sharePct.toFixed(0)}%`;
        head.append(mSpan, shareSpan);

        const artist = document.createElement('span');
        artist.className = 'review-leader-artist';
        artist.textContent = entry.artist || '-';
        artist.title = `${entry.artist || '-'} · ${metricValueFormatter(metricValue(entry))}`;

        const bar = document.createElement('div');
        bar.className = 'review-leader-bar';
        bar.setAttribute('aria-hidden', 'true');
        const fill = document.createElement('span');
        fill.className = 'review-leader-bar-fill';
        fill.style.width = `${sharePct}%`;
        bar.appendChild(fill);

        li.append(head, artist, bar);
        list.appendChild(li);
    });
}

function buildCircadianMatrix(review) {
    const raw = Array.isArray(review.weekday_hourly) ? review.weekday_hourly : [];
    if (raw.length > 0) {
        return raw.map((cell) => ({
            weekday: Number(cell.weekday) || 0,
            hour: Number(cell.hour) || 0,
            count: Number(cell.count) || 0,
            total_listen_sec: Number(cell.total_listen_sec) || 0,
        }));
    }
    // Graceful fallback for legacy payloads lacking weekday_hourly: outer product approximation
    const weekdays = Array.isArray(review.weekday) ? review.weekday : [];
    const hours = Array.isArray(review.hourly) ? review.hourly : [];
    const totalHour = hours.reduce((s, h) => s + (Number(h.count) || 0), 0) || 1;
    const totalHourSec = hours.reduce((s, h) => s + (Number(h.total_listen_sec) || 0), 0) || 1;
    const derived = [];
    for (let w = 0; w < 7; w += 1) {
        const wRow = weekdays.find((item) => Number(item.weekday) === w) || { count: 0, total_listen_sec: 0 };
        for (let h = 0; h < 24; h += 1) {
            const hRow = hours.find((item) => Number(item.hour) === h) || { count: 0, total_listen_sec: 0 };
            derived.push({
                weekday: w,
                hour: h,
                count: Math.round(((Number(wRow.count) || 0) * (Number(hRow.count) || 0)) / totalHour),
                total_listen_sec: Math.round(
                    ((Number(wRow.total_listen_sec) || 0) * (Number(hRow.total_listen_sec) || 0)) / totalHourSec,
                ),
            });
        }
    }
    return derived;
}

function renderCircadianChart(review) {
    if (!circadianChart) return;
    const theme = createThemeTokens();
    const cells = buildCircadianMatrix(review);
    const weekdayLabels = WEEKDAY_KEYS.map((key) => t(`weekday.${key}`));
    const points = cells.map((cell) => [cell.hour, cell.weekday, metricValue(cell)]);
    const maxVal = Math.max(1, ...points.map((p) => p[2]));

    // Weekday vs Weekend share pill (only display when both halves have activity)
    const shareEl = document.getElementById('reviewWeekdayWeekendShare');
    const weekdayRows = Array.isArray(review.weekday) ? review.weekday : [];
    const monFri = weekdayRows
        .filter((r) => Number(r.weekday) >= 0 && Number(r.weekday) <= 4)
        .reduce((sum, r) => sum + metricValue(r), 0);
    const satSun = weekdayRows
        .filter((r) => Number(r.weekday) >= 5)
        .reduce((sum, r) => sum + metricValue(r), 0);
    if (shareEl) {
        if (monFri > 0 && satSun > 0) {
            const total = monFri + satSun;
            const wdPct = Math.round((monFri / total) * 100);
            shareEl.textContent = t('review.weekdayWeekendShare', {
                weekday: num(wdPct),
                weekend: num(100 - wdPct),
            });
        } else {
            shareEl.textContent = '';
        }
    }

    circadianChart.setOption({
        ...theme.base,
        animationDurationUpdate: 350,
        tooltip: {
            ...theme.base.tooltip,
            formatter: (params) => {
                const [hour, weekday, val] = params.value || [0, 0, 0];
                return `${weekdayLabels[weekday] || '?'} ${String(hour).padStart(2, '0')}:00<br/>${metricValueFormatter(val)}`;
            },
        },
        grid: { left: 48, right: 14, top: 12, bottom: 54 },
        xAxis: {
            type: 'category',
            data: HOUR_LABELS,
            splitArea: { show: false },
            axisLine: { lineStyle: { color: theme.axisLine } },
            axisLabel: { color: theme.axisText, fontSize: 10.5, hideOverlap: true },
            axisTick: { show: false },
        },
        yAxis: {
            type: 'category',
            data: weekdayLabels,
            inverse: true,
            splitArea: { show: false },
            axisLine: { lineStyle: { color: theme.axisLine } },
            axisLabel: { color: theme.axisText, fontSize: 11 },
            axisTick: { show: false },
        },
        visualMap: {
            min: 0,
            max: maxVal,
            calculable: false,
            orient: 'horizontal',
            left: 'center',
            bottom: 0,
            itemWidth: 10,
            itemHeight: 88,
            textStyle: { color: theme.axisText, fontSize: 10.5 },
            inRange: { color: theme.heatmap },
        },
        series: [{
            name: t(reviewMetric === 'listen_time' ? 'metric.listenTime' : 'metric.plays'),
            type: 'heatmap',
            cursor: 'default',
            data: points,
            itemStyle: { borderRadius: 4, borderWidth: 2, borderColor: 'transparent' },
            emphasis: { itemStyle: { shadowBlur: 10, shadowColor: theme.shadow } },
        }],
    }, true);

    if (cells.length) {
        const peak = cells.reduce((best, cell) => (metricValue(cell) > metricValue(best) ? cell : best), cells[0]);
        setText('reviewCircadianSummary', t('review.aria.circadianSummary', {
            weekday: weekdayLabels[peak.weekday] || String(peak.weekday),
            hour: String(peak.hour).padStart(2, '0'),
            value: metricValueFormatter(metricValue(peak)),
        }));
    } else {
        setText('reviewCircadianSummary', '');
    }
}

function renderSignature(review) {
    const strip = document.getElementById('reviewSignature');
    const sig = review.signature;
    if (!strip) return;
    if (!sig || typeof sig !== 'object') {
        strip.classList.add('hidden');
        return;
    }
    strip.classList.remove('hidden');

    // 1. Top-5 artist share + catalog breadth
    const top5Pct = sig.top5_artist_share_pct != null ? Number(sig.top5_artist_share_pct) : Number.NaN;
    setText('reviewSigTop5Value', Number.isFinite(top5Pct) ? `${top5Pct.toFixed(1)}%` : '—');
    setText('reviewSigCatalogMeta', t('review.signature.catalogBreadth', {
        artists: num(sig.unique_artists || 0),
        albums: num(sig.unique_albums || 0),
    }));
    const bar = document.getElementById('reviewSigTop5Bar');
    if (bar) bar.style.width = Number.isFinite(top5Pct) ? `${Math.max(0, Math.min(100, top5Pct))}%` : '0%';

    // 2. Album immersion
    const runs = Number(sig.album_session_runs) || 0;
    setText('reviewSigAlbumRunsValue', num(runs));
    setText('reviewSigAlbumRunsMeta', t('review.signature.albumRuns'));

    // 3. Completion rate + skipped attempts / direct play
    const completionPct = sig.completion_rate_pct != null ? Number(sig.completion_rate_pct) : Number.NaN;
    const directPct = sig.direct_play_pct != null ? Number(sig.direct_play_pct) : Number.NaN;
    setText('reviewSigCompletionValue', Number.isFinite(completionPct) ? `${completionPct.toFixed(1)}%` : '—');
    const compParts = [
        t('review.signature.skippedAttempts', { count: num(sig.short_play_count || 0) }),
    ];
    if (Number.isFinite(directPct)) {
        compParts.push(t('review.signature.directPlay', { rate: directPct.toFixed(1) }));
    }
    setText('reviewSigCompletionMeta', compParts.join(' · '));

    // 4. Peak circadian window
    const peak = sig.peak_window;
    if (peak && peak.weekday != null && peak.hour != null) {
        const wdLabel = t(`weekday.${WEEKDAY_KEYS[Number(peak.weekday)] || 'mon'}`);
        setText('reviewSigPeakValue', `${wdLabel} ${String(peak.hour).padStart(2, '0')}:00`);
        setText('reviewSigPeakMeta', metricValueFormatter(metricValue(peak)));
    } else {
        setText('reviewSigPeakValue', '—');
        setText('reviewSigPeakMeta', '');
    }
}

function renderCharts(review) {
    const seriesName = t(reviewMetric === 'listen_time' ? 'metric.listenTime' : 'metric.plays');
    const valueFormatter = (value) => metricValueFormatter(value);
    const axisFormatter = reviewMetric === 'listen_time'
        ? (value) => axisDuration(value)
        : (value) => num(value);
    const periodEntries = review.period === 'month' ? review.daily : review.monthly;
    const periodLabel = review.period === 'month'
        ? (entry) => entry.date.slice(8)
        : (entry) => entry.month.slice(5);

    renderCalendarChart(review);

    monthlyChart.setOption(lineWaveOption(
        periodEntries.map(periodLabel),
        periodEntries.map(metricValue),
        { seriesName, valueFormatter, axisFormatter },
    ), true);

    renderMonthlyLeaders(review);
    renderCircadianChart(review);

    setChartSummary(
        'reviewMonthlySummary',
        review.period === 'month' ? 'review.aria.dailySummary' : 'review.aria.monthlySummary',
        periodEntries,
        periodLabel,
    );
    document.getElementById('reviewMonthlyChart').setAttribute(
        'aria-label',
        t(review.period === 'month' ? 'review.aria.dailyChart' : 'review.aria.monthlyChart'),
    );
    resizeCharts();
}

function resizeCharts() {
    // Resize only on a real size mismatch: resize() interrupts running
    // update animations, so steady-state calls must be skipped.
    [calendarChart, monthlyChart, circadianChart].forEach((chart) => {
        if (!chart) return;
        const dom = chart.getDom();
        if (dom.clientWidth === 0 || dom.clientHeight === 0) return;
        if (chart.getWidth() !== dom.clientWidth || chart.getHeight() !== dom.clientHeight) {
            chart.resize();
        }
    });
}

function letterFallback(text) {
    const placeholder = document.createElement('span');
    placeholder.className = 'review-top-cover review-top-cover-fallback';
    placeholder.textContent = String(text || '?').charAt(0).toUpperCase();
    return placeholder;
}

function coverUrlForEntry(entry, entityType, fallbackSourceId) {
    if (!entry) return '';
    const sourceId = entry.source_id || fallbackSourceId || '';
    const album = entityType === 'album' ? (entry.name || '') : (entry.album || '');
    const artist = entityType === 'artist' ? (entry.name || '') : (entry.artist || '');
    const id = entityType === 'artist'
        ? (entry.cover_art_id || entry.artist_id || '')
        : entityType === 'album'
            ? (entry.cover_art_id || entry.album_id || '')
            : (entry.cover_art_id || entry.album_id || entry.track_id || '');
    if (!sourceId || (!id && !album)) return '';
    return id
        ? coverArtUrl({ sourceId, id, album, artist })
        : albumCoverUrl({ sourceId, album, artist });
}

function coverImage(sourceId, id, className, fallbackText, album, artist) {
    if (!sourceId || (!id && !album)) return letterFallback(fallbackText);
    const img = document.createElement('img');
    img.className = className;
    img.loading = 'lazy';
    img.decoding = 'async';
    img.alt = '';
    img.src = id
        ? coverArtUrl({ sourceId, id, album: album || '', artist: artist || '' })
        : albumCoverUrl({ sourceId, album, artist });
    img.addEventListener('error', () => img.replaceWith(letterFallback(fallbackText)));
    return img;
}

function renderTopList(listId, entries, { coverId, sourceId, entityType, scope, detailText, podium = false }) {
    const list = document.getElementById(listId);
    list.replaceChildren();
    entries.forEach((entry, index) => {
        const li = document.createElement('li');
        li.className = podium && index === 0 ? 'review-top-item is-lead' : 'review-top-item';

        const rank = document.createElement('span');
        rank.className = 'review-top-rank';
        rank.textContent = String(index + 1).padStart(2, '0');
        li.appendChild(rank);

        const id = (coverId && entry[coverId])
            || (entityType === 'artist' ? (entry.cover_art_id || entry.artist_id || '') : '')
            || (entityType === 'album' ? (entry.cover_art_id || entry.album_id || '') : '')
            || (entityType === 'track' ? (entry.cover_art_id || entry.album_id || entry.track_id || '') : '');
        li.appendChild(coverImage(
            entry.source_id || sourceId,
            id,
            'review-top-cover',
            entry.name,
            entityType === 'album' ? entry.name : entry.album,
            entityType === 'artist' ? entry.name : entry.artist,
        ));

        const meta = document.createElement('span');
        meta.className = 'review-top-meta';
        const link = entityType ? entityDetailUrl({
            type: entityType,
            name: entry.name || '',
            id: entityType === 'album'
                ? entry.album_id || ''
                : entityType === 'track'
                    ? entry.track_id || ''
                    : entry.artist_id || '',
            sourceId: entry.source_id || sourceId || '',
            artist: entry.artist || '',
            album: entityType === 'track' ? (entry.album || '') : '',
        }, scope) : null;
        const name = document.createElement(link ? 'a' : 'span');
        if (link) name.href = link;
        name.className = 'review-top-name';
        name.textContent = entry.name || '-';
        name.title = entry.name || '';
        meta.appendChild(name);
        if (entityType !== 'artist' && entry.artist) {
            const artistEl = document.createElement('span');
            artistEl.className = 'review-top-artist';
            artistEl.textContent = String(entry.artist);
            artistEl.title = String(entry.artist);
            meta.appendChild(artistEl);
        }
        const detail = document.createElement('span');
        detail.className = 'review-top-detail';
        if (detailText) {
            detail.textContent = detailText(entry);
        } else {
            const detailParts = [
                t('unit.plays', { count: num(entry.count) }),
                entry.total_listen_sec == null ? '—' : formatDuration(entry.total_listen_sec, t),
            ];
            if ((entityType === 'artist' || entityType === 'album') && Number(entry.unique_tracks) > 0) {
                detailParts.unshift(t('review.tracksCount', { count: num(entry.unique_tracks) }));
            }
            detail.textContent = detailParts.join(' · ');
        }
        meta.appendChild(detail);
        li.appendChild(meta);
        list.appendChild(li);
    });
}

function setText(id, value) {
    const el = document.getElementById(id);
    if (el) el.textContent = value;
}

function reviewDurationValue(review) {
    const total = Number(review.total_listen_sec) || 0;
    if (Number(review.total_plays) > 0 && review.duration_quality === 'unknown') return '—';
    return formatRecordedDuration(total, t);
}

function busiestDay(review) {
    const rows = Array.isArray(review.daily) ? review.daily : [];
    return rows.reduce((best, row) => (
        metricValue(row) > (best ? metricValue(best) : 0) ? row : best
    ), null);
}

function jumpToYear(year) {
    if (!Number.isInteger(year) || year < REVIEW_YEAR_MIN || year > REVIEW_YEAR_MAX) return;
    hasExplicitYear = true;
    currentYear = year;
    if (currentPeriod !== 'year') {
        currentPeriod = 'year';
        document.querySelectorAll('[data-review-period]').forEach((button) => {
            button.setAttribute('aria-pressed', button.dataset.reviewPeriod === 'year' ? 'true' : 'false');
        });
        document.getElementById('reviewMonthControl')?.classList.add('hidden');
    }
    setText('reviewYearButtonLabel', String(currentYear));
    yearListbox?.setSelected(String(currentYear));
    updateReviewUrl();
    loadReview();
}

function renderPriorYearCallout(review) {
    const callout = document.getElementById('reviewPriorYearCallout');
    const textEl = document.getElementById('reviewPriorYearText');
    const btn = document.getElementById('reviewPriorYearBtn');
    if (!callout || !textEl || !btn) return;
    const prevYear = Number(review?.year) - 1;
    const recorded = Array.isArray(review?.recorded_years) ? review.recorded_years.map(Number) : [];
    const calYear = currentLocalCalendar(review?.timezone || resolveTimezone()).year;
    const shouldShow = Boolean(
        review
        && review.period === 'year'
        && Number(review.total_plays) > 0
        && Number(review.year) === calYear
        && Number(review.active_days) <= 31
        && recorded.includes(prevYear),
    );
    callout.classList.toggle('hidden', !shouldShow);
    if (!shouldShow) return;
    textEl.textContent = t('review.priorYearPrompt', {
        year: String(review.year),
        prevYear: String(prevYear),
    });
    btn.textContent = t('review.priorYearAction', { prevYear: String(prevYear) });
    btn.dataset.year = String(prevYear);
}

function renderEmptyActions(review) {
    const yearsWrap = document.getElementById('reviewEmptyYearsWrap');
    const pills = document.getElementById('reviewEmptyYearPills');
    const setupWrap = document.getElementById('reviewEmptySetup');
    const settingsLink = document.getElementById('reviewEmptySettingsLink');
    if (!yearsWrap || !pills || !setupWrap) return;
    const recordedYears = Array.isArray(review?.recorded_years)
        ? [...new Set(review.recorded_years
            .map(Number)
            .filter((y) => Number.isInteger(y) && y >= REVIEW_YEAR_MIN && y <= REVIEW_YEAR_MAX))]
            .sort((a, b) => b - a)
        : [];
    if (recordedYears.length > 0) {
        yearsWrap.classList.remove('hidden');
        setupWrap.classList.add('hidden');
        pills.replaceChildren(...recordedYears.map((year) => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'review-empty-pill';
            button.textContent = String(year);
            button.addEventListener('click', () => jumpToYear(year));
            return button;
        }));
    } else {
        yearsWrap.classList.add('hidden');
        pills.replaceChildren();
        setupWrap.classList.remove('hidden');
        if (settingsLink) {
            settingsLink.hidden = currentAccessLevel === 'viewer';
        }
    }
}

function renderReview(review, sourceId) {
    lastReview = review;
    shareExportGeneration += 1;
    shareCoverState = {
        review: null,
        sourceId: '',
        covers: { albums: [], artists: [], tracks: [] },
        promise: null,
    };
    if (Array.isArray(review.available_years) && review.available_years.length > 0) {
        fillYearSelect(review.available_years);
    }
    setText('reviewTotalPlays', num(review.total_plays));
    setText('reviewListenTime', reviewDurationValue(review));
    setText('reviewActiveDays', num(review.active_days));
    setText('reviewUniqueTracks', num(review.unique_tracks));
    setText('reviewFirstRecordedTracks', num(review.first_recorded_tracks));
    const hasChange = review.plays_change_pct != null && Number.isFinite(Number(review.plays_change_pct));
    const change = hasChange ? Number(review.plays_change_pct) : Number.NaN;
    setText('reviewPlayChange', hasChange
        ? t('review.changePrevious', {
            value: `${change > 0 ? '+' : ''}${num(change)}`,
            period: t(review.period === 'month' ? 'review.previousMonth' : 'review.previousYear'),
        })
        : '');
    setText('reviewStreak', t('review.streakDays', { count: num(review.longest_streak_days) }));
    setText('reviewFirstPlay', review.first_played_at ? review.first_played_at.slice(0, 10) : '-');
    setText('reviewLastPlay', review.last_played_at ? review.last_played_at.slice(0, 10) : '-');
    const peakDay = busiestDay(review);
    setText('reviewBusiestLabel', t(review.period === 'month'
        ? 'review.biggestDay'
        : 'review.biggestMonth'));
    setText('reviewBiggestMonth', review.period === 'month'
        ? (peakDay?.date || '-')
        : (review.biggest_month || '-'));
    setText('reviewPeriodChartTitle', t(review.period === 'month' ? 'review.daily' : 'review.monthly'));
    setText('reviewEmptyMessage', t(review.period === 'month' ? 'review.emptyMonth' : 'review.emptyYear'));
    setText(
        'reviewRisingArtistHelp',
        t(reviewMetric === 'listen_time' ? 'review.risingArtistHelpTime' : 'review.risingArtistHelp'),
    );

    const hasPlays = review.total_plays > 0;
    renderPriorYearCallout(review);
    document.getElementById('reviewEmpty').classList.toggle('hidden', hasPlays);
    document.getElementById('reviewContent').classList.toggle('hidden', !hasPlays);
    if (!hasPlays) {
        renderEmptyActions(review);
        [calendarChart, monthlyChart, circadianChart].forEach((chart) => chart && chart.clear());
        ['reviewCalendarSummary', 'reviewMonthlySummary', 'reviewCircadianSummary']
            .forEach((id) => setText(id, ''));
        document.getElementById('reviewSignature')?.classList.add('hidden');
        document.getElementById('reviewCalendarCard')?.classList.add('hidden');
        document.getElementById('reviewMonthlyLeadersWrap')?.classList.add('hidden');
        return;
    }
    renderSignature(review);
    renderCharts(review);
    const month = review.period === 'month' ? review.month : 1;
    const lastMonth = review.period === 'month' ? review.month : 12;
    const scope = {
        days: 0, timezone: review.timezone || resolveTimezone(),
        metric: reviewMetric,
        sourceId: review.source_id || sourceId, username: review.username || requestedScope().username,
        startDate: `${review.year}-${String(month).padStart(2, '0')}-01`,
        endDate: `${review.year}-${String(lastMonth).padStart(2, '0')}-${new Date(review.year, lastMonth, 0).getDate()}`,
        artistMode: resolveArtistMode(),
    };
    renderTopList('reviewTopArtists', review.top_artists, {
        coverId: 'cover_art_id', sourceId, entityType: 'artist', scope, podium: true,
    });
    renderTopList('reviewTopAlbums', review.top_albums, {
        coverId: 'cover_art_id', sourceId, entityType: 'album', scope, podium: true,
    });
    renderTopList('reviewTopTracks', review.top_tracks, {
        coverId: 'cover_art_id', sourceId, entityType: 'track', scope, podium: true,
    });
    const newTracks = review.new_tracks || [];
    const returning = review.returning_albums || [];
    renderTopList('reviewNewTracks', newTracks, { coverId: 'cover_art_id', sourceId, entityType: 'track', scope });
    renderTopList('reviewReturningAlbums', returning, { coverId: 'cover_art_id', sourceId, entityType: 'album', scope });
    renderTopList('reviewRisingArtist', review.rising_artist ? [review.rising_artist] : [], {
        coverId: 'cover_art_id', sourceId, entityType: 'artist', scope,
        detailText: (entry) => (reviewMetric === 'listen_time'
            ? t('review.risingDetailTime', {
                previous: formatDuration(entry.previous_listen_sec ?? 0, t),
                current: formatDuration(entry.total_listen_sec ?? 0, t),
            })
            : t('review.risingDetail', {
                previous: num(entry.previous_count),
                current: num(entry.count),
            })),
    });
    document.getElementById('reviewNewTracksEmpty').hidden = newTracks.length > 0;
    document.getElementById('reviewReturningAlbumsEmpty').hidden = returning.length > 0;
    document.getElementById('reviewRisingArtistEmpty').hidden = Boolean(review.rising_artist);
}

function fillYearSelect(availableYears = null) {
    const menu = document.getElementById('reviewYearMenu');
    const label = document.getElementById('reviewYearButtonLabel');
    const nowYear = currentLocalCalendar().year;
    let years;
    if (Array.isArray(availableYears) && availableYears.length > 0) {
        const set = new Set(
            availableYears
                .map(Number)
                .filter((y) => Number.isInteger(y) && y >= REVIEW_YEAR_MIN && y <= REVIEW_YEAR_MAX),
        );
        set.add(currentYear);
        years = [...set].sort((a, b) => b - a);
    } else {
        const set = new Set([currentYear]);
        for (let offset = 0; offset < 5; offset += 1) {
            const candidate = nowYear - offset;
            if (candidate >= REVIEW_YEAR_MIN) set.add(candidate);
        }
        years = [...set].sort((a, b) => b - a);
    }
    const fragment = document.createDocumentFragment();
    for (const year of years) {
        const option = document.createElement('button');
        option.type = 'button';
        option.setAttribute('role', 'option');
        option.className = 'filter-option review-year-option';
        option.dataset.value = String(year);
        const text = document.createElement('span');
        text.textContent = String(year);
        const check = document.createElement('span');
        check.className = 'option-check';
        check.setAttribute('aria-hidden', 'true');
        check.textContent = '✓';
        option.append(text, check);
        fragment.appendChild(option);
    }
    menu.replaceChildren(fragment);
    label.textContent = String(currentYear);
    if (!yearListbox) {
        yearListbox = createListbox({
            trigger: document.getElementById('reviewYearButton'),
            menu,
            onSelect: (option) => {
                const year = Number(option.dataset.value);
                if (!Number.isFinite(year) || year === currentYear) return;
                hasExplicitYear = true;
                currentYear = year;
                label.textContent = String(currentYear);
                updateReviewUrl();
                loadReview();
            },
        });
    }
    yearListbox.setSelected(String(currentYear));
}

function renderSourceOptions() {
    const control = document.getElementById('reviewSourceControl');
    const menu = document.getElementById('reviewSourceMenu');
    const label = document.getElementById('reviewSourceButtonLabel');
    if (!control || !menu || !label) return;
    if (currentAccessLevel === 'viewer' && lockedSourceId) {
        control.classList.add('hidden');
        return;
    }
    if (knownSources.size === 0 && !selectedSourceId) {
        control.classList.add('hidden');
        return;
    }
    control.classList.remove('hidden');
    const entries = [
        ['', t('dashboard.allServers')],
        ...[...knownSources.entries()].sort((a, b) => String(a[1]).localeCompare(String(b[1]))),
    ];
    if (selectedSourceId && !knownSources.has(selectedSourceId)) {
        entries.push([selectedSourceId, selectedSourceId]);
    }
    menu.replaceChildren(...entries.map(([id, name]) => {
        const option = document.createElement('button');
        option.type = 'button';
        option.setAttribute('role', 'option');
        option.className = 'filter-option';
        option.dataset.value = id;
        option.setAttribute('aria-selected', id === selectedSourceId ? 'true' : 'false');
        const text = document.createElement('span');
        text.className = 'filter-option-label';
        text.textContent = name;
        const check = document.createElement('span');
        check.className = 'option-check';
        check.setAttribute('aria-hidden', 'true');
        check.textContent = '✓';
        option.append(text, check);
        return option;
    }));
    label.textContent = entries.find(([id]) => id === selectedSourceId)?.[1]
        || selectedSourceId
        || t('dashboard.allServers');
    if (!sourceListbox) {
        sourceListbox = createListbox({
            trigger: document.getElementById('reviewSourceButton'),
            menu,
            onSelect: (option) => {
                const next = option.dataset.value ?? '';
                if (next === selectedSourceId) return;
                selectedSourceId = next;
                renderSourceOptions();
                updateReviewUrl();
                loadReview();
            },
        });
    }
    sourceListbox.setSelected(selectedSourceId);
}

function renderUserOptions() {
    const control = document.getElementById('reviewUserControl');
    const menu = document.getElementById('reviewUserMenu');
    const label = document.getElementById('reviewUserButtonLabel');
    if (!control || !menu || !label) return;
    if (currentAccessLevel === 'viewer' && lockedUsername) {
        control.classList.add('hidden');
        return;
    }
    if (knownUsers.length === 0 && !selectedUsername) {
        control.classList.add('hidden');
        return;
    }
    control.classList.remove('hidden');
    const uniqueUsers = new Set(knownUsers);
    if (selectedUsername) uniqueUsers.add(selectedUsername);
    const entries = [
        ['', t('user.all')],
        ...[...uniqueUsers].sort((a, b) => a.localeCompare(b)).map((name) => [name, name]),
    ];
    menu.replaceChildren(...entries.map(([value, name]) => {
        const option = document.createElement('button');
        option.type = 'button';
        option.setAttribute('role', 'option');
        option.className = 'filter-option';
        option.dataset.value = value;
        option.setAttribute('aria-selected', value === selectedUsername ? 'true' : 'false');
        const text = document.createElement('span');
        text.className = 'filter-option-label';
        text.textContent = name;
        const check = document.createElement('span');
        check.className = 'option-check';
        check.setAttribute('aria-hidden', 'true');
        check.textContent = '✓';
        option.append(text, check);
        return option;
    }));
    label.textContent = selectedUsername || t('user.all');
    if (!userListbox) {
        userListbox = createListbox({
            trigger: document.getElementById('reviewUserButton'),
            menu,
            onSelect: (option) => {
                const next = option.dataset.value ?? '';
                if (next === selectedUsername) return;
                selectedUsername = next;
                renderUserOptions();
                updateReviewUrl();
                loadReview();
            },
        });
    }
    userListbox.setSelected(selectedUsername);
}

async function fetchAuthStatus() {
    try {
        const response = await fetch('/api/auth/status', { credentials: 'same-origin' });
        if (!response.ok) return null;
        const status = await response.json();
        currentAccessLevel = status.access_level || null;
        if (currentAccessLevel === 'viewer') {
            lockedSourceId = status.source_id ? String(status.source_id) : '';
            lockedUsername = status.username ? String(status.username) : '';
            if (lockedSourceId) selectedSourceId = lockedSourceId;
            if (lockedUsername) selectedUsername = lockedUsername;
        } else {
            lockedSourceId = '';
            lockedUsername = '';
        }
        return status;
    } catch (_error) {
        return null;
    }
}

async function fetchScopeOptionsSilently() {
    const nextSources = new Map();
    const tasks = [
        fetch('/api/stats/servers?days=0', { credentials: 'same-origin' })
            .then((res) => (res.ok ? res.json() : null))
            .then((rows) => {
                if (!Array.isArray(rows)) return;
                rows.forEach((row) => {
                    if (row?.source_id) {
                        nextSources.set(
                            String(row.source_id),
                            String(row.source_name || row.source_id),
                        );
                    }
                });
            })
            .catch(() => {}),
        fetch('/api/stats/users', { credentials: 'same-origin' })
            .then((res) => (res.ok ? res.json() : null))
            .then((payload) => {
                if (!Array.isArray(payload?.users)) return;
                knownUsers = payload.users.map(String);
                renderUserOptions();
            })
            .catch(() => {}),
    ];
    if (currentAccessLevel !== 'viewer') {
        tasks.push(
            fetch('/api/servers', { credentials: 'same-origin' })
                .then((res) => (res.ok ? res.json() : null))
                .then((servers) => {
                    if (!Array.isArray(servers)) return;
                    servers.forEach((srv) => {
                        if (srv?.id) {
                            nextSources.set(String(srv.id), String(srv.display_name || srv.id));
                        }
                    });
                })
                .catch(() => {}),
        );
    }
    await Promise.allSettled(tasks);
    if (nextSources.size > 0) {
        knownSources.clear();
        nextSources.forEach((name, id) => knownSources.set(id, name));
    }
    renderSourceOptions();
    renderUserOptions();
    if (lastReview) {
        renderReviewScope(
            lastReview.username ?? selectedUsername,
            lastReview.source_id ?? selectedSourceId,
            lastReview.timezone ?? resolveTimezone(),
        );
    } else {
        renderReviewScope(selectedUsername, selectedSourceId, resolveTimezone());
    }
}

function fillMonthSelect() {
    const menu = document.getElementById('reviewMonthMenu');
    const label = document.getElementById('reviewMonthButtonLabel');
    const formatter = new Intl.DateTimeFormat(i18n.getLocale(), { month: 'long' });
    const options = Array.from({ length: 12 }, (_, index) => {
        const option = document.createElement('button');
        option.type = 'button';
        option.setAttribute('role', 'option');
        option.className = 'filter-option review-month-option';
        option.dataset.value = String(index + 1);
        option.textContent = formatter.format(new Date(2024, index, 1));
        return option;
    });
    menu.replaceChildren(...options);
    label.textContent = options[currentMonth - 1].textContent;
    if (!monthListbox) {
        monthListbox = createListbox({
            trigger: document.getElementById('reviewMonthButton'),
            menu,
            onSelect: (option) => {
                const month = Number(option.dataset.value);
                if (!Number.isInteger(month) || month < 1 || month > 12) return;
                const changed = month !== currentMonth;
                currentMonth = month;
                label.textContent = option.textContent;
                updateReviewUrl();
                if (changed) loadReview();
            },
        });
    }
    monthListbox.setSelected(String(currentMonth));
}

function setReviewPeriod(period, { reload = true, syncUrl = reload } = {}) {
    if (period !== 'year' && period !== 'month') return;
    currentPeriod = period;
    document.querySelectorAll('[data-review-period]').forEach((button) => {
        button.setAttribute('aria-pressed', button.dataset.reviewPeriod === period ? 'true' : 'false');
    });
    document.getElementById('reviewMonthControl').classList.toggle('hidden', period !== 'month');
    if (syncUrl) updateReviewUrl();
    if (reload) loadReview();
}

function updateReviewUrl() {
    const params = new URLSearchParams(window.location.search);
    params.set('year', String(currentYear));
    params.set('period', currentPeriod);
    params.set('metric', reviewMetric);
    if (currentPeriod === 'month') params.set('month', String(currentMonth));
    else params.delete('month');
    if (selectedSourceId) params.set('source_id', selectedSourceId);
    else params.delete('source_id');
    if (selectedUsername) params.set('username', selectedUsername);
    else params.delete('username');
    params.set('timezone', resolveTimezone());
    params.set('artist_mode', resolveArtistMode());
    const query = params.toString();
    window.history.replaceState(null, '', `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`);
}

function requestedScope() {
    return {
        sourceId: selectedSourceId,
        username: selectedUsername,
    };
}

function renderReviewScope(username, sourceId, timezoneName) {
    const userLabel = username || t('user.all');
    const sourceLabel = sourceId
        ? (knownSources.get(sourceId) || sourceId)
        : t('dashboard.allServers');
    document.getElementById('reviewScope').textContent =
        `${t('history.user')}: ${userLabel} · ${t('dashboard.serverFilter')}: ${sourceLabel}`
        + ` · ${t('review.timezone')}: ${timezoneName}`;
}

function showReviewState(state) {
    document.getElementById('reviewLoading').classList.toggle('hidden', state !== 'loading');
    document.getElementById('reviewContent').classList.toggle('hidden', state !== 'content');
    document.getElementById('reviewEmpty').classList.toggle('hidden', state !== 'empty');
    document.getElementById('reviewError').classList.toggle('hidden', state !== 'error');
    if (state !== 'content') {
        document.getElementById('reviewPriorYearCallout')?.classList.add('hidden');
    }
}

async function loadReview() {
    reviewRequestController?.abort();
    shareExportGeneration += 1;
    const controller = new AbortController();
    reviewRequestController = controller;
    const generation = ++reviewRequestGeneration;
    const params = new URLSearchParams({
        timezone: resolveTimezone(),
        metric: reviewMetric,
        artist_mode: resolveArtistMode(),
    });
    if (hasExplicitYear || currentPeriod === 'month') {
        params.set('year', String(currentYear));
    }
    if (currentPeriod === 'month') params.set('month', String(currentMonth));
    const { sourceId, username } = requestedScope();
    if (sourceId) params.set('source_id', sourceId);
    if (username) params.set('username', username);
    const selectedMonth = `${currentYear}-${String(currentMonth).padStart(2, '0')}`;
    document.getElementById('reviewSubtitle').textContent = currentPeriod === 'month'
        ? t('review.subtitleMonth', { month: selectedMonth })
        : (hasExplicitYear ? t('review.subtitle', { year: String(currentYear) }) : '');
    renderReviewScope(username, sourceId, resolveTimezone());
    showReviewState('loading');
    try {
        const response = await apiFetch(`/api/stats/review?${params.toString()}`, { signal: controller.signal });
        if (!response.ok) throw new Error(`review request failed (${response.status})`);
        const review = await response.json();
        if (generation !== reviewRequestGeneration) return;
        const resolvedYear = Number(review.year);
        if (Number.isInteger(resolvedYear) && resolvedYear >= REVIEW_YEAR_MIN && resolvedYear <= REVIEW_YEAR_MAX) {
            currentYear = resolvedYear;
        }
        document.getElementById('reviewSubtitle').textContent = review.period === 'month'
            ? t('review.subtitleMonth', {
                month: `${review.year}-${String(review.month).padStart(2, '0')}`,
            })
            : t('review.subtitle', { year: String(review.year) });
        renderReviewScope(
            review.username ?? username,
            review.source_id ?? sourceId,
            review.timezone ?? resolveTimezone(),
        );
        renderReview(review, sourceId);
        fillYearSelect(review.available_years);
        updateReviewUrl();
        showReviewState(review.total_plays > 0 ? 'content' : 'empty');
        window.requestAnimationFrame(resizeCharts);
    } catch (error) {
        if (isAbortError(error)) return;
        if (generation !== reviewRequestGeneration) return;
        showReviewState('error');
        console.error('Unable to load review', error);
    }
}

const login = createLoginController({
    overlayId: 'loginOverlay',
    tokenId: 'loginToken',
    inertSelector: '#reviewApp',
    useHiddenClass: true,
    onAuthenticated: async () => {
        await fetchAuthStatus();
        refreshSupporterSummary({ force: true });
        fetchScopeOptionsSilently();
        return loadReview();
    },
});

window.addEventListener(UNAUTHORIZED_EVENT, () => login.show());

window.addEventListener(THEME_CHANGE_EVENT, () => {
    renderSupporterSeal();
    if (lastReview && lastReview.total_plays > 0) renderCharts(lastReview);
    redrawShareCardIfOpen();
});

window.addEventListener('storage', (event) => {
    if (event.key === SUPPORTER_SYNC_STORAGE_KEY) {
        refreshSupporterSummary({ force: true });
    }
    if (event.key === 'navidrome-language' || event.key === null) {
        localize();
    }
});

document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
        refreshSupporterSummary({ force: true });
    }
});

function domCoversFor(listId, count) {
    const list = document.getElementById(listId);
    if (!list) return Array(count).fill(null);
    const items = [...list.querySelectorAll('li.review-top-item')];
    return Array.from({ length: count }, (_, idx) => {
        const img = items[idx]?.querySelector('img.review-top-cover');
        return img && img.complete && img.naturalWidth > 0 ? img : null;
    });
}

function loadImageWithTimeout(url, timeoutMs = 4000) {
    return new Promise((resolve) => {
        if (!url) {
            resolve(null);
            return;
        }
        const img = new Image();
        let settled = false;
        const done = (result) => {
            if (settled) return;
            settled = true;
            window.clearTimeout(timer);
            resolve(result);
        };
        const timer = window.setTimeout(() => done(null), timeoutMs);
        img.decoding = 'async';
        img.onload = () => {
            if (typeof img.decode === 'function') {
                img.decode().catch(() => {}).finally(() => done(img.naturalWidth > 0 ? img : null));
            } else {
                done(img.naturalWidth > 0 ? img : null);
            }
        };
        img.onerror = () => done(null);
        img.src = url;
    });
}

function ensureShareCovers(review, sourceId) {
    if (!review) return Promise.resolve({ albums: [], artists: [], tracks: [] });
    if (
        shareCoverState.review === review
        && shareCoverState.sourceId === sourceId
        && shareCoverState.promise
    ) {
        return shareCoverState.promise;
    }
    const albums = (review.top_albums || []).slice(0, 3);
    const artists = (review.top_artists || []).slice(0, 5);
    const tracks = (review.top_tracks || []).slice(0, 5);

    const covers = {
        albums: domCoversFor('reviewTopAlbums', albums.length),
        artists: domCoversFor('reviewTopArtists', artists.length),
        tracks: domCoversFor('reviewTopTracks', tracks.length),
    };
    const urlLoads = new Map();
    const loadSlot = (bucket, entries, entityType) => entries.map((entry, idx) => {
        if (covers[bucket][idx]) return Promise.resolve();
        const url = coverUrlForEntry(entry, entityType, sourceId);
        if (!url) return Promise.resolve();
        if (!urlLoads.has(url)) {
            urlLoads.set(url, loadImageWithTimeout(url));
        }
        return urlLoads.get(url).then((img) => {
            if (img) covers[bucket][idx] = img;
        });
    });

    const state = {
        review,
        sourceId,
        covers,
        promise: null,
    };
    state.promise = Promise.all([
        ...loadSlot('albums', albums, 'album'),
        ...loadSlot('artists', artists, 'artist'),
        ...loadSlot('tracks', tracks, 'track'),
    ]).then(() => {
        if (shareCoverState === state) {
            redrawShareCardIfOpen();
        }
        return covers;
    });
    shareCoverState = state;
    return state.promise;
}

function redrawShareCard() {
    const canvas = document.getElementById('reviewShareCanvas');
    const showUser = Boolean(document.getElementById('reviewShareShowUser')?.checked);
    if (!canvas || !lastReview) return;
    const covers = shareCoverState.review === lastReview ? shareCoverState.covers : null;
    renderReviewShareCard({
        canvas,
        review: lastReview,
        metric: reviewMetric,
        supporter: supporterSummary,
        includeUsername: showUser,
        covers,
        t,
        formatNumber: num,
        formatDuration,
        formatRecordedDuration,
    });
}

function redrawShareCardIfOpen() {
    const dialog = document.getElementById('reviewShareDialog');
    if (dialog && !dialog.hidden) redrawShareCard();
}

function openShareDialog() {
    const dialog = document.getElementById('reviewShareDialog');
    const modal = document.getElementById('reviewShareModal');
    const app = document.getElementById('reviewApp');
    const showUserCheckbox = document.getElementById('reviewShareShowUser');
    const status = document.getElementById('reviewShareStatus');
    if (!dialog || !lastReview) return;
    shareExportGeneration += 1;
    shareTriggerFocus = document.activeElement;
    if (showUserCheckbox) showUserCheckbox.checked = false;
    if (status) status.textContent = '';
    ensureShareCovers(lastReview, selectedSourceId);
    redrawShareCard();
    if (app) app.inert = true;
    dialog.hidden = false;
    window.requestAnimationFrame(() => modal?.focus());
}

function closeShareDialog() {
    const dialog = document.getElementById('reviewShareDialog');
    const app = document.getElementById('reviewApp');
    shareExportGeneration += 1;
    if (!dialog || dialog.hidden) return;
    dialog.hidden = true;
    if (app) app.inert = false;
    if (shareTriggerFocus && document.contains(shareTriggerFocus)) {
        shareTriggerFocus.focus();
    }
    shareTriggerFocus = null;
}

function snapshotShareExport() {
    const showUserCheckbox = document.getElementById('reviewShareShowUser');
    return {
        review: lastReview,
        sourceId: selectedSourceId,
        metric: reviewMetric,
        supporter: supporterSummary,
        includeUsername: Boolean(showUserCheckbox?.checked),
    };
}

function isShareExportActive(exportGen, snapshot) {
    const dialog = document.getElementById('reviewShareDialog');
    return (
        exportGen === shareExportGeneration
        && Boolean(dialog && !dialog.hidden)
        && lastReview === snapshot.review
    );
}

function renderSnapshotToOffscreenCanvas(snapshot, covers) {
    const exportCanvas = document.createElement('canvas');
    renderReviewShareCard({
        canvas: exportCanvas,
        review: snapshot.review,
        metric: snapshot.metric,
        supporter: snapshot.supporter,
        includeUsername: snapshot.includeUsername,
        covers,
        t,
        formatNumber: num,
        formatDuration,
        formatRecordedDuration,
    });
    return exportCanvas;
}

async function downloadShareCard() {
    const canvas = document.getElementById('reviewShareCanvas');
    const status = document.getElementById('reviewShareStatus');
    if (!canvas || !lastReview) return;
    const snapshot = snapshotShareExport();
    const exportGen = ++shareExportGeneration;
    const covers = await ensureShareCovers(snapshot.review, snapshot.sourceId);
    if (!isShareExportActive(exportGen, snapshot)) return;
    redrawShareCardIfOpen();
    const exportCanvas = renderSnapshotToOffscreenCanvas(snapshot, covers);
    const filename = shareCardFilename(snapshot.review);
    const triggerDownload = (href, revoke = false) => {
        if (!isShareExportActive(exportGen, snapshot)) {
            if (revoke) URL.revokeObjectURL(href);
            return;
        }
        const link = document.createElement('a');
        link.href = href;
        link.download = filename;
        link.click();
        if (revoke) window.setTimeout(() => URL.revokeObjectURL(href), 0);
        if (status) status.textContent = t('review.share.downloaded');
    };
    if (typeof exportCanvas.toBlob === 'function') {
        exportCanvas.toBlob((blob) => {
            if (!isShareExportActive(exportGen, snapshot)) return;
            if (!blob) {
                triggerDownload(exportCanvas.toDataURL('image/png'));
                return;
            }
            triggerDownload(URL.createObjectURL(blob), true);
        }, 'image/png');
    } else {
        triggerDownload(exportCanvas.toDataURL('image/png'));
    }
}

async function copyShareCard() {
    const canvas = document.getElementById('reviewShareCanvas');
    const status = document.getElementById('reviewShareStatus');
    if (!canvas || !lastReview) return;
    if (typeof ClipboardItem === 'undefined' || !navigator.clipboard?.write) {
        if (status) status.textContent = t('review.share.copyUnsupported');
        return;
    }
    const snapshot = snapshotShareExport();
    const exportGen = ++shareExportGeneration;
    try {
        const covers = await ensureShareCovers(snapshot.review, snapshot.sourceId);
        if (!isShareExportActive(exportGen, snapshot)) return;
        redrawShareCardIfOpen();
        const exportCanvas = renderSnapshotToOffscreenCanvas(snapshot, covers);
        const blob = await new Promise((resolve) => exportCanvas.toBlob(resolve, 'image/png'));
        if (!isShareExportActive(exportGen, snapshot)) return;
        if (!blob) throw new Error('blob unavailable');
        await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
        if (isShareExportActive(exportGen, snapshot) && status) {
            status.textContent = t('review.share.copied');
        }
    } catch (_error) {
        if (isShareExportActive(exportGen, snapshot) && status) {
            status.textContent = t('review.share.copyUnsupported');
        }
    }
}

async function localize() {
    const seq = ++localizeSeq;
    const nextLocale = readPreference('navidrome-language', 'en');
    await ensureLocaleLoaded(i18n, nextLocale, 'dashboard', 'review');
    if (seq !== localizeSeq) return;
    i18n.setLocale(nextLocale, { persist: false, translateDom: false });
    i18n.translate();
    document.title = `${t('review.title')} · Navidrome Stat`;
    fillMonthSelect();
    renderSourceOptions();
    renderUserOptions();
    if (lastReview) {
        document.getElementById('reviewSubtitle').textContent = lastReview.period === 'month'
            ? t('review.subtitleMonth', {
                month: `${lastReview.year}-${String(lastReview.month).padStart(2, '0')}`,
            })
            : t('review.subtitle', { year: String(lastReview.year) });
        renderReviewScope(
            lastReview.username ?? selectedUsername,
            lastReview.source_id ?? selectedSourceId,
            lastReview.timezone ?? resolveTimezone(),
        );
        renderReview(lastReview, selectedSourceId);
        const dialog = document.getElementById('reviewShareDialog');
        if (dialog && !dialog.hidden) {
            ensureShareCovers(lastReview, selectedSourceId);
        }
    }
    renderSupporterSeal();
    redrawShareCardIfOpen();
}

function setReviewMetric(metric, { reload = true } = {}) {
    if (metric !== 'plays' && metric !== 'listen_time') return;
    const changed = metric !== reviewMetric;
    reviewMetric = metric;
    document.querySelectorAll('#reviewMetricControl [data-review-metric]').forEach((btn) => {
        const active = btn.dataset.reviewMetric === metric;
        btn.setAttribute('aria-pressed', active ? 'true' : 'false');
        btn.classList.toggle('bg-brand', active);
        btn.classList.toggle('text-on-brand', active);
        btn.classList.toggle('text-fg-muted', !active);
    });
    renderSupporterSeal();
    if (lastReview && lastReview.total_plays > 0) {
        renderSignature(lastReview);
        renderCharts(lastReview);
    }
    redrawShareCardIfOpen();
    if (changed) updateReviewUrl();
    if (changed && reload) loadReview();
}

document.querySelectorAll('#reviewMetricControl [data-review-metric]').forEach((btn) => {
    btn.addEventListener('click', () => setReviewMetric(btn.dataset.reviewMetric));
});
document.getElementById('reviewRetryButton').addEventListener('click', loadReview);
document.getElementById('reviewPriorYearBtn')?.addEventListener('click', (event) => {
    const year = Number(event.currentTarget.dataset.year);
    if (Number.isInteger(year)) jumpToYear(year);
});
document.querySelectorAll('[data-review-period]').forEach((button) => {
    button.addEventListener('click', () => setReviewPeriod(button.dataset.reviewPeriod));
});
document.getElementById('reviewShareButton')?.addEventListener('click', openShareDialog);
document.getElementById('reviewShareClose')?.addEventListener('click', closeShareDialog);
document.querySelectorAll('[data-share-close]').forEach((el) => {
    el.addEventListener('click', closeShareDialog);
});
document.getElementById('reviewShareShowUser')?.addEventListener('change', redrawShareCard);
document.getElementById('reviewShareDownload')?.addEventListener('click', downloadShareCard);
document.getElementById('reviewShareCopy')?.addEventListener('click', copyShareCard);
document.getElementById('reviewShareModal')?.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
        event.preventDefault();
        closeShareDialog();
        return;
    }
    if (event.key !== 'Tab') return;
    const modal = document.getElementById('reviewShareModal');
    const focusable = [...modal.querySelectorAll(
        'button:not([disabled]), input:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
    )];
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    const active = document.activeElement;
    if (event.shiftKey && (active === first || active === modal || !modal.contains(active))) {
        event.preventDefault();
        last.focus();
    } else if (!event.shiftKey && (active === last || !modal.contains(active))) {
        event.preventDefault();
        first.focus();
    }
});

async function bootstrap() {
    await localize();
    fillYearSelect();
    fillMonthSelect();
    setReviewPeriod(currentPeriod, { reload: false });
    setReviewMetric(reviewMetric, { reload: false });
    initCharts();
    window.addEventListener('resize', resizeCharts);
    const authStatus = await fetchAuthStatus();
    if (authStatus?.auth_required && !authStatus?.access_level) {
        login.show();
        return;
    }
    refreshSupporterSummary();
    fetchScopeOptionsSilently();
    await loadReview();
}

login.bind();
document.getElementById('loginForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    const tokenInput = document.getElementById('loginToken');
    try {
        await login.submit(tokenInput.value);
        tokenInput.value = '';
    } catch (_error) {
        login.show(t('auth.invalid'));
    }
});
bootstrap();
