import { colorWithAlpha, createThemeTokens } from '../charts.js';
import { dailyAverage } from '../daily-average.js';
import {
    coverArtUrl,
    albumCoverUrl,
    escapeHtml,
    formatChangeText,
    formatRecordedDuration,
} from '../format.js';

const WEEKDAY_MESSAGE_KEYS = Object.freeze([
    'weekday.mon', 'weekday.tue', 'weekday.wed', 'weekday.thu',
    'weekday.fri', 'weekday.sat', 'weekday.sun',
]);
const HOUR_LABELS = Object.freeze(
    Array.from({ length: 24 }, (_, hour) => String(hour).padStart(2, '0')),
);

/** Own all historical summary, chart, ranking, and source rendering. */
export function createHistoricalDashboard({
    t,
    formatNumber,
    formatDuration,
    formatPreciseDuration,
    formatPlays,
    beginArrayPanel,
    setPanelState,
    setPanelSummary,
    renderSafely,
    getSourceId,
    getFirstSourceId,
    onEntitySelect,
}) {
    const playerChart = echarts.init(
        document.getElementById('playerChart'),
        null,
        { renderer: 'canvas' },
    );
    const transcodingChart = echarts.init(
        document.getElementById('transcodingChart'),
        null,
        { renderer: 'canvas' },
    );
    const hourlyChart = echarts.init(
        document.getElementById('hourlyChart'),
        null,
        { renderer: 'canvas' },
    );
    const dailyChart = echarts.init(
        document.getElementById('dailyChart'),
        null,
        { renderer: 'canvas' },
    );
    const weekdayHourChart = echarts.init(
        document.getElementById('weekdayHourChart'),
        null,
        { renderer: 'canvas' },
    );
    const charts = [
        playerChart,
        transcodingChart,
        hourlyChart,
        dailyChart,
        weekdayHourChart,
    ];
    let chartTheme = createThemeTokens();
    let chartBase = chartTheme.base;
    let colorPalette = [...chartTheme.palette];
    let lastSnapshot = null;
    let lastMetric = 'plays';

    playerChart.on('click', (params) => {
        openClientDetail(params.data?.clientName, playerChart.getDom());
    });

    function resizeDashboardCharts() {
        // resize() interrupts animations, so skip steady-state calls.
        charts.forEach((chart) => {
            const dom = chart.getDom();
            if (chart.getWidth() !== dom.clientWidth || chart.getHeight() !== dom.clientHeight) {
                chart.resize();
            }
        });
    }

    function updateTheme() {
        chartTheme = createThemeTokens();
        chartBase = chartTheme.base;
        colorPalette = [...chartTheme.palette];
        if (lastSnapshot) render(lastSnapshot, lastMetric);
    }

    function updateSummary(summary, transcoding) {
        if (!summary || typeof summary !== 'object') {
            setPanelState('summary', 'error', t('error.section'));
            return;
        }
        const transcodingRows = Array.isArray(transcoding) ? transcoding : [];
        document.getElementById('statTotalPlays').textContent = formatNumber(summary.total_plays);
        document.getElementById('statListenTime').textContent =
            Number(summary.total_plays) > 0 && summary.duration_quality === 'unknown'
                ? '—'
                : formatRecordedDuration(summary.total_listen_sec, t);
        document.getElementById('statUniqueTracks').textContent = formatNumber(summary.unique_tracks);
        document.getElementById('statTotalPlaysChange').textContent = formatChangeText(
            summary.plays_change_pct,
            { compareLabel: compareLabel() },
        );
        document.getElementById('statListenTimeChange').textContent = formatChangeText(
            summary.listen_change_pct,
            { compareLabel: compareLabel() },
        );

        const activeDays = Number(summary.active_days) || 0;
        const catalogParts = [];
        if (Number(summary.unique_artists) > 0) {
            catalogParts.push(t('summary.artistsCount', {
                count: formatNumber(summary.unique_artists),
            }));
        }
        if (Number(summary.unique_albums) > 0) {
            catalogParts.push(t('summary.albumsCount', {
                count: formatNumber(summary.unique_albums),
            }));
        }
        if (activeDays > 0) catalogParts.push(t('summary.activeDays', { count: activeDays }));
        const average = dailyAverage(summary);
        if (Number.isFinite(average)) {
            catalogParts.push(t('summary.playsPerDay', {
                count: average.toFixed(1),
            }));
        }
        document.getElementById('statActiveDays').textContent = catalogParts.join(' · ');

        const direct = transcodingRows.find((row) => row.is_transcoding === 0)?.count || 0;
        const transcoded = transcodingRows.find((row) => row.is_transcoding === 1)?.count || 0;
        const unique = document.getElementById('statUniqueTracks');
        if (direct + transcoded > 0) {
            unique.title = t('summary.uniqueDetails', {
                days: activeDays,
                ratio: Math.round((transcoded / (direct + transcoded)) * 100),
                clients: summary.client_count ?? 0,
            });
        } else {
            unique.title = activeDays > 0 ? t('summary.activeDays', { count: activeDays }) : '';
        }

        // Column 4: Listening character (completion rate / direct play / top-5 concentration)
        const charPrimaryEl = document.getElementById('statListeningCharacter');
        const charTagEl = document.getElementById('statCharacterTag');
        const charMetaEl = document.getElementById('statListeningCharacterMeta');
        const charMeterEl = document.getElementById('statCharacterMeter');
        const charFillEl = document.getElementById('statCharacterMeterFill');
        if (charPrimaryEl) {
            const completionPct = summary.completion_rate_pct != null
                ? Number(summary.completion_rate_pct)
                : Number.NaN;
            const directPct = summary.direct_play_pct != null
                ? Number(summary.direct_play_pct)
                : (direct + transcoded > 0 ? (direct / (direct + transcoded)) * 100 : Number.NaN);
            const top5Pct = summary.top5_artist_share_pct != null
                ? Number(summary.top5_artist_share_pct)
                : Number.NaN;

            let primaryRatio = Number.NaN;
            const metaParts = [];
            if (Number.isFinite(completionPct)) {
                charPrimaryEl.textContent = `${completionPct.toFixed(1)}%`;
                if (charTagEl) charTagEl.textContent = t('summary.completionLabel');
                primaryRatio = completionPct;
                if (Number.isFinite(directPct)) {
                    metaParts.push(t('summary.directPlayShort', { rate: directPct.toFixed(1) }));
                }
            } else if (Number.isFinite(directPct)) {
                charPrimaryEl.textContent = `${directPct.toFixed(1)}%`;
                if (charTagEl) charTagEl.textContent = t('label.directPlay');
                primaryRatio = directPct;
            } else {
                charPrimaryEl.textContent = '—';
                if (charTagEl) charTagEl.textContent = '';
            }
            if (Number.isFinite(top5Pct)) {
                metaParts.push(t('summary.top5ShareShort', { rate: top5Pct.toFixed(1) }));
            }
            if (charMetaEl) charMetaEl.textContent = metaParts.join(' · ');
            if (charMeterEl && charFillEl) {
                if (Number.isFinite(primaryRatio)) {
                    charMeterEl.classList.remove('hidden');
                    charFillEl.style.width = `${Math.max(0, Math.min(100, primaryRatio))}%`;
                } else {
                    charMeterEl.classList.add('hidden');
                    charFillEl.style.width = '0%';
                }
            }
        }

        setPanelState('summary', 'ready');
        setPanelSummary('summary', t('aria.summaryPlays', {
            plays: formatNumber(summary.total_plays),
            tracks: formatNumber(summary.unique_tracks),
        }));
    }

    function compareLabel() {
        return t('compare.previous');
    }

    function openClientDetail(clientName, trigger) {
        const name = String(clientName || '').trim();
        if (!name) return;
        onEntitySelect({
            type: 'client',
            name,
            id: '',
            sourceId: '',
            artist: '',
        }, trigger);
    }

    function renderPlayerChart(data) {
        const legend = document.getElementById('playerChartLegend');
        legend.replaceChildren();
        legend.classList.add('hidden');
        const rows = beginArrayPanel(
            'players',
            data,
            (items) => items.length > 0 && items.some((item) => Number(item.count) > 0),
            t('empty.clients'),
        );
        if (!rows) return;

        const table = document.createElement('table');
        table.className = 'player-legend-table';
        const caption = document.createElement('caption');
        caption.className = 'sr-only';
        caption.textContent = t('client.detailTitle');
        table.appendChild(caption);
        const header = document.createElement('tr');
        [
            t('client.name'), t('client.plays'), t('client.listeningTime'),
            t('client.averagePlay'), t('client.transcodingRate'),
        ].forEach((label, index) => {
            const cell = document.createElement('th');
            cell.scope = 'col';
            cell.textContent = label;
            if (index >= 3) cell.classList.add('hide-mobile');
            header.appendChild(cell);
        });
        const thead = document.createElement('thead');
        thead.appendChild(header);
        table.appendChild(thead);
        const tbody = document.createElement('tbody');
        rows.forEach((item) => {
            const row = document.createElement('tr');
            const name = document.createElement('td');
            name.className = 'client-cell';
            const clientName = String(item.client_name || '').trim();
            const displayName = clientName || t('label.unknownClient');
            name.title = displayName;
            if (clientName) {
                const button = document.createElement('button');
                button.type = 'button';
                button.className = 'client-detail-button';
                button.textContent = displayName;
                button.setAttribute('aria-label', t('entity.openLabel', {
                    name: displayName,
                    summary: `${t('label.play')} ${formatPlays(item.count)} · ${t('label.listening')} ${formatDuration(item.total_listen_sec)}`,
                }));
                button.addEventListener('click', () => openClientDetail(clientName, button));
                name.appendChild(button);
            } else {
                name.textContent = displayName;
            }
            const count = document.createElement('td');
            count.textContent = formatNumber(item.count);
            const total = document.createElement('td');
            total.textContent = formatDuration(item.total_listen_sec);
            const average = document.createElement('td');
            average.className = 'hide-mobile';
            average.textContent = formatPreciseDuration(item.average_listen_sec);
            const transcode = document.createElement('td');
            transcode.className = 'hide-mobile';
            const rate = item.transcoding_rate_pct == null
                ? Number.NaN
                : Number(item.transcoding_rate_pct);
            transcode.textContent = Number.isFinite(rate) ? `${rate.toFixed(1)}%` : '—';
            row.append(name, count, total, average, transcode);
            tbody.appendChild(row);
        });
        table.appendChild(tbody);
        legend.appendChild(table);
        legend.classList.remove('hidden');

        // Client × Signal Path Horizontal Stacked Bar (zero circular pie charts)
        const chartRows = rows.slice(0, 6);
        const categories = chartRows.map((item) => item.client_name || t('label.unknownClient'));
        const directColor = colorPalette[2];
        const transcodedColor = colorPalette[4];
        const hasAnyTranscoded = chartRows.some((item) => (Number(item.transcoded_count) || 0) > 0);

        const directSeriesData = chartRows.map((item) => {
            const totalCount = Number(item.count) || 0;
            const transcodedCount = Math.max(
                0,
                Math.min(totalCount, Number(item.transcoded_count) || 0),
            );
            const directCount = Math.max(0, totalCount - transcodedCount);
            return {
                value: directCount,
                totalCount,
                transcodedCount,
                listenSec: Number(item.total_listen_sec) || 0,
                clientName: item.client_name || '',
                cursor: item.client_name ? 'pointer' : 'default',
                itemStyle: {
                    color: directColor,
                    borderColor: chartTheme.pieSeparator,
                    borderWidth: 1,
                    borderRadius: transcodedCount > 0 ? [3, 0, 0, 3] : [3, 3, 3, 3],
                },
            };
        });

        const transcodedSeriesData = chartRows.map((item) => {
            const totalCount = Number(item.count) || 0;
            const transcodedCount = Math.max(
                0,
                Math.min(totalCount, Number(item.transcoded_count) || 0),
            );
            const directCount = Math.max(0, totalCount - transcodedCount);
            return {
                value: transcodedCount,
                totalCount,
                transcodedCount,
                listenSec: Number(item.total_listen_sec) || 0,
                clientName: item.client_name || '',
                cursor: item.client_name ? 'pointer' : 'default',
                itemStyle: {
                    color: transcodedColor,
                    borderColor: chartTheme.pieSeparator,
                    borderWidth: 1,
                    borderRadius: directCount > 0 ? [0, 3, 3, 0] : [3, 3, 3, 3],
                },
            };
        });

        const series = [{
            name: t('label.directPlay'),
            type: 'bar',
            stack: 'client_signal',
            barMaxWidth: 14,
            itemStyle: {
                color: directColor,
                borderColor: chartTheme.pieSeparator,
                borderWidth: 1,
            },
            data: directSeriesData,
        }];
        if (hasAnyTranscoded) {
            series.push({
                name: t('label.transcoded'),
                type: 'bar',
                stack: 'client_signal',
                barMaxWidth: 14,
                itemStyle: {
                    color: transcodedColor,
                    borderColor: chartTheme.pieSeparator,
                    borderWidth: 1,
                },
                data: transcodedSeriesData,
            });
        }

        playerChart.setOption({
            ...chartBase,
            animationDurationUpdate: 400,
            color: [directColor, transcodedColor],
            legend: {
                show: hasAnyTranscoded,
                top: 0,
                right: 0,
                itemWidth: 10,
                itemHeight: 8,
                textStyle: { color: chartTheme.axisText, fontSize: 10.5 },
            },
            grid: {
                left: 102,
                right: 14,
                top: hasAnyTranscoded ? 24 : 8,
                bottom: 22,
            },
            tooltip: {
                ...chartBase.tooltip,
                trigger: 'axis',
                axisPointer: { type: 'shadow' },
                formatter: (params) => {
                    const list = Array.isArray(params) ? params : [params];
                    const first = list[0];
                    if (!first) return '';
                    const rowMeta = first.data || {};
                    const lines = [
                        `<strong>${escapeHtml(first.axisValue || first.name || '')}</strong>`,
                        `${t('label.play')} ${formatPlays(rowMeta.totalCount ?? first.value)} · ${formatDuration(rowMeta.listenSec)}`,
                    ];
                    list.forEach((entry) => {
                        if (Number(entry.value) > 0) {
                            lines.push(`${entry.marker}${escapeHtml(entry.seriesName)}: ${formatPlays(entry.value)}`);
                        }
                    });
                    return lines.join('<br/>');
                },
            },
            xAxis: {
                type: 'value',
                min: 0,
                splitNumber: 3,
                splitLine: { lineStyle: { color: chartTheme.gridLine } },
                axisLabel: { color: chartTheme.axisText, fontSize: 10.5, hideOverlap: true },
            },
            yAxis: {
                type: 'category',
                inverse: true,
                data: categories,
                axisLine: { lineStyle: { color: chartTheme.axisLine } },
                axisTick: { show: false },
                axisLabel: {
                    color: chartTheme.axisText,
                    fontSize: 11,
                    width: 94,
                    overflow: 'truncate',
                },
            },
            series,
            media: [{
                query: { maxWidth: 360 },
                option: {
                    grid: { left: 68, right: 10 },
                    yAxis: { axisLabel: { width: 60 } },
                },
            }],
        }, true);

        setPanelSummary('players', t('aria.clientsSummary', {
            count: formatNumber(rows.length),
            top: rows[0].client_name || t('source.unknown'),
            plays: formatNumber(rows[0].count),
        }));
    }

    function renderTranscodingChart(data) {
        const rows = beginArrayPanel(
            'transcoding',
            data,
            (items) => items.length > 0 && items.some((item) => Number(item.count) > 0),
            t('empty.transcoding'),
        );
        if (!rows) return;
        const totalCount = Math.max(
            1,
            rows.reduce((sum, item) => sum + (Number(item.count) || 0), 0),
        );
        let cursorPct = 0;
        const transformed = rows.map((item) => {
            const count = Number(item.count) || 0;
            const sharePct = (count / totalCount) * 100;
            const startPct = cursorPct;
            cursorPct = Math.min(100, cursorPct + sharePct);
            const isUnknown = item.is_transcoding === null || item.is_transcoding === undefined;
            const isTranscoded = !isUnknown && Boolean(item.is_transcoding);
            const color = isUnknown
                ? colorPalette[7]
                : (isTranscoded ? colorPalette[4] : colorPalette[2]);
            const playsPct = item.plays_pct != null
                ? Number(item.plays_pct)
                : Number(sharePct.toFixed(1));
            const listenPct = item.listen_sec_pct != null ? Number(item.listen_sec_pct) : playsPct;
            return {
                name: isUnknown
                    ? t('label.unknownTranscoding')
                    : (isTranscoded ? t('label.transcoded') : t('label.directPlay')),
                value: [startPct, cursorPct, count],
                count,
                playsPct,
                listenPct,
                listenSec: Number(item.total_listen_sec) || 0,
                color,
            };
        });

        const segmentCount = transformed.length;
        const visibleLabels = segmentCount >= 3 ? transformed.slice(0, 2) : transformed;
        const labelGraphics = visibleLabels.map((seg, idx) => {
            const isRightAligned = visibleLabels.length === 2 && idx === 1;
            const pctText = `${Number(seg.playsPct).toFixed(1)}%`;
            const text = `${seg.name} ${pctText}`;
            const position = isRightAligned
                ? { right: 2, bottom: 2 }
                : { left: 2, bottom: 2 };
            return {
                type: 'group',
                ...position,
                children: [
                    {
                        type: 'circle',
                        shape: { cx: 4, cy: 6, r: 3.5 },
                        style: { fill: seg.color },
                    },
                    {
                        type: 'text',
                        style: {
                            x: 12,
                            y: 6,
                            text,
                            fill: chartTheme.axisText,
                            font: '500 11px "SF Mono", ui-monospace, monospace',
                            textVerticalAlign: 'middle',
                        },
                    },
                ],
            };
        });

        transcodingChart.setOption({
            ...chartBase,
            animationDurationUpdate: 350,
            grid: { left: 2, right: 2, top: 8, bottom: 28 },
            xAxis: { type: 'value', min: 0, max: 100, show: false },
            yAxis: { type: 'category', data: ['signal'], show: false },
            tooltip: {
                ...chartBase.tooltip,
                trigger: 'item',
                formatter: (params) => {
                    const item = params.data || {};
                    return `${escapeHtml(params.name || '')}<br/>`
                        + `${t('label.play')} ${formatPlays(item.count)} (${item.playsPct ?? 0}%)<br/>`
                        + `${t('label.listening')} ${formatDuration(item.listenSec)} (${item.listenPct ?? 0}%)`;
                },
            },
            graphic: labelGraphics,
            series: [{
                name: t('label.play'),
                type: 'custom',
                cursor: 'default',
                data: transformed,
                renderItem: (params, api) => {
                    const start = api.coord([api.value(0), 0]);
                    const end = api.coord([api.value(1), 0]);
                    const rawWidth = end[0] - start[0];
                    if (rawWidth <= 0) return null;
                    const gap = segmentCount > 1 && params.dataIndex < segmentCount - 1 ? 3 : 0;
                    const width = Math.max(3, rawWidth - gap);
                    const barHeight = 16;
                    const isFirst = params.dataIndex === 0;
                    const isLast = params.dataIndex === segmentCount - 1;
                    const r = [
                        isFirst ? 5 : 2,
                        isLast ? 5 : 2,
                        isLast ? 5 : 2,
                        isFirst ? 5 : 2,
                    ];
                    return {
                        type: 'rect',
                        shape: {
                            x: start[0],
                            y: start[1] - barHeight / 2,
                            width,
                            height: barHeight,
                            r,
                        },
                        style: {
                            fill: transformed[params.dataIndex].color,
                        },
                    };
                },
            }],
        }, true);

        setPanelSummary('transcoding', t('aria.transcodingSummary', {
            direct: formatNumber(rows.find((item) => item.is_transcoding === 0)?.count || 0),
            transcoded: formatNumber(rows.find((item) => item.is_transcoding === 1)?.count || 0),
            unknown: formatNumber(rows.find((item) => item.is_transcoding == null)?.count || 0),
        }));
    }

    function renderHourlyChart(hourlyData, clientHourly) {
        const clientSeries = Array.isArray(clientHourly?.series) ? clientHourly.series : [];
        const hasClientStream = clientSeries.length > 0 && clientSeries.some(
            (entry) => Array.isArray(entry.hourly) && entry.hourly.some((v) => Number(v) > 0),
        );

        if (hasClientStream) {
            setPanelState('hourly', 'ready');
            // Place "Other" first at the quiet baseline so primary clients float clearly above.
            const ordered = [
                ...clientSeries.filter((s) => s.is_other),
                ...clientSeries.filter((s) => !s.is_other),
            ];
            let paletteIdx = 0;
            const series = ordered.map((entry) => {
                const isOther = Boolean(entry.is_other);
                const color = isOther
                    ? colorWithAlpha(chartTheme.axisText, 0.55)
                    : colorPalette[paletteIdx++ % colorPalette.length];
                const hourlyVals = Array.from({ length: 24 }, (_, h) => Number(entry.hourly?.[h]) || 0);
                const listenVals = Array.from(
                    { length: 24 },
                    (_, h) => Number(entry.hourly_listen_sec?.[h]) || 0,
                );
                return {
                    name: isOther ? t('relations.other') : (entry.client_name || t('label.unknownClient')),
                    type: 'line',
                    stack: 'client_hourly',
                    smooth: 0.36,
                    showSymbol: false,
                    symbol: 'circle',
                    symbolSize: 6,
                    emphasis: { focus: 'series' },
                    itemStyle: { color },
                    lineStyle: { width: isOther ? 1.25 : 1.75, color },
                    areaStyle: {
                        color: {
                            type: 'linear',
                            x: 0,
                            y: 0,
                            x2: 0,
                            y2: 1,
                            colorStops: [
                                { offset: 0, color: colorWithAlpha(color, isOther ? 0.16 : 0.32) },
                                { offset: 1, color: colorWithAlpha(color, 0.03) },
                            ],
                        },
                    },
                    data: hourlyVals.map((val, hour) => ({
                        value: val,
                        listenSec: listenVals[hour],
                    })),
                };
            });

            const directHourly = Array.isArray(clientHourly.direct_hourly)
                ? clientHourly.direct_hourly
                : [];
            const transcodedHourly = Array.isArray(clientHourly.transcoded_hourly)
                ? clientHourly.transcoded_hourly
                : [];

            hourlyChart.setOption({
                ...chartBase,
                animationDurationUpdate: 400,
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
                grid: { left: 40, right: 14, top: 36, bottom: 28 },
                tooltip: {
                    ...chartBase.tooltip,
                    trigger: 'axis',
                    formatter: (params) => {
                        const list = Array.isArray(params) ? params : [params];
                        if (!list.length) return '';
                        const hourIdx = Number(list[0].dataIndex);
                        const totalHourPlays = list.reduce((s, p) => s + (Number(p.value) || 0), 0);
                        const lines = [
                            `<strong>${HOUR_LABELS[hourIdx] || list[0].axisValue}:00</strong> · ${formatPlays(totalHourPlays)}`,
                        ];
                        [...list].reverse().forEach((point) => {
                            const val = Number(point.value) || 0;
                            if (val <= 0) return;
                            const listen = Number(point.data?.listenSec) || 0;
                            const durPart = listen > 0 ? ` · ${formatDuration(listen)}` : '';
                            lines.push(`${point.marker}${escapeHtml(point.seriesName)}: ${formatPlays(val)}${durPart}`);
                        });
                        const dir = Number(directHourly[hourIdx]) || 0;
                        const trn = Number(transcodedHourly[hourIdx]) || 0;
                        if (dir + trn > 0) {
                            lines.push(
                                `<span style="opacity:0.78">${t('label.directPlay')} ${formatNumber(dir)} · ${t('label.transcoded')} ${formatNumber(trn)}</span>`,
                            );
                        }
                        return lines.join('<br/>');
                    },
                },
                xAxis: {
                    type: 'category',
                    boundaryGap: false,
                    data: HOUR_LABELS,
                    axisLine: { lineStyle: { color: chartTheme.axisLine } },
                    axisLabel: { color: chartTheme.axisText, fontSize: 11, hideOverlap: true },
                    axisTick: { show: false },
                },
                yAxis: {
                    type: 'value',
                    min: 0,
                    splitLine: { lineStyle: { color: chartTheme.gridLine } },
                    axisLabel: { color: chartTheme.axisText, fontSize: 11 },
                },
                series,
            }, true);

            const totalsByHour = Array.from({ length: 24 }, (_, hour) => ({
                hour,
                count: clientSeries.reduce((sum, s) => sum + (Number(s.hourly?.[hour]) || 0), 0),
            }));
            const peak = totalsByHour.reduce(
                (best, bucket) => (bucket.count > best.count ? bucket : best),
                totalsByHour[0],
            );
            setPanelSummary('hourly', t('aria.hourlySummary', {
                hour: formatNumber(peak.hour),
                plays: formatNumber(peak.count),
            }));
            return;
        }

        // Graceful fallback when client_hourly is absent: smooth area curve (no bar histogram!)
        const rows = beginArrayPanel(
            'hourly',
            hourlyData,
            (items) => items.length > 0 && items.some((item) => Number(item.count) > 0),
            t('empty.hourly'),
        );
        if (!rows) return;
        const buckets = Array.from({ length: 24 }, (_, hour) => {
            const found = rows.find((item) => Number(item.hour) === hour);
            return { hour, count: found ? Number(found.count) : 0 };
        });
        hourlyChart.setOption({
            ...chartBase,
            animationDurationUpdate: 400,
            color: [colorPalette[0]],
            grid: { left: 40, right: 16, top: 18, bottom: 28 },
            tooltip: {
                ...chartBase.tooltip,
                trigger: 'axis',
                formatter: (params) => {
                    const point = params[0];
                    return `${point.axisValue} ${t('label.hour')}<br/>${t('label.play')} ${formatPlays(point.data)}`;
                },
            },
            xAxis: {
                type: 'category',
                boundaryGap: false,
                data: HOUR_LABELS,
                axisLine: { lineStyle: { color: chartTheme.axisLine } },
                axisLabel: { color: chartTheme.axisText, fontSize: 11, hideOverlap: true },
                axisTick: { show: false },
            },
            yAxis: {
                type: 'value',
                min: 0,
                splitLine: { lineStyle: { color: chartTheme.gridLine } },
                axisLabel: { color: chartTheme.axisText, fontSize: 11 },
            },
            series: [{
                name: t('metric.plays'),
                type: 'line',
                smooth: 0.36,
                showSymbol: false,
                symbol: 'circle',
                symbolSize: 6,
                cursor: 'default',
                data: buckets.map((bucket) => bucket.count),
                itemStyle: { color: colorPalette[0] },
                lineStyle: { width: 2, color: colorPalette[0] },
                areaStyle: {
                    color: {
                        type: 'linear',
                        x: 0,
                        y: 0,
                        x2: 0,
                        y2: 1,
                        colorStops: [
                            { offset: 0, color: colorWithAlpha(colorPalette[0], 0.34) },
                            { offset: 1, color: colorWithAlpha(colorPalette[0], 0.03) },
                        ],
                    },
                },
            }],
        }, true);
        const peak = buckets.reduce(
            (best, bucket) => (bucket.count > best.count ? bucket : best),
            buckets[0],
        );
        setPanelSummary('hourly', t('aria.hourlySummary', {
            hour: formatNumber(peak.hour),
            plays: formatNumber(peak.count),
        }));
    }

    function renderDailyChart(data) {
        const rows = beginArrayPanel(
            'daily',
            data,
            (items) => items.length > 0 && items.some((item) => Number(item.count) > 0),
            t('empty.daily'),
        );
        if (!rows) return;
        const sorted = [...rows].sort((a, b) => String(a.date).localeCompare(String(b.date)));
        const dates = sorted.map((item) => item.date);
        const counts = sorted.map((item) => Number(item.count));
        dailyChart.setOption({
            ...chartBase,
            animationDurationUpdate: 400,
            color: [colorPalette[2]],
            grid: { left: 40, right: 14, top: 16, bottom: 28 },
            tooltip: {
                ...chartBase.tooltip,
                trigger: 'axis',
                formatter: (params) => {
                    const point = params[0];
                    return `${point.axisValue}<br/>${t('label.play')} ${formatPlays(point.data)}`;
                },
            },
            xAxis: {
                type: 'category',
                boundaryGap: false,
                data: dates,
                axisLine: { lineStyle: { color: chartTheme.axisLine } },
                axisLabel: { color: chartTheme.axisText, fontSize: 11, hideOverlap: true },
                axisTick: { show: false },
            },
            yAxis: {
                type: 'value',
                min: 0,
                splitLine: { lineStyle: { color: chartTheme.gridLine } },
                axisLabel: { color: chartTheme.axisText, fontSize: 11 },
            },
            series: [{
                name: t('metric.plays'),
                type: 'line',
                cursor: 'default',
                smooth: 0.36,
                showSymbol: counts.length <= 14,
                symbol: 'circle',
                symbolSize: 5,
                data: counts,
                lineStyle: { width: 2 },
                areaStyle: {
                    color: {
                        type: 'linear',
                        x: 0,
                        y: 0,
                        x2: 0,
                        y2: 1,
                        colorStops: [
                            { offset: 0, color: chartTheme.areaGradient[0] },
                            { offset: 1, color: chartTheme.areaGradient[1] },
                        ],
                    },
                },
            }],
        }, true);
        setPanelSummary('daily', t('aria.dailySummary', {
            days: formatNumber(sorted.filter((item) => Number(item.count) > 0).length),
            plays: formatNumber(Math.max(0, ...counts)),
        }));
    }

    function heatmapRamp() {
        return chartTheme.heatmap;
    }

    function renderWeekdayHourChart(data) {
        const rows = beginArrayPanel(
            'heatmap',
            data,
            (items) => items.some((item) => Number(item.count) > 0),
            t('empty.heatmap'),
        );
        if (!rows) return;
        const points = rows.map((item) => [
            Number(item.hour),
            Number(item.weekday),
            Number(item.count) || 0,
        ]);
        const maxCount = Math.max(1, ...points.map((point) => point[2]));
        const weekdayLabels = WEEKDAY_MESSAGE_KEYS.map((key) => t(key));
        weekdayHourChart.setOption({
            ...chartBase,
            animationDurationUpdate: 400,
            tooltip: {
                ...chartBase.tooltip,
                formatter: (params) => {
                    const [hour, weekday, count] = params.value;
                    return `${weekdayLabels[weekday] || '?'} ${String(hour).padStart(2, '0')}:00<br/>${t('label.play')} ${formatPlays(count)}`;
                },
            },
            grid: { left: 46, right: 12, top: 12, bottom: 58 },
            xAxis: {
                type: 'category',
                data: HOUR_LABELS,
                splitArea: { show: false },
                axisLine: { lineStyle: { color: chartTheme.axisLine } },
                axisLabel: { color: chartTheme.axisText, fontSize: 10.5, hideOverlap: true },
                axisTick: { show: false },
            },
            yAxis: {
                type: 'category',
                data: weekdayLabels,
                inverse: true,
                splitArea: { show: false },
                axisLine: { lineStyle: { color: chartTheme.axisLine } },
                axisLabel: { color: chartTheme.axisText, fontSize: 11, hideOverlap: true },
                axisTick: { show: false },
            },
            visualMap: {
                min: 0,
                max: maxCount,
                calculable: false,
                orient: 'horizontal',
                left: 'center',
                bottom: 0,
                itemWidth: 10,
                itemHeight: 86,
                textStyle: { color: chartTheme.axisText, fontSize: 10.5 },
                inRange: { color: heatmapRamp() },
            },
            series: [{
                name: t('metric.plays'),
                type: 'heatmap',
                cursor: 'default',
                data: points,
                label: { show: false },
                itemStyle: { borderRadius: 4, borderWidth: 2, borderColor: 'transparent' },
                emphasis: { itemStyle: { shadowBlur: 10, shadowColor: chartTheme.shadow } },
            }],
        }, true);
        const peak = rows.reduce(
            (best, item) => (Number(item.count) > Number(best.count) ? item : best),
            rows[0],
        );
        setPanelSummary('heatmap', t('aria.heatmapSummary', {
            weekday: weekdayLabels[Number(peak.weekday)] || String(peak.weekday),
            hour: formatNumber(peak.hour),
            plays: formatNumber(peak.count),
        }));
    }

    function createRankingFallback(text) {
        const fallback = document.createElement('span');
        fallback.className = 'ranking-cover ranking-cover-fallback';
        fallback.setAttribute('aria-hidden', 'true');
        fallback.textContent = String(text || '?').trim().charAt(0).toUpperCase() || '?';
        return fallback;
    }

    function createCoverImage({ sourceId, id, album, artist, className, onError }) {
        if (!sourceId || (!id && !album)) return null;
        const image = document.createElement('img');
        image.className = className;
        image.loading = 'lazy';
        image.decoding = 'async';
        image.alt = '';
        image.src = id
            ? coverArtUrl({
                sourceId,
                id,
                size: 300,
                album: album || '',
                artist: artist || '',
            })
            : albumCoverUrl({ sourceId, album, artist });
        image.addEventListener('error', onError
            ? () => onError(image)
            : () => image.remove());
        return image;
    }

    function buildRankingSecondary(panel, item) {
        const parts = [];
        if (panel === 'artists') {
            if (Number(item.unique_tracks) > 0) {
                parts.push(t('ranking.tracksCount', { count: formatNumber(item.unique_tracks) }));
            }
        } else if (panel === 'albums') {
            if (item.artist) parts.push(String(item.artist));
            if (Number(item.unique_tracks) > 0) {
                parts.push(t('ranking.tracksCount', { count: formatNumber(item.unique_tracks) }));
            }
        } else if (panel === 'tracks') {
            if (item.artist) parts.push(String(item.artist));
            if (item.album) parts.push(String(item.album));
        }
        return parts.join(' · ');
    }

    function renderRankingList({
        containerId,
        panel,
        data,
        labelKey,
        barClass,
        ariaLabel,
        metric,
        sourceId,
    }) {
        const container = document.getElementById(containerId);
        container.replaceChildren();
        container.setAttribute('role', 'list');
        container.setAttribute('aria-label', ariaLabel);
        const emptyKey = panel === 'artists'
            ? 'empty.artists'
            : panel === 'albums'
                ? 'empty.albums'
                : 'empty.tracks';
        const rows = beginArrayPanel(
            panel,
            data,
            (items) => items.length > 0 && items.some((item) => (
                Number(item.value) > 0
                || Number(item.count) > 0
                || Number(item.total_listen_sec) > 0
            )),
            t(emptyKey),
        );
        if (!rows) return;
        const maxValue = Math.max(1, ...rows.map((item) => Number(item.value) || 0));
        const summaryTotal = metric === 'listen_time'
            ? Number(lastSnapshot?.summary?.total_listen_sec) || 0
            : Number(lastSnapshot?.summary?.total_plays) || 0;

        rows.forEach((item, index) => {
            const value = Number(item.value) || 0;
            const count = Number(item.count) || 0;
            const totalListenSec = Number(item.total_listen_sec) || 0;
            const percentage = Math.max(0, Math.min(100, Math.round((value / maxValue) * 100)));
            const labelValue = item[labelKey] != null ? String(item[labelKey]) : '';
            const secondaryText = buildRankingSecondary(panel, item);
            const isLead = index === 0;

            const listItem = document.createElement('div');
            listItem.className = 'ranking-list-item';
            listItem.setAttribute('role', 'listitem');
            const row = document.createElement('button');
            row.type = 'button';
            row.className = isLead ? 'ranking-row is-lead' : 'ranking-row';

            const rank = document.createElement('div');
            rank.className = 'ranking-rank stat-value';
            rank.setAttribute('aria-hidden', 'true');
            rank.textContent = String(index + 1).padStart(2, '0');

            const label = document.createElement('div');
            label.className = 'ranking-label';
            label.title = secondaryText ? `${labelValue} — ${secondaryText}` : labelValue;
            const labelHead = document.createElement('div');
            labelHead.className = 'ranking-label-head';
            const primaryLabel = document.createElement('span');
            primaryLabel.className = 'ranking-label-primary';
            primaryLabel.textContent = labelValue || '-';
            labelHead.appendChild(primaryLabel);
            label.appendChild(labelHead);
            let finalSecondary = secondaryText;
            if (isLead && summaryTotal > 0 && value > 0) {
                const sharePct = Math.min(100, (value / summaryTotal) * 100);
                if (sharePct >= 1) {
                    finalSecondary = secondaryText
                        ? `${secondaryText} · ${sharePct.toFixed(1)}%`
                        : `${sharePct.toFixed(1)}%`;
                }
            }
            if (finalSecondary) {
                const secondaryLabel = document.createElement('span');
                secondaryLabel.className = 'ranking-label-secondary';
                secondaryLabel.textContent = finalSecondary;
                label.appendChild(secondaryLabel);
            }

            const cover = createCoverImage({
                sourceId: item.source_id || sourceId,
                id: panel === 'albums'
                    ? (item.cover_art_id || item.album_id)
                    : panel === 'tracks'
                        ? (item.cover_art_id || item.album_id || item.track_id)
                        : (item.cover_art_id || item.artist_id),
                album: panel === 'albums'
                    ? item.album
                    : panel === 'tracks'
                        ? (item.album || '')
                        : '',
                artist: item.artist,
                className: 'ranking-cover',
                onError: (image) => image.replaceWith(createRankingFallback(labelValue)),
            });

            const barCell = document.createElement('div');
            barCell.className = 'ranking-bar-cell';
            barCell.setAttribute('aria-hidden', 'true');
            const track = document.createElement('div');
            track.className = 'ranking-track';
            const bar = document.createElement('div');
            bar.className = `ranking-bar ${barClass}`;
            bar.style.width = `${percentage}%`;
            track.appendChild(bar);
            barCell.appendChild(track);

            const countCell = document.createElement('div');
            countCell.className = 'ranking-count stat-value';
            const ariaSummary = metric === 'listen_time'
                ? `${t('label.listening')} ${formatDuration(value)} · ${formatPlays(count)}`
                : `${t('label.play')} ${formatPlays(count)} · ${formatDuration(totalListenSec)}`;
            countCell.setAttribute('aria-label', `${labelValue || '-'} · ${ariaSummary}`);
            const primary = document.createElement('div');
            primary.className = 'ranking-count-primary';
            primary.textContent = metric === 'listen_time'
                ? formatDuration(value)
                : formatPlays(count);
            const secondary = document.createElement('div');
            secondary.className = 'ranking-count-secondary';
            secondary.textContent = metric === 'listen_time'
                ? formatPlays(count)
                : formatDuration(totalListenSec);
            countCell.append(primary, secondary);

            row.setAttribute('aria-label', t('entity.openLabel', {
                name: labelValue || '-',
                summary: ariaSummary,
            }));
            row.addEventListener('click', () => onEntitySelect(
                panel === 'tracks'
                    ? {
                        type: 'track',
                        name: labelValue,
                        id: item.track_id || '',
                        sourceId: item.source_id || sourceId || '',
                        artist: item.artist || '',
                        album: item.album || '',
                    }
                    : {
                        type: panel === 'artists' ? 'artist' : 'album',
                        name: labelValue,
                        id: panel === 'artists' ? item.artist_id : item.album_id,
                        sourceId: panel === 'albums' ? (item.source_id || sourceId) : '',
                        artist: panel === 'albums' ? (item.artist || '') : '',
                    },
                row,
            ));
            row.append(rank, cover || createRankingFallback(labelValue), label, barCell, countCell);
            listItem.appendChild(row);
            container.appendChild(listItem);
        });
        setPanelSummary(panel, t('aria.rankingSummary', {
            count: formatNumber(rows.length),
            top: String(rows[0][labelKey] || ''),
        }));
    }

    function renderTopArtistsChart(data, metric) {
        renderRankingList({
            containerId: 'topArtistsChart',
            panel: 'artists',
            data,
            labelKey: 'artist',
            barClass: 'ranking-bar-artists',
            ariaLabel: t(metric === 'listen_time' ? 'aria.artistsByTime' : 'aria.artistsByPlays'),
            metric,
            sourceId: getSourceId() || getFirstSourceId(),
        });
    }

    function renderTopAlbumsChart(data, metric) {
        renderRankingList({
            containerId: 'topAlbumsChart',
            panel: 'albums',
            data,
            labelKey: 'album',
            barClass: 'ranking-bar-albums',
            ariaLabel: t(metric === 'listen_time' ? 'aria.albumsByTime' : 'aria.albumsByPlays'),
            metric,
            sourceId: getSourceId() || getFirstSourceId(),
        });
    }

    function renderTopTracksChart(data, metric) {
        renderRankingList({
            containerId: 'topTracksChart',
            panel: 'tracks',
            data: data === undefined ? [] : data,
            labelKey: 'title',
            barClass: 'ranking-bar-tracks',
            ariaLabel: t(metric === 'listen_time' ? 'aria.tracksByTime' : 'aria.tracksByPlays'),
            metric,
            sourceId: getSourceId() || getFirstSourceId(),
        });
    }

    function renderServerSourceBreakdown(data) {
        const container = document.getElementById('serverSourceBreakdown');
        container.replaceChildren();
        const rows = beginArrayPanel(
            'sources',
            data,
            (items) => items.length > 0,
            t('source.empty'),
        );
        if (!rows) return;
        rows.forEach((item) => {
            const row = document.createElement('div');
            row.className = 'source-breakdown-row';
            const name = document.createElement('span');
            name.className = 'source-breakdown-name';
            name.textContent = item.source_name || item.source_id || t('source.unknown');
            name.title = name.textContent;
            const count = document.createElement('span');
            count.className = 'source-breakdown-count stat-value';
            count.textContent = formatPlays(item.count);
            const duration = document.createElement('span');
            duration.className = 'source-breakdown-duration stat-value';
            duration.textContent = formatDuration(item.total_listen_sec);
            row.append(name, count, duration);
            container.appendChild(row);
        });
        setPanelSummary('sources', t('aria.sourcesSummary', {
            count: formatNumber(rows.length),
        }));
    }

    function render(snapshot, metric = 'plays') {
        lastSnapshot = snapshot;
        lastMetric = metric;
        renderSafely('summary', () => updateSummary(snapshot.summary, snapshot.transcoding));
        renderSafely('players', () => renderPlayerChart(snapshot.players));
        renderSafely('transcoding', () => renderTranscodingChart(snapshot.transcoding));
        renderSafely('hourly', () => renderHourlyChart(snapshot.hourly, snapshot.client_hourly));
        renderSafely('daily', () => renderDailyChart(snapshot.daily));
        renderSafely('heatmap', () => renderWeekdayHourChart(snapshot.heatmap));
        renderSafely('artists', () => renderTopArtistsChart(snapshot.top_artists, metric));
        renderSafely('albums', () => renderTopAlbumsChart(snapshot.top_albums, metric));
        renderSafely('tracks', () => renderTopTracksChart(snapshot.top_tracks, metric));
        renderSafely('sources', () => renderServerSourceBreakdown(snapshot.servers));
    }

    return Object.freeze({ render, resize: resizeDashboardCharts, updateTheme });
}
