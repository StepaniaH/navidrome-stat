import { colorWithAlpha, createThemeTokens } from '../charts.js';
import { buildStatsQuery, escapeHtml } from '../format.js';

const DIMENSIONS = Object.freeze(['artist', 'album', 'client']);
const DAYPARTS = Object.freeze(['night', 'morning', 'afternoon', 'evening']);
const MATRIX_PIVOTS = Object.freeze(['daypart', 'client']);
const OTHER_KEY = '__other__';

function computeMedian(values) {
    if (!values.length) return 0;
    const sorted = [...values].sort((a, b) => a - b);
    const mid = Math.floor(sorted.length / 2);
    return sorted.length % 2 === 1
        ? sorted[mid]
        : (sorted[mid - 1] + sorted[mid]) / 2;
}

function truncateShort(value, maxLen = 16) {
    const str = String(value || '');
    return str.length > maxLen ? `${str.slice(0, maxLen - 1)}…` : str;
}

/** Render the lazy, chart-led 2x2 cross-dimensional observatory. */
export function createDataRelations({
    apiFetch,
    isAbortError,
    t,
    formatNumber,
    formatDuration,
    formatPlays,
    getLocale,
    getScope,
    getWindowLabel,
    getDimension,
    onDimensionChange,
    onEntitySelect,
    setPanelState,
    setPanelSummary,
}) {
    const scatterChart = echarts.init(
        document.getElementById('relationScatterChart'),
        null,
        { renderer: 'canvas' },
    );
    const trendChart = echarts.init(
        document.getElementById('relationTrendChart'),
        null,
        { renderer: 'canvas' },
    );
    const matrixChart = echarts.init(
        document.getElementById('relationMatrixChart'),
        null,
        { renderer: 'canvas' },
    );
    const comparisonChart = echarts.init(
        document.getElementById('relationComparisonChart'),
        null,
        { renderer: 'canvas' },
    );
    const charts = [scatterChart, trendChart, matrixChart, comparisonChart];
    let chartTheme = createThemeTokens();
    let controller = null;
    let generation = 0;
    let lastPayload = null;
    let matrixPivot = 'daypart';

    function metricValue(item, metric) {
        const field = metric === 'listen_time'
            ? 'total_listen_sec'
            : 'play_count';
        return Number(item?.[field]) || 0;
    }

    function metricLabel(metric) {
        return t(metric === 'listen_time' ? 'metric.listenTime' : 'metric.plays');
    }

    function entityLabel(item) {
        if (item?.key === OTHER_KEY) return t('relations.other');
        if (item?.label) return String(item.label);
        return t('label.unknownClient');
    }

    function displayLabels(items) {
        const counts = new Map();
        items.forEach((item) => {
            const label = entityLabel(item);
            counts.set(label, (counts.get(label) || 0) + 1);
        });
        return new Map(items.map((item) => {
            const label = entityLabel(item);
            const display = counts.get(label) > 1 && item.source_name
                ? `${label} · ${item.source_name}`
                : label;
            return [item.key, display];
        }));
    }

    function formatBoth(playCount, listenSec) {
        return `${t('label.play')} ${formatPlays(playCount)} · ${t('label.listening')} ${formatDuration(listenSec)}`;
    }

    function formatAxisUnit(amount, unit, fallbackSuffix, maximumFractionDigits = 0) {
        try {
            return new Intl.NumberFormat(getLocale(), {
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

    function canOpenEntity(item) {
        const dimension = lastPayload?.dimension;
        if (!item || item.key === OTHER_KEY || !String(item.label || '').trim()) return false;
        if (dimension === 'album') return Boolean(item.source_id);
        return dimension === 'artist' || dimension === 'client';
    }

    function openEntity(item, chart) {
        const dimension = lastPayload?.dimension;
        if (!canOpenEntity(item)) return;
        if (dimension === 'artist') {
            onEntitySelect({
                type: 'artist',
                name: item.label,
                id: item.entity_id || '',
                sourceId: '',
                artist: '',
            }, chart.getDom());
            return;
        }
        if (dimension === 'client') {
            onEntitySelect({
                type: 'client',
                name: item.label,
                id: '',
                sourceId: '',
                artist: '',
            }, chart.getDom());
            return;
        }
        if (dimension === 'album' && item.source_id) {
            onEntitySelect({
                type: 'album',
                name: item.label,
                id: item.entity_id || '',
                sourceId: item.source_id,
                artist: item.artist || '',
            }, chart.getDom());
        }
    }

    scatterChart.on('click', (params) => openEntity(params.data?.relation, scatterChart));
    trendChart.on('click', (params) => openEntity(params.data?.relation, trendChart));
    matrixChart.on('click', (params) => openEntity(params.data?.relation, matrixChart));
    comparisonChart.on('click', (params) => openEntity(params.data?.relation, comparisonChart));

    function updateControls() {
        const selected = getDimension();
        document.querySelectorAll('.relations-dimension-btn').forEach((button) => {
            const active = button.dataset.relationsDimension === selected;
            button.setAttribute('aria-pressed', active ? 'true' : 'false');
            button.classList.toggle('bg-brand', active);
            button.classList.toggle('text-on-brand', active);
            button.classList.toggle('text-fg-muted', !active);
        });
        const isPipeline = selected === 'client' || lastPayload?.client_matrix?.mode === 'pipeline';
        document.querySelectorAll('.relations-pivot-btn').forEach((button) => {
            const pivot = button.dataset.matrixPivot;
            const active = pivot === matrixPivot;
            button.setAttribute('aria-pressed', active ? 'true' : 'false');
            button.classList.toggle('bg-brand', active);
            button.classList.toggle('text-on-brand', active);
            button.classList.toggle('text-fg-muted', !active);
            if (pivot === 'client') {
                button.textContent = t(isPipeline ? 'relations.pivotPipeline' : 'relations.pivotClient');
            } else {
                button.textContent = t('relations.pivotDaypart');
            }
        });
    }

    function updateMatrixSubtitle(payload = lastPayload) {
        const metric = payload?.metric || getScope().metric;
        const isPipeline = getDimension() === 'client' || payload?.client_matrix?.mode === 'pipeline';
        const key = matrixPivot === 'client'
            ? (isPipeline ? 'relations.pipelineMatrixSubtitle' : 'relations.clientMatrixSubtitle')
            : 'relations.daypartSubtitle';
        document.getElementById('relationMatrixSubtitle').textContent = t(key, {
            metric: metricLabel(metric),
        });
        const ariaKey = matrixPivot === 'client'
            ? (isPipeline ? 'relations.ariaPipelineMatrix' : 'relations.ariaClientMatrix')
            : 'relations.ariaDaypart';
        document.getElementById('relationMatrixChart')?.setAttribute('aria-label', t(ariaKey));
    }

    function updateText(payload = lastPayload) {
        const metric = payload?.metric || getScope().metric;
        const scopeParts = [getWindowLabel(), metricLabel(metric)];
        if (getDimension() === 'artist' && getScope().artistMode === 'separate') {
            scopeParts.push(t('relations.sharedArtistPlays'));
        }
        if (metric === 'listen_time' && payload) {
            scopeParts.push(t('relations.durationCoverage', {
                value: formatNumber(payload.duration_coverage_pct),
            }));
            scopeParts.push(t('relations.reportedDuration', {
                value: formatNumber(payload.reported_duration_pct),
            }));
        }
        document.getElementById('relationsScope').textContent = scopeParts.join(' · ');

        const grain = payload?.grain || 'day';
        document.getElementById('relationScatterSubtitle').textContent = t(
            'relations.scatterSubtitle',
            { metric: metricLabel(metric) },
        );
        document.getElementById('relationTrendSubtitle').textContent = t(
            'relations.trendSubtitle',
            { grain: t(`relations.grain.${grain}`), metric: metricLabel(metric) },
        );
        updateMatrixSubtitle(payload);
        document.getElementById('relationComparisonSubtitle').textContent = t(
            'relations.trajectorySubtitle',
            { metric: metricLabel(metric) },
        );
        updateControls();
    }

    function selectedHasValues(items, metric, pointField = 'points') {
        return Array.isArray(items) && items.some((item) => (
            Array.isArray(item?.[pointField])
            && item[pointField].some((point) => metricValue(point, metric) > 0)
        ));
    }

    function bucketAxisLabel(bucket, grain) {
        if (grain === 'month') return String(bucket);
        try {
            const date = new Date(`${bucket}T00:00:00Z`);
            return new Intl.DateTimeFormat(getLocale(), {
                month: 'short',
                day: 'numeric',
                timeZone: 'UTC',
            }).format(date);
        } catch (error) {
            return String(bucket);
        }
    }

    function daypartColor(daypart) {
        if (daypart === 'evening') return chartTheme.palette[0];
        if (daypart === 'night') return chartTheme.palette[1];
        if (daypart === 'afternoon') return chartTheme.palette[2];
        if (daypart === 'morning') return chartTheme.palette[3];
        return chartTheme.palette[0];
    }

    function renderScatter(payload) {
        const rows = Array.isArray(payload.scatter) ? payload.scatter : [];
        const validRows = rows.filter((row) => metricValue(row, payload.metric) > 0);
        if (!validRows.length) {
            scatterChart.clear();
            document.getElementById('relationScatterEmptyText').textContent = t(
                payload.metric === 'listen_time'
                    ? 'relations.emptyListening'
                    : 'relations.emptyScatter',
            );
            setPanelState('relationScatter', 'empty');
            return;
        }
        setPanelState('relationScatter', 'ready');
        const labels = displayLabels(validRows);
        const xs = validRows.map((row) => Number(row.unique_tracks) || 0);
        const ys = validRows.map((row) => metricValue(row, payload.metric));
        const medianX = computeMedian(xs);
        const medianY = computeMedian(ys);
        const maxX = Math.max(1, ...xs);
        const maxY = Math.max(1, ...ys);

        // Select top ~8 notable points for non-overlapping labels (highest Y, highest X, highest replay)
        const notableKeys = new Set(
            [...validRows]
                .sort((a, b) => metricValue(b, payload.metric) - metricValue(a, payload.metric))
                .slice(0, 6)
                .map((r) => r.key),
        );
        [...validRows]
            .sort((a, b) => (Number(b.replay_intensity) || 0) - (Number(a.replay_intensity) || 0))
            .slice(0, 2)
            .forEach((r) => notableKeys.add(r.key));

        const scatterPointsMeta = validRows.map((row) => ({
            row,
            x: Number(row.unique_tracks) || 0,
            y: metricValue(row, payload.metric),
        }));

        const scatterData = scatterPointsMeta.map(({ row, x, y }) => {
            const replay = Number(row.replay_intensity) || (x > 0 ? (Number(row.play_count) || 0) / x : 1);
            const size = Math.max(11, Math.min(30, 8 + Math.sqrt(Math.max(0.5, replay)) * 4.5));
            const color = daypartColor(row.dominant_daypart);
            const displayName = labels.get(row.key) || entityLabel(row);
            const quadrantKey = x >= medianX
                ? (y >= medianY ? 'relations.quadrant.anchors' : 'relations.quadrant.explorers')
                : (y >= medianY ? 'relations.quadrant.obsessions' : 'relations.quadrant.passing');

            // Choose non-colliding label placement when another bubble sits nearby to the upper-right.
            const hasUpperRightNeighbor = scatterPointsMeta.some((other) => {
                if (other.row.key === row.key) return false;
                const dx = (other.x - x) / maxX;
                const dy = (other.y - y) / maxY;
                return dx >= -0.02 && dx <= 0.22 && dy >= -0.04 && dy <= 0.2;
            });
            const nearRightEdge = x / maxX > 0.84;
            let labelPosition = 'top';
            let labelAlign;
            if (hasUpperRightNeighbor) {
                labelPosition = x / maxX > 0.25 ? 'left' : 'bottom';
            } else if (nearRightEdge) {
                labelPosition = 'top';
                labelAlign = 'right';
            }

            return {
                name: displayName,
                value: [x, y, replay],
                symbolSize: size,
                relation: row,
                quadrantKey,
                cursor: canOpenEntity(row) ? 'pointer' : 'default',
                itemStyle: {
                    color: colorWithAlpha(color, 0.72),
                    borderColor: color,
                    borderWidth: 1.5,
                },
                label: {
                    show: notableKeys.has(row.key),
                    position: labelPosition,
                    ...(labelAlign ? { align: labelAlign } : {}),
                    distance: 7,
                    formatter: () => truncateShort(displayName, 16),
                    color: chartTheme.axisText,
                    fontSize: 10.5,
                },
            };
        });

        const showCrosshairs = validRows.length >= 2 && (Math.max(...xs) > Math.min(...xs) || Math.max(...ys) > Math.min(...ys));
        const markLine = showCrosshairs
            ? {
                silent: true,
                symbol: 'none',
                lineStyle: {
                    type: 'dashed',
                    width: 1,
                    color: colorWithAlpha(chartTheme.axisLine, 0.55),
                },
                label: { show: false },
                data: [
                    { xAxis: medianX },
                    { yAxis: medianY },
                ],
            }
            : undefined;

        // Place all four quadrant captions in dedicated top/bottom margin rails outside the plot grid
        // so data bubbles never sit behind or collide with quadrant text.
        const cornerStyle = {
            fill: chartTheme.axisText,
            font: '500 10px ui-sans-serif, system-ui, sans-serif',
        };
        const cornerLabels = showCrosshairs
            ? [
                {
                    type: 'text',
                    left: 50,
                    top: 4,
                    silent: true,
                    z: 10,
                    style: { ...cornerStyle, text: `↖ ${t('relations.quadrant.obsessions')}` },
                },
                {
                    type: 'text',
                    right: 20,
                    top: 4,
                    silent: true,
                    z: 10,
                    style: { ...cornerStyle, text: `${t('relations.quadrant.anchors')} ↗`, textAlign: 'right' },
                },
                {
                    type: 'text',
                    left: 50,
                    bottom: 2,
                    silent: true,
                    z: 10,
                    style: { ...cornerStyle, text: `↙ ${t('relations.quadrant.passing')}` },
                },
                {
                    type: 'text',
                    right: 20,
                    bottom: 2,
                    silent: true,
                    z: 10,
                    style: { ...cornerStyle, text: `${t('relations.quadrant.explorers')} ↘`, textAlign: 'right' },
                },
            ]
            : [];

        scatterChart.setOption({
            ...chartTheme.base,
            animationDurationUpdate: 350,
            grid: { left: 50, right: 20, top: 28, bottom: 54 },
            graphic: cornerLabels,
            tooltip: {
                ...chartTheme.base.tooltip,
                trigger: 'item',
                formatter: (params) => {
                    const data = params.data || {};
                    const row = data.relation || {};
                    const tracks = Number(row.unique_tracks) || 0;
                    const replay = Number(row.replay_intensity) || 0;
                    const daypartText = row.dominant_daypart
                        ? t(`relations.daypart.${row.dominant_daypart}`)
                        : '';
                    return `<strong>${escapeHtml(data.name || '')}</strong><br/>`
                        + `<span style="opacity:0.78">${escapeHtml(t(data.quadrantKey || 'relations.quadrant.anchors'))}</span><br/>`
                        + `${formatBoth(row.play_count, row.total_listen_sec)}<br/>`
                        + `${t('relations.scatterTracks')}: ${formatNumber(tracks)} · ${t('relations.scatterReplay', { ratio: replay.toFixed(1) })}`
                        + (daypartText ? `<br/>${t('relations.daypart')}: ${escapeHtml(daypartText)}` : '');
                },
            },
            xAxis: {
                type: 'value',
                min: 0,
                boundaryGap: [0, 0.14],
                name: t('relations.scatterTracks'),
                nameLocation: 'middle',
                nameGap: 20,
                nameTextStyle: { color: chartTheme.axisText, fontSize: 10.5 },
                splitLine: { lineStyle: { color: chartTheme.gridLine } },
                axisLine: { lineStyle: { color: chartTheme.axisLine } },
                axisLabel: { color: chartTheme.axisText, fontSize: 10.5 },
            },
            yAxis: {
                type: 'value',
                min: 0,
                boundaryGap: [0, 0.22],
                splitLine: { lineStyle: { color: chartTheme.gridLine } },
                axisLabel: {
                    color: chartTheme.axisText,
                    fontSize: 10.5,
                    formatter: payload.metric === 'listen_time'
                        ? axisDuration
                        : (value) => formatNumber(value),
                },
            },
            series: [{
                name: t('relations.scatter'),
                type: 'scatter',
                labelLayout: { hideOverlap: true, moveOverlap: 'shiftY' },
                emphasis: {
                    scale: 1.25,
                    focus: 'self',
                },
                markLine,
                data: scatterData,
            }],
        }, true);
        setPanelSummary('relationScatter', t('relations.ariaScatterSummary', {
            count: formatNumber(validRows.length),
        }));
    }

    function renderTrend(payload) {
        const rows = Array.isArray(payload.trend) ? payload.trend : [];
        const hasValues = selectedHasValues(rows, payload.metric);
        if (!hasValues) {
            trendChart.clear();
            document.getElementById('relationTrendEmptyText').textContent = t(
                payload.metric === 'listen_time'
                    ? 'relations.emptyListening'
                    : 'relations.emptyTrend',
            );
            setPanelState('relationTrend', 'empty');
            return;
        }
        setPanelState('relationTrend', 'ready');
        const labels = displayLabels(rows);
        const buckets = rows[0]?.points?.map((point) => point.bucket) || [];

        // Stack "Other" first at the quiet baseline so top 5 float cleanly above.
        const orderedRows = [
            ...rows.filter((r) => r.key === OTHER_KEY),
            ...rows.filter((r) => r.key !== OTHER_KEY),
        ];
        let paletteIdx = 0;
        const series = orderedRows.map((row) => {
            const isOther = row.key === OTHER_KEY;
            const color = isOther
                ? colorWithAlpha(chartTheme.axisText, 0.56)
                : chartTheme.palette[paletteIdx++ % chartTheme.palette.length];
            return {
                name: labels.get(row.key),
                type: 'line',
                stack: 'relations_stream',
                smooth: 0.36,
                showSymbol: false,
                symbol: 'circle',
                symbolSize: 6,
                emphasis: { focus: 'series' },
                itemStyle: { color },
                lineStyle: {
                    width: isOther ? 1.2 : 1.65,
                    color,
                },
                areaStyle: {
                    color,
                    opacity: isOther ? 0.14 : 0.28,
                },
                data: row.points.map((point) => ({
                    value: metricValue(point, payload.metric),
                    playCount: Number(point.play_count) || 0,
                    listenSec: Number(point.total_listen_sec) || 0,
                    relation: row,
                    cursor: canOpenEntity(row) ? 'pointer' : 'default',
                })),
            };
        });

        trendChart.setOption({
            ...chartTheme.base,
            animationDurationUpdate: 350,
            grid: { left: 48, right: 16, top: 42, bottom: 32 },
            legend: {
                type: 'scroll',
                top: 0,
                left: 0,
                right: 0,
                itemWidth: 12,
                itemHeight: 8,
                textStyle: { color: chartTheme.axisText, fontSize: 11 },
                pageTextStyle: { color: chartTheme.axisText },
            },
            tooltip: {
                ...chartTheme.base.tooltip,
                trigger: 'axis',
                formatter: (params) => {
                    if (!params.length) return '';
                    const lines = [`<strong>${escapeHtml(String(params[0].axisValue || ''))}</strong>`];
                    [...params].reverse().forEach((point) => {
                        const data = point.data || {};
                        if (Number(point.value) <= 0 && params.length > 3) return;
                        lines.push(
                            `${point.marker}${escapeHtml(point.seriesName)}<br/>`
                            + `${formatBoth(data.playCount, data.listenSec)}`,
                        );
                    });
                    return lines.join('<br/>');
                },
            },
            xAxis: {
                type: 'category',
                boundaryGap: false,
                data: buckets,
                axisLine: { lineStyle: { color: chartTheme.axisLine } },
                axisTick: { show: false },
                axisLabel: {
                    color: chartTheme.axisText,
                    fontSize: 10.5,
                    hideOverlap: true,
                    formatter: (value) => bucketAxisLabel(value, payload.grain),
                },
            },
            yAxis: {
                type: 'value',
                min: 0,
                splitLine: { lineStyle: { color: chartTheme.gridLine } },
                axisLabel: {
                    color: chartTheme.axisText,
                    fontSize: 10.5,
                    formatter: payload.metric === 'listen_time'
                        ? axisDuration
                        : (value) => formatNumber(value),
                },
            },
            series,
        }, true);
        setPanelSummary('relationTrend', t('relations.ariaTrendSummary', {
            series: formatNumber(rows.length),
            buckets: formatNumber(buckets.length),
        }));
    }

    function renderMatrix(payload) {
        updateMatrixSubtitle(payload);
        if (matrixPivot === 'client') {
            renderClientMatrix(payload);
            return;
        }
        const rows = Array.isArray(payload.matrix) ? payload.matrix : [];
        const hasValues = selectedHasValues(rows, payload.metric);
        if (!hasValues) {
            matrixChart.clear();
            document.getElementById('relationMatrixEmptyText').textContent = t(
                payload.metric === 'listen_time'
                    ? 'relations.emptyListening'
                    : 'relations.emptyDaypart',
            );
            setPanelState('relationMatrix', 'empty');
            return;
        }
        setPanelState('relationMatrix', 'ready');
        const labels = displayLabels(rows);
        const values = [];
        rows.forEach((row, rowIndex) => {
            DAYPARTS.forEach((daypart, daypartIndex) => {
                const point = row.points.find((candidate) => candidate.daypart === daypart) || {};
                values.push({
                    value: [daypartIndex, rowIndex, metricValue(point, payload.metric)],
                    playCount: Number(point.play_count) || 0,
                    listenSec: Number(point.total_listen_sec) || 0,
                    relation: row,
                    cursor: canOpenEntity(row) ? 'pointer' : 'default',
                });
            });
        });
        const maximum = Math.max(1, ...values.map((item) => Number(item.value[2]) || 0));
        matrixChart.setOption({
            ...chartTheme.base,
            animationDurationUpdate: 350,
            grid: { left: 104, right: 16, top: 10, bottom: 64 },
            tooltip: {
                ...chartTheme.base.tooltip,
                formatter: (params) => {
                    const data = params.data || {};
                    const row = data.relation || {};
                    const daypart = DAYPARTS[Number(params.value?.[0])] || '';
                    return `<strong>${escapeHtml(labels.get(row.key) || '')}</strong><br/>`
                        + `${escapeHtml(t(`relations.daypart.${daypart}`))}<br/>`
                        + formatBoth(data.playCount, data.listenSec);
                },
            },
            xAxis: {
                type: 'category',
                data: DAYPARTS.map((key) => t(`relations.daypart.${key}`)),
                axisLine: { lineStyle: { color: chartTheme.axisLine } },
                axisTick: { show: false },
                axisLabel: { color: chartTheme.axisText, fontSize: 11 },
            },
            yAxis: {
                type: 'category',
                inverse: true,
                data: rows.map((row) => labels.get(row.key)),
                axisLine: { lineStyle: { color: chartTheme.axisLine } },
                axisTick: { show: false },
                axisLabel: {
                    color: chartTheme.axisText,
                    fontSize: 11,
                    width: 88,
                    overflow: 'truncate',
                },
            },
            visualMap: {
                min: 0,
                max: maximum,
                calculable: false,
                orient: 'horizontal',
                left: 'center',
                bottom: 4,
                itemWidth: 10,
                itemHeight: 84,
                textStyle: { color: chartTheme.axisText, fontSize: 10.5 },
                inRange: { color: chartTheme.heatmap },
            },
            series: [{
                name: metricLabel(payload.metric),
                type: 'heatmap',
                data: values,
                itemStyle: { borderRadius: 4, borderWidth: 2, borderColor: 'transparent' },
                emphasis: { itemStyle: { shadowBlur: 10, shadowColor: chartTheme.shadow } },
            }],
            media: [{
                query: { maxWidth: 440 },
                option: {
                    grid: { left: 72, right: 12, top: 10, bottom: 64 },
                    yAxis: { axisLabel: { width: 62 } },
                },
            }],
        }, true);
        setPanelSummary('relationMatrix', t('relations.ariaDaypartSummary', {
            rows: formatNumber(rows.length),
            cells: formatNumber(values.length),
        }));
    }

    function renderClientMatrix(payload) {
        const cm = payload.client_matrix || {};
        const clients = Array.isArray(cm.clients) ? cm.clients : [];
        const rows = Array.isArray(cm.rows) ? cm.rows : [];
        const hasValues = clients.length > 0 && selectedHasValues(rows, payload.metric);
        if (!hasValues) {
            matrixChart.clear();
            document.getElementById('relationMatrixEmptyText').textContent = t(
                payload.metric === 'listen_time'
                    ? 'relations.emptyListening'
                    : 'relations.emptyClientMatrix',
            );
            setPanelState('relationMatrix', 'empty');
            return;
        }
        setPanelState('relationMatrix', 'ready');
        const labels = displayLabels(rows);
        const values = [];
        rows.forEach((row, rowIndex) => {
            clients.forEach((clientName, colIndex) => {
                const point = (row.points || []).find((p) => p.client_name === clientName) || {};
                values.push({
                    value: [colIndex, rowIndex, metricValue(point, payload.metric)],
                    playCount: Number(point.play_count) || 0,
                    listenSec: Number(point.total_listen_sec) || 0,
                    clientName,
                    relation: row,
                    cursor: canOpenEntity(row) ? 'pointer' : 'default',
                });
            });
        });
        const maximum = Math.max(1, ...values.map((item) => Number(item.value[2]) || 0));
        matrixChart.setOption({
            ...chartTheme.base,
            animationDurationUpdate: 350,
            grid: { left: 104, right: 16, top: 10, bottom: 66 },
            tooltip: {
                ...chartTheme.base.tooltip,
                formatter: (params) => {
                    const data = params.data || {};
                    const row = data.relation || {};
                    return `<strong>${escapeHtml(labels.get(row.key) || '')}</strong><br/>`
                        + `${escapeHtml(data.clientName || '')}<br/>`
                        + formatBoth(data.playCount, data.listenSec);
                },
            },
            xAxis: {
                type: 'category',
                data: clients,
                axisLine: { lineStyle: { color: chartTheme.axisLine } },
                axisTick: { show: false },
                axisLabel: {
                    color: chartTheme.axisText,
                    fontSize: 10.5,
                    width: 72,
                    overflow: 'truncate',
                    interval: 0,
                },
            },
            yAxis: {
                type: 'category',
                inverse: true,
                data: rows.map((row) => labels.get(row.key)),
                axisLine: { lineStyle: { color: chartTheme.axisLine } },
                axisTick: { show: false },
                axisLabel: {
                    color: chartTheme.axisText,
                    fontSize: 11,
                    width: 88,
                    overflow: 'truncate',
                },
            },
            visualMap: {
                min: 0,
                max: maximum,
                calculable: false,
                orient: 'horizontal',
                left: 'center',
                bottom: 4,
                itemWidth: 10,
                itemHeight: 84,
                textStyle: { color: chartTheme.axisText, fontSize: 10.5 },
                inRange: { color: chartTheme.heatmap },
            },
            series: [{
                name: metricLabel(payload.metric),
                type: 'heatmap',
                data: values,
                itemStyle: { borderRadius: 4, borderWidth: 2, borderColor: 'transparent' },
                emphasis: { itemStyle: { shadowBlur: 10, shadowColor: chartTheme.shadow } },
            }],
            media: [{
                query: { maxWidth: 440 },
                option: {
                    grid: { left: 72, right: 12, top: 10, bottom: 66 },
                    yAxis: { axisLabel: { width: 62 } },
                },
            }],
        }, true);
        const isPipeline = getDimension() === 'client' || cm.mode === 'pipeline';
        setPanelSummary(
            'relationMatrix',
            t(isPipeline ? 'relations.ariaPipelineMatrixSummary' : 'relations.ariaClientMatrixSummary', {
                rows: formatNumber(rows.length),
                cells: formatNumber(values.length),
            }),
        );
    }

    function comparisonHasValues(rows, metric) {
        const prefix = metric === 'listen_time' ? 'total_listen_sec' : 'play_count';
        return rows.some((row) => (
            Number(row[`current_${prefix}`]) > 0 || Number(row[`previous_${prefix}`]) > 0
        ));
    }

    function formatDeltaBadge(current, previous) {
        if (previous <= 0 && current > 0) return t('relations.deltaNew');
        if (previous <= 0) return '0%';
        const pct = ((current - previous) / previous) * 100;
        if (Math.abs(pct) < 0.5) return '0%';
        return `${pct > 0 ? '+' : '−'}${Math.round(Math.abs(pct))}%`;
    }

    function renderComparison(payload) {
        const rows = Array.isArray(payload.comparison) ? payload.comparison : [];
        if (!payload.comparison_available || !comparisonHasValues(rows, payload.metric)) {
            comparisonChart.clear();
            let key = 'relations.emptyComparison';
            if (!payload.comparison_available) key = 'relations.noAllHistoryComparison';
            else if (payload.metric === 'listen_time') key = 'relations.emptyListening';
            document.getElementById('relationComparisonEmptyText').textContent = t(key);
            setPanelState('relationComparison', 'empty');
            return;
        }
        setPanelState('relationComparison', 'ready');
        const labels = displayLabels(rows);
        const currentField = payload.metric === 'listen_time'
            ? 'current_total_listen_sec'
            : 'current_play_count';
        const previousField = payload.metric === 'listen_time'
            ? 'previous_total_listen_sec'
            : 'previous_play_count';

        const maxVal = Math.max(
            1,
            ...rows.map((r) => Math.max(Number(r[currentField]) || 0, Number(r[previousField]) || 0)),
        );

        const stemData = rows.map((row, idx) => {
            const prev = Number(row[previousField]) || 0;
            const curr = Number(row[currentField]) || 0;
            return {
                value: [prev, curr, idx],
                deltaText: formatDeltaBadge(curr, prev),
                growing: curr >= prev,
                relation: row,
                cursor: canOpenEntity(row) ? 'pointer' : 'default',
            };
        });

        const prevPoints = rows.map((row, idx) => ({
            value: [Number(row[previousField]) || 0, idx],
            relation: row,
            cursor: canOpenEntity(row) ? 'pointer' : 'default',
        }));

        const currPoints = rows.map((row, idx) => ({
            value: [Number(row[currentField]) || 0, idx],
            relation: row,
            cursor: canOpenEntity(row) ? 'pointer' : 'default',
        }));

        comparisonChart.setOption({
            ...chartTheme.base,
            animationDurationUpdate: 350,
            grid: { left: 108, right: 56, top: 38, bottom: 28 },
            legend: {
                top: 0,
                data: [t('relations.previous'), t('relations.current')],
                textStyle: { color: chartTheme.axisText, fontSize: 11 },
            },
            tooltip: {
                ...chartTheme.base.tooltip,
                trigger: 'axis',
                axisPointer: { type: 'line', axis: 'y' },
                formatter: (params) => {
                    const list = Array.isArray(params) ? params : [params];
                    const row = list.find((p) => p.data?.relation)?.data?.relation;
                    if (!row) return '';
                    const delta = formatDeltaBadge(
                        Number(row[currentField]) || 0,
                        Number(row[previousField]) || 0,
                    );
                    return `<strong>${escapeHtml(labels.get(row.key) || '')}</strong> (${escapeHtml(delta)})<br/>`
                        + `${t('relations.current')}: ${formatBoth(row.current_play_count, row.current_total_listen_sec)}<br/>`
                        + `${t('relations.previous')}: ${formatBoth(row.previous_play_count, row.previous_total_listen_sec)}`;
                },
            },
            xAxis: {
                type: 'value',
                min: 0,
                boundaryGap: [0, 0.14],
                splitLine: { lineStyle: { color: chartTheme.gridLine } },
                axisLabel: {
                    color: chartTheme.axisText,
                    fontSize: 10.5,
                    formatter: payload.metric === 'listen_time'
                        ? axisDuration
                        : (value) => formatNumber(value),
                },
            },
            yAxis: {
                type: 'category',
                inverse: true,
                data: rows.map((row) => labels.get(row.key)),
                axisLine: { lineStyle: { color: chartTheme.axisLine } },
                axisTick: { show: false },
                axisLabel: {
                    color: chartTheme.axisText,
                    fontSize: 11,
                    width: 92,
                    overflow: 'truncate',
                },
            },
            series: [
                {
                    name: '__stems__',
                    type: 'custom',
                    legendHoverLink: false,
                    z: 2,
                    data: stemData,
                    renderItem: (params, api) => {
                        const prevVal = api.value(0);
                        const currVal = api.value(1);
                        const rowIdx = api.value(2);
                        const pPrev = api.coord([prevVal, rowIdx]);
                        const pCurr = api.coord([currVal, rowIdx]);
                        const meta = stemData[params.dataIndex];
                        const stroke = meta.growing
                            ? chartTheme.palette[0]
                            : colorWithAlpha(chartTheme.axisText, 0.52);
                        const rightX = Math.max(pPrev[0], pCurr[0]);
                        return {
                            type: 'group',
                            children: [
                                {
                                    type: 'line',
                                    shape: {
                                        x1: pPrev[0],
                                        y1: pPrev[1],
                                        x2: pCurr[0],
                                        y2: pCurr[1],
                                    },
                                    style: {
                                        stroke,
                                        lineWidth: 2.4,
                                    },
                                },
                                {
                                    type: 'text',
                                    style: {
                                        x: rightX + 10,
                                        y: pCurr[1],
                                        text: meta.deltaText,
                                        fill: meta.growing ? chartTheme.palette[0] : chartTheme.axisText,
                                        font: '600 10.5px "SF Mono", ui-monospace, monospace',
                                        textVerticalAlign: 'middle',
                                    },
                                },
                            ],
                        };
                    },
                },
                {
                    name: t('relations.previous'),
                    type: 'scatter',
                    symbolSize: 8,
                    z: 3,
                    itemStyle: {
                        color: chartTheme.surface || '#171e27',
                        borderColor: chartTheme.axisText,
                        borderWidth: 2,
                    },
                    data: prevPoints,
                },
                {
                    name: t('relations.current'),
                    type: 'scatter',
                    symbolSize: 10,
                    z: 4,
                    itemStyle: {
                        color: chartTheme.palette[0],
                    },
                    data: currPoints,
                },
            ],
            media: [{
                query: { maxWidth: 440 },
                option: {
                    grid: { left: 74, right: 48, top: 38, bottom: 28 },
                    yAxis: { axisLabel: { width: 62 } },
                },
            }],
        }, true);
        setPanelSummary('relationComparison', t('relations.ariaComparisonSummary', {
            rows: formatNumber(rows.length),
        }));
    }

    function render(payload) {
        lastPayload = payload;
        updateText(payload);
        renderScatter(payload);
        renderTrend(payload);
        renderMatrix(payload);
        renderComparison(payload);
        window.requestAnimationFrame(resize);
    }

    function setAllPanels(state, message) {
        ['relationScatter', 'relationTrend', 'relationMatrix', 'relationComparison'].forEach((panel) => (
            setPanelState(panel, state, message)
        ));
    }

    async function refresh({ scope = getScope() } = {}) {
        const dimension = getDimension();
        const requestGeneration = ++generation;
        if (controller) controller.abort();
        const requestController = new AbortController();
        controller = requestController;
        setAllPanels('loading');
        updateText();
        try {
            const params = new URLSearchParams(buildStatsQuery(scope));
            params.set('dimension', dimension);
            const response = await apiFetch(`/api/stats/relations?${params.toString()}`, {
                signal: requestController.signal,
            });
            if (!response.ok) throw new Error(`relations request failed (${response.status})`);
            const payload = await response.json();
            if (requestGeneration !== generation || requestController.signal.aborted) return;
            if (!payload || payload.dimension !== dimension) {
                throw new Error('relations response does not match the selected dimension');
            }
            render(payload);
        } catch (error) {
            if (isAbortError(error) || requestGeneration !== generation) return;
            console.error('Error fetching relation data:', error);
            setAllPanels('error', t('error.section'));
        } finally {
            if (requestGeneration === generation) controller = null;
        }
    }

    function cancel() {
        generation += 1;
        if (controller) controller.abort();
        controller = null;
    }

    function resize() {
        charts.forEach((chart) => {
            const dom = chart.getDom();
            if (chart.getWidth() !== dom.clientWidth || chart.getHeight() !== dom.clientHeight) {
                chart.resize();
            }
        });
    }

    function localize() {
        updateText();
        if (lastPayload) render(lastPayload);
    }

    function sync() {
        updateControls();
        updateText(null);
    }

    function updateTheme() {
        chartTheme = createThemeTokens();
        if (lastPayload) render(lastPayload);
    }

    function mount() {
        document.querySelectorAll('.relations-dimension-btn').forEach((button) => {
            button.addEventListener('click', () => {
                const dimension = button.dataset.relationsDimension;
                if (!DIMENSIONS.includes(dimension) || dimension === getDimension()) return;
                onDimensionChange(dimension);
                updateControls();
                refresh();
            });
        });
        document.querySelectorAll('.relations-pivot-btn').forEach((button) => {
            button.addEventListener('click', () => {
                const pivot = button.dataset.matrixPivot;
                if (!MATRIX_PIVOTS.includes(pivot) || pivot === matrixPivot) return;
                matrixPivot = pivot;
                updateControls();
                if (lastPayload) renderMatrix(lastPayload);
            });
        });
        updateControls();
        updateText();
    }

    return Object.freeze({
        cancel,
        localize,
        mount,
        refresh,
        resize,
        sync,
        updateTheme,
    });
}
