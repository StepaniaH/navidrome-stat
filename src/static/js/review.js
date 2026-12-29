import { apiFetch, isAbortError } from './http.js';
import { createLoginController } from './auth.js';
import { UNAUTHORIZED_EVENT } from './http.js';
import { readPreference } from './prefs.js';
import { createI18n } from '../localization.js';
import { ensureLocaleLoaded, loadPageMessages } from './i18n/index.js';
import { createThemeTokens } from './charts.js';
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

function initialReviewYear() {
    const requested = Number(new URLSearchParams(window.location.search).get('year'));
    if (Number.isInteger(requested) && requested >= REVIEW_YEAR_MIN && requested <= REVIEW_YEAR_MAX) {
        return requested;
    }
    return Math.min(REVIEW_YEAR_MAX, Math.max(REVIEW_YEAR_MIN, new Date().getFullYear()));
}

function initialReviewMonth() {
    const requested = Number(new URLSearchParams(window.location.search).get('month'));
    return Number.isInteger(requested) && requested >= 1 && requested <= 12
        ? requested
        : new Date().getMonth() + 1;
}

function initialReviewPeriod() {
    const params = new URLSearchParams(window.location.search);
    return params.get('period') === 'month' || params.has('month') ? 'month' : 'year';
}

let monthlyChart = null;
let hourlyChart = null;
let weekdayChart = null;
let currentYear = initialReviewYear();
let currentMonth = initialReviewMonth();
let currentPeriod = initialReviewPeriod();
let selectedSourceId = new URLSearchParams(window.location.search).get('source_id') || '';
let selectedUsername = new URLSearchParams(window.location.search).get('username') || '';
let reviewRequestController = null;
let reviewRequestGeneration = 0;
let yearListbox = null;
let monthListbox = null;
let sourceListbox = null;
let userListbox = null;
const knownSources = new Map();
let knownUsers = [];
let shareTriggerFocus = null;

function initCharts() {
    const mount = (id) => echarts.init(document.getElementById(id), null, { renderer: 'canvas' });
    monthlyChart = mount('reviewMonthlyChart');
    hourlyChart = mount('reviewHourlyChart');
    weekdayChart = mount('reviewWeekdayChart');
}

function barOption(categories, values, { horizontal = false, categoryInterval = 0, seriesName = '', valueFormatter = null } = {}) {
    const theme = createThemeTokens();
    const base = theme.base;
    const categoryAxis = {
        type: 'category',
        data: categories,
        axisLine: { lineStyle: { color: theme.axisLine } },
        axisLabel: {
            color: theme.axisText,
            fontSize: 11,
            hideOverlap: true,
            interval: categoryInterval,
        },
        axisTick: { show: false },
    };
    const valueAxis = {
        type: 'value',
        axisLabel: { color: theme.axisText, fontSize: 11, hideOverlap: true },
        splitLine: { lineStyle: { color: theme.gridLine } },
    };
    return {
        ...base,
        tooltip: {
            ...base.tooltip,
            trigger: 'axis',
            ...(valueFormatter ? { valueFormatter } : {}),
        },
        grid: { left: 8, right: 20, top: 16, bottom: 8, containLabel: true },
        ...(horizontal
            ? { xAxis: { ...valueAxis, splitNumber: 4 }, yAxis: categoryAxis }
            : { xAxis: categoryAxis, yAxis: valueAxis }),
        series: [{
            type: 'bar',
            ...(seriesName ? { name: seriesName } : {}),
            data: values,
            itemStyle: { color: theme.palette[0], borderRadius: horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0] },
            barMaxWidth: 26,
        }],
    };
}

let reviewMetric = 'plays';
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
    return reviewMetric === 'listen_time' ? Number(entry.total_listen_sec) || 0 : entry.count;
}

function metricValueFormatter(value) {
    return reviewMetric === 'listen_time' ? formatDuration(Number(value) || 0, t) : t('unit.plays', { count: num(value) });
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

function renderCharts(review) {
    const seriesName = t(reviewMetric === 'listen_time' ? 'metric.listenTime' : 'metric.plays');
    const valueFormatter = (value) => metricValueFormatter(value);
    const periodEntries = review.period === 'month' ? review.daily : review.monthly;
    const periodLabel = review.period === 'month'
        ? (entry) => entry.date.slice(8)
        : (entry) => entry.month.slice(5);
    monthlyChart.setOption(barOption(
        periodEntries.map(periodLabel),
        periodEntries.map(metricValue),
        { seriesName, valueFormatter },
    ));
    hourlyChart.setOption(barOption(
        review.hourly.map((entry) => String(entry.hour)),
        review.hourly.map(metricValue),
        { categoryInterval: 2, seriesName, valueFormatter },
    ));
    weekdayChart.setOption(barOption(
        review.weekday.map((entry) => t(`weekday.${['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'][entry.weekday]}`)),
        review.weekday.map(metricValue),
        { horizontal: true, seriesName, valueFormatter },
    ));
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
    setChartSummary('reviewHourlySummary', 'review.aria.hourlySummary', review.hourly, (entry) => `${entry.hour}:00`);
    setChartSummary('reviewWeekdaySummary', 'review.aria.weekdaySummary', review.weekday, (entry) => (
        t(`weekday.${['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'][entry.weekday]}`)
    ));
    resizeCharts();
}

function resizeCharts() {
    // Resize only on a real size mismatch: resize() interrupts running
    // update animations, so steady-state calls must be skipped.
    [monthlyChart, hourlyChart, weekdayChart].forEach((chart) => {
        if (!chart) return;
        const dom = chart.getDom();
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

function coverImage(sourceId, id, className, fallbackText, album, artist) {
    if (!sourceId || (!id && !album)) return letterFallback(fallbackText);
    const img = document.createElement('img');
    img.className = className;
    img.loading = 'lazy';
    img.decoding = 'async';
    img.alt = '';
    img.src = id ? coverArtUrl({ sourceId, id }) : albumCoverUrl({ sourceId, album, artist });
    img.addEventListener('error', () => img.replaceWith(letterFallback(fallbackText)));
    return img;
}

function renderTopList(listId, entries, { coverId, sourceId, entityType, scope, detailText }) {
    const list = document.getElementById(listId);
    list.replaceChildren();
    entries.forEach((entry, index) => {
        const li = document.createElement('li');
        li.className = 'review-top-item';

        const rank = document.createElement('span');
        rank.className = 'review-top-rank';
        rank.textContent = String(index + 1);
        li.appendChild(rank);

        const id = (coverId && entry[coverId])
            || (entityType === 'album' ? entry.album_id : '')
            || (entityType === 'track' ? (entry.cover_art_id || entry.album_id || entry.track_id) : '');
        li.appendChild(coverImage(entry.source_id || sourceId, id, 'review-top-cover', entry.name,
            entityType === 'album' ? entry.name : entry.album, entry.artist));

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
        detail.textContent = detailText ? detailText(entry)
            : `${t('unit.plays', { count: num(entry.count) })} · ${entry.total_listen_sec == null ? '—' : formatDuration(entry.total_listen_sec, t)}`;
        meta.appendChild(detail);
        li.appendChild(meta);
        list.appendChild(li);
    });
}

function setText(id, value) {
    document.getElementById(id).textContent = value;
}

function reviewDurationValue(review) {
    const total = Number(review.total_listen_sec) || 0;
    if (Number(review.total_plays) > 0 && review.duration_quality === 'unknown') return '—';
    return formatRecordedDuration(total, t);
}

function busiestDay(review) {
    const rows = Array.isArray(review.daily) ? review.daily : [];
    return rows.reduce((best, row) => (
        Number(row.count) > Number(best?.count || 0) ? row : best
    ), null);
}

function renderReview(review, sourceId) {
    lastReview = review;
    if (Array.isArray(review.available_years) && review.available_years.length > 0) {
        fillYearSelect(review.available_years);
    }
    setText('reviewTotalPlays', num(review.total_plays));
    setText('reviewListenTime', reviewDurationValue(review));
    setText('reviewActiveDays', num(review.active_days));
    setText('reviewUniqueTracks', num(review.unique_tracks));
    setText('reviewFirstRecordedTracks', num(review.first_recorded_tracks));
    const change = Number(review.plays_change_pct);
    setText('reviewPlayChange', Number.isFinite(change)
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

    const hasPlays = review.total_plays > 0;
    document.getElementById('reviewEmpty').classList.toggle('hidden', hasPlays);
    document.getElementById('reviewContent').classList.toggle('hidden', !hasPlays);
    if (!hasPlays) {
        [monthlyChart, hourlyChart, weekdayChart].forEach((chart) => chart && chart.clear());
        ['reviewMonthlySummary', 'reviewHourlySummary', 'reviewWeekdaySummary']
            .forEach((id) => setText(id, ''));
        return;
    }
    renderCharts(review);
    const month = review.period === 'month' ? review.month : 1;
    const lastMonth = review.period === 'month' ? review.month : 12;
    const scope = {
        days: 0, timezone: review.timezone || resolveTimezone(),
        sourceId: review.source_id || sourceId, username: review.username || requestedScope().username,
        startDate: `${review.year}-${String(month).padStart(2, '0')}-01`,
        endDate: `${review.year}-${String(lastMonth).padStart(2, '0')}-${new Date(review.year, lastMonth, 0).getDate()}`,
        artistMode: resolveArtistMode(),
    };
    renderTopList('reviewTopArtists', review.top_artists, { coverId: 'artist_id', sourceId, entityType: 'artist', scope });
    renderTopList('reviewTopAlbums', review.top_albums, { coverId: 'cover_art_id', sourceId, entityType: 'album', scope });
    renderTopList('reviewTopTracks', review.top_tracks, { coverId: 'cover_art_id', sourceId, entityType: 'track', scope });
    const newTracks = review.new_tracks || [];
    const returning = review.returning_albums || [];
    renderTopList('reviewNewTracks', newTracks, { coverId: 'cover_art_id', sourceId, entityType: 'track', scope });
    renderTopList('reviewReturningAlbums', returning, { coverId: 'album_id', sourceId, entityType: 'album', scope });
    renderTopList('reviewRisingArtist', review.rising_artist ? [review.rising_artist] : [], {
        coverId: 'artist_id', sourceId, entityType: 'artist', scope,
        detailText: (entry) => t('review.risingDetail', {
            previous: num(entry.previous_count), current: num(entry.count),
        }),
    });
    document.getElementById('reviewNewTracksEmpty').hidden = newTracks.length > 0;
    document.getElementById('reviewReturningAlbumsEmpty').hidden = returning.length > 0;
    document.getElementById('reviewRisingArtistEmpty').hidden = Boolean(review.rising_artist);
}

function fillYearSelect(availableYears = null) {
    const menu = document.getElementById('reviewYearMenu');
    const label = document.getElementById('reviewYearButtonLabel');
    const nowYear = Math.min(REVIEW_YEAR_MAX, Math.max(REVIEW_YEAR_MIN, new Date().getFullYear()));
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

async function fetchScopeOptionsSilently() {
    await Promise.allSettled([
        fetch('/api/servers', { credentials: 'same-origin' })
            .then((res) => (res.ok ? res.json() : null))
            .then((servers) => {
                if (!Array.isArray(servers)) return;
                knownSources.clear();
                servers.forEach((srv) => {
                    if (srv?.id) {
                        knownSources.set(String(srv.id), String(srv.display_name || srv.id));
                    }
                });
                renderSourceOptions();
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
    ]);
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

function setReviewPeriod(period, { reload = true } = {}) {
    if (period !== 'year' && period !== 'month') return;
    currentPeriod = period;
    document.querySelectorAll('[data-review-period]').forEach((button) => {
        button.setAttribute('aria-pressed', button.dataset.reviewPeriod === period ? 'true' : 'false');
    });
    document.getElementById('reviewMonthControl').classList.toggle('hidden', period !== 'month');
    updateReviewUrl();
    if (reload) loadReview();
}

function updateReviewUrl() {
    const params = new URLSearchParams(window.location.search);
    params.set('year', String(currentYear));
    params.set('period', currentPeriod);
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
    const sourceLabel = sourceId || t('dashboard.allServers');
    document.getElementById('reviewScope').textContent =
        `${t('history.user')}: ${userLabel} · ${t('dashboard.serverFilter')}: ${sourceLabel}`
        + ` · ${t('review.timezone')}: ${timezoneName}`;
}

function showReviewState(state) {
    document.getElementById('reviewLoading').classList.toggle('hidden', state !== 'loading');
    document.getElementById('reviewContent').classList.toggle('hidden', state !== 'content');
    document.getElementById('reviewEmpty').classList.toggle('hidden', state !== 'empty');
    document.getElementById('reviewError').classList.toggle('hidden', state !== 'error');
}

async function loadReview() {
    reviewRequestController?.abort();
    const controller = new AbortController();
    reviewRequestController = controller;
    const generation = ++reviewRequestGeneration;
    const params = new URLSearchParams({
        year: String(currentYear),
        timezone: resolveTimezone(),
        metric: reviewMetric,
        artist_mode: resolveArtistMode(),
    });
    if (currentPeriod === 'month') params.set('month', String(currentMonth));
    const { sourceId, username } = requestedScope();
    if (sourceId) params.set('source_id', sourceId);
    if (username) params.set('username', username);
    const selectedMonth = `${currentYear}-${String(currentMonth).padStart(2, '0')}`;
    document.getElementById('reviewSubtitle').textContent = currentPeriod === 'month'
        ? t('review.subtitleMonth', { month: selectedMonth })
        : t('review.subtitle', { year: String(currentYear) });
    renderReviewScope(username, sourceId, resolveTimezone());
    showReviewState('loading');
    try {
        const response = await apiFetch(`/api/stats/review?${params.toString()}`, { signal: controller.signal });
        if (!response.ok) throw new Error(`review request failed (${response.status})`);
        const review = await response.json();
        if (generation !== reviewRequestGeneration) return;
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
        showReviewState(review.total_plays > 0 ? 'content' : 'empty');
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
    onAuthenticated: () => {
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
});

document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
        refreshSupporterSummary({ force: true });
    }
});

function redrawShareCard() {
    const canvas = document.getElementById('reviewShareCanvas');
    const showUser = Boolean(document.getElementById('reviewShareShowUser')?.checked);
    if (!canvas || !lastReview) return;
    renderReviewShareCard({
        canvas,
        review: lastReview,
        metric: reviewMetric,
        supporter: supporterSummary,
        includeUsername: showUser,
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
    const showUserCheckbox = document.getElementById('reviewShareShowUser');
    const status = document.getElementById('reviewShareStatus');
    if (!dialog || !lastReview) return;
    shareTriggerFocus = document.activeElement;
    if (showUserCheckbox) showUserCheckbox.checked = false;
    if (status) status.textContent = '';
    redrawShareCard();
    dialog.hidden = false;
    window.requestAnimationFrame(() => modal?.focus());
}

function closeShareDialog() {
    const dialog = document.getElementById('reviewShareDialog');
    if (!dialog || dialog.hidden) return;
    dialog.hidden = true;
    if (shareTriggerFocus && document.contains(shareTriggerFocus)) {
        shareTriggerFocus.focus();
    }
    shareTriggerFocus = null;
}

function downloadShareCard() {
    const canvas = document.getElementById('reviewShareCanvas');
    const status = document.getElementById('reviewShareStatus');
    if (!canvas || !lastReview) return;
    const filename = shareCardFilename(lastReview);
    const triggerDownload = (href, revoke = false) => {
        const link = document.createElement('a');
        link.href = href;
        link.download = filename;
        link.click();
        if (revoke) window.setTimeout(() => URL.revokeObjectURL(href), 0);
        if (status) status.textContent = t('review.share.downloaded');
    };
    if (typeof canvas.toBlob === 'function') {
        canvas.toBlob((blob) => {
            if (!blob) {
                triggerDownload(canvas.toDataURL('image/png'));
                return;
            }
            triggerDownload(URL.createObjectURL(blob), true);
        }, 'image/png');
    } else {
        triggerDownload(canvas.toDataURL('image/png'));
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
    try {
        const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
        if (!blob) throw new Error('blob unavailable');
        await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
        if (status) status.textContent = t('review.share.copied');
    } catch (_error) {
        if (status) status.textContent = t('review.share.copyUnsupported');
    }
}

async function localize() {
    const nextLocale = readPreference('navidrome-language', 'en');
    await ensureLocaleLoaded(i18n, nextLocale, 'dashboard', 'review');
    i18n.setLocale(nextLocale, { persist: false, translateDom: false });
    i18n.translate();
    fillMonthSelect();
    renderSourceOptions();
    renderUserOptions();
    if (lastReview) {
        setText('reviewPeriodChartTitle', t(lastReview.period === 'month' ? 'review.daily' : 'review.monthly'));
        setText('reviewEmptyMessage', t(lastReview.period === 'month' ? 'review.emptyMonth' : 'review.emptyYear'));
    }
    renderSupporterSeal();
    if (lastReview && lastReview.total_plays > 0) renderCharts(lastReview);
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
    if (lastReview && lastReview.total_plays > 0) renderCharts(lastReview);
    redrawShareCardIfOpen();
    if (changed && reload) loadReview();
}

document.querySelectorAll('#reviewMetricControl [data-review-metric]').forEach((btn) => {
    btn.addEventListener('click', () => setReviewMetric(btn.dataset.reviewMetric));
});
document.getElementById('reviewRetryButton').addEventListener('click', loadReview);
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
    if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
    }
});

async function bootstrap() {
    await localize();
    updateReviewUrl();
    fillYearSelect();
    fillMonthSelect();
    setReviewPeriod(currentPeriod, { reload: false });
    setReviewMetric(reviewMetric, { reload: false });
    initCharts();
    window.addEventListener('resize', resizeCharts);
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
        const errorEl = document.getElementById('loginError');
        errorEl.textContent = t('auth.invalid');
        errorEl.classList.remove('hidden');
    }
});
bootstrap();
