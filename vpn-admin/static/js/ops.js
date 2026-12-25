async function loadOpsStats() {
    if (!document.getElementById('opsStatus')) return;
    try {
        var resp = await fetch('/admin/api/system/stats');
        if (!resp.ok) throw new Error('stats unavailable');
        var d = await resp.json();
        document.getElementById('opsStatus').textContent = d.error ? 'warning' : 'online';
        document.getElementById('opsCpu').textContent = d.cpu_percent !== undefined ? d.cpu_percent + '%' : '—';
        document.getElementById('opsRam').textContent = d.ram_percent !== undefined ? d.ram_percent + '%' : '—';
        document.getElementById('opsDisk').textContent = d.disk_percent || '—';
        document.getElementById('opsUptime').textContent = d.uptime ? d.uptime.replace('up ', '') : '—';
        document.getElementById('opsLoad').textContent = d.load_1 ? d.load_1 + ' / ' + d.load_5 + ' / ' + d.load_15 : '—';
    } catch (e) {
        document.getElementById('opsStatus').textContent = 'offline';
        showToast('Не удалось получить системные метрики', 'error');
    }
}

async function triggerXraySync() {
    var btn = document.getElementById('syncXrayBtn');
    btn.disabled = true;
    btn.textContent = 'Запускаю...';
    try {
        var resp = await fetch('/admin/api/ops/xray-sync', {
            method: 'POST',
            headers: { 'X-CSRF-Token': getCsrfToken() }
        });
        var data = await resp.json();
        if (!resp.ok) throw new Error(data.error || 'sync failed');
        showToast(data.message || 'Синхронизация запущена', 'success');
    } catch (e) {
        showToast(e.message || 'Ошибка запуска синхронизации', 'error');
    } finally {
        btn.disabled = false;
        btn.textContent = 'запустить sync';
    }
}

async function loadHealthChecks(showResult) {
    var button = document.getElementById('healthCheckBtn');
    var list = document.getElementById('healthChecks');
    if (!button || !list) return;
    button.disabled = true;
    button.textContent = 'проверяю…';
    try {
        var response = await fetch('/admin/api/ops/health');
        var data = await response.json();
        if (!response.ok) throw new Error(data.error || 'проверка недоступна');
        list.replaceChildren();
        data.checks.forEach(function(check) {
            var row = document.createElement('div');
            row.className = 'health-check ' + check.status;
            var dot = document.createElement('span');
            dot.className = 'health-check-dot';
            var label = document.createElement('strong');
            label.textContent = check.label;
            var detail = document.createElement('span');
            detail.className = 'health-check-detail';
            detail.textContent = check.detail;
            row.append(dot, label, detail);
            list.appendChild(row);
        });
        document.getElementById('healthLatency').textContent = 'ответ за ' + data.latency_ms + ' мс · настройки не изменялись';
        var status = document.getElementById('opsStatus');
        status.className = 'status-pill' + (data.status === 'ok' ? '' : ' ' + data.status);
        status.textContent = data.status === 'ok' ? 'готов' : (data.status === 'warning' ? 'внимание' : 'ошибка');
        if (showResult) showToast(data.status === 'ok' ? 'контур отвечает штатно' : 'проверка нашла отклонения', data.status === 'ok' ? 'success' : 'warning');
    } catch (error) {
        list.textContent = 'не удалось выполнить проверку';
        if (showResult) showToast(error.message, 'error');
    } finally {
        button.disabled = false;
        button.textContent = 'проверить сейчас';
    }
}

function externalProbeDetail(target) {
    var latency = target.latency_ms === null ? '' : target.latency_ms + ' мс · ';
    var age = target.age_seconds === null ? '' : ' · ' + target.age_seconds + ' с назад';
    return latency + (target.detail || 'нет деталей') + age;
}

function externalProbeKind(kind) {
    if (kind === 'subscription') return 'реальный туннель';
    if (kind === 'tcp_tls') return 'TCP/TLS listener';
    if (kind === 'quic_version') return 'QUIC listener';
    if (kind === 'tcp') return 'TCP listener';
    return kind;
}

var externalProbeHistory = [];
var externalProbeLatencyChart = null;
var externalProbeLoading = false;
var externalProbePollTimer = null;
var externalProbeIntervalSeconds = 30;
var EXTERNAL_PROBE_HISTORY_LIMIT = 30;

function externalProbeSetText(id, value) {
    var element = document.getElementById(id);
    if (element) element.textContent = value;
}

function externalProbeStateLabel(state) {
    if (state === 'ok') return 'все цели в норме';
    if (state === 'error') return 'есть недоступные цели';
    if (state === 'warning') return 'есть предупреждения';
    if (state === 'pending') return 'нет первого отчёта';
    return 'синхронизация';
}

function externalProbeSafeState(state) {
    return ['ok', 'warning', 'error', 'pending', 'stale'].indexOf(state) !== -1 ? state : 'pending';
}

function externalProbeProtocol(target) {
    var protocol = String(target.protocol || 'неизвестно');
    if (/hysteria/i.test(protocol)) return 'Hysteria 2';
    if (/trojan/i.test(protocol)) return 'Trojan';
    if (/vless/i.test(protocol)) return 'VLESS';
    return protocol;
}

function externalProbeNumber(value) {
    return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function externalProbeMedian(values) {
    if (!values.length) return null;
    var sorted = values.slice().sort(function(a, b) { return a - b; });
    var middle = Math.floor(sorted.length / 2);
    return sorted.length % 2 ? sorted[middle] : Math.round((sorted[middle - 1] + sorted[middle]) / 2);
}

function externalProbeFormatAge(age) {
    var value = externalProbeNumber(age);
    if (value === null) return 'нет данных';
    if (value < 1) return value.toFixed(1) + ' с';
    return Math.round(value) + ' с';
}

function externalProbeEnsureChart() {
    var canvas = document.getElementById('externalProbeLatencyChart');
    if (!canvas || !window.Chart || externalProbeLatencyChart) return;
    var styles = getComputedStyle(document.documentElement);
    var textColor = styles.getPropertyValue('--text-muted').trim() || '#7e969f';
    var borderColor = styles.getPropertyValue('--border-light').trim() || 'rgba(104, 142, 153, .18)';
    externalProbeLatencyChart = new window.Chart(canvas, {
        type: 'line',
        data: {
            labels: [],
            datasets: [{
                label: 'средняя задержка',
                data: [],
                borderColor: '#46e0b1',
                backgroundColor: 'rgba(70, 224, 177, .12)',
                fill: true,
                tension: .34,
                pointRadius: 0,
                pointHoverRadius: 4,
                pointHitRadius: 14,
                borderWidth: 2
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            animation: false,
            interaction: { intersect: false, mode: 'index' },
            plugins: {
                legend: { display: false },
                tooltip: {
                    displayColors: false,
                    padding: 10,
                    cornerRadius: 8,
                    callbacks: { label: function(context) { return context.parsed.y + ' мс'; } }
                }
            },
            scales: {
                x: {
                    grid: { display: false },
                    border: { display: false },
                    ticks: { color: textColor, maxTicksLimit: 5, maxRotation: 0 }
                },
                y: {
                    beginAtZero: true,
                    border: { display: false },
                    ticks: { color: textColor, maxTicksLimit: 4, precision: 0, callback: function(value) { return value + ' мс'; } },
                    grid: { color: borderColor }
                }
            }
        }
    });
}

function externalProbeUpdateChart() {
    var empty = document.getElementById('externalProbeChartEmpty');
    externalProbeEnsureChart();
    if (!externalProbeLatencyChart) return;
    var hasPoints = externalProbeHistory.length > 0;
    externalProbeLatencyChart.data.labels = externalProbeHistory.map(function(point) { return point.label; });
    externalProbeLatencyChart.data.datasets[0].data = externalProbeHistory.map(function(point) { return point.value; });
    externalProbeLatencyChart.update('none');
    if (empty) empty.hidden = hasPoints;
    externalProbeSetText('externalProbeChartMeta', hasPoints
        ? externalProbeHistory.length + ' измерений в этой вкладке · архив 7 дней'
        : 'история собирается · архив 7 дней');
}

function externalProbeRecordHistory(targets) {
    var latencies = targets.map(function(target) { return externalProbeNumber(target.latency_ms); }).filter(function(value) { return value !== null; });
    if (!latencies.length) return;
    var average = Math.round(latencies.reduce(function(sum, value) { return sum + value; }, 0) / latencies.length);
    var now = new Date();
    externalProbeHistory.push({
        label: now.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
        value: average
    });
    if (externalProbeHistory.length > EXTERNAL_PROBE_HISTORY_LIMIT) externalProbeHistory.shift();
    externalProbeUpdateChart();
}

function externalProbeRenderProtocols(targets) {
    var container = document.getElementById('externalProbeProtocolBars');
    if (!container) return;
    container.replaceChildren();
    var groups = {};
    targets.forEach(function(target) {
        var name = externalProbeProtocol(target);
        if (!groups[name]) groups[name] = { total: 0, ok: 0, attention: 0, pending: 0, error: 0 };
        groups[name].total += 1;
        if (target.state === 'ok') groups[name].ok += 1;
        else if (target.state === 'error') groups[name].error += 1;
        else {
            groups[name].attention += 1;
            if (target.state === 'pending') groups[name].pending += 1;
        }
    });
    Object.keys(groups).sort().forEach(function(name) {
        var group = groups[name];
        var state = group.error ? 'error' : (group.pending === group.total ? 'pending' : (group.attention ? 'warning' : 'ok'));
        var row = document.createElement('div');
        row.className = 'external-bar-row';
        var head = document.createElement('div');
        head.className = 'external-bar-head';
        var label = document.createElement('span');
        label.className = 'external-bar-label';
        label.textContent = name;
        var value = document.createElement('strong');
        value.textContent = group.pending === group.total ? '—' : group.ok + '/' + group.total;
        head.append(label, value);
        var track = document.createElement('div');
        track.className = 'external-bar-track';
        var fill = document.createElement('span');
        fill.className = 'external-bar-fill state-' + state;
        fill.style.width = (group.ok ? Math.max(8, Math.round(group.ok / group.total * 100)) : 0) + '%';
        track.appendChild(fill);
        var meta = document.createElement('small');
        meta.className = 'external-bar-meta';
        meta.textContent = group.pending === group.total ? 'ждём первый отчёт' : (group.error ? group.error + ' недоступно' : (group.attention ? group.attention + ' требуют внимания' : 'все туннели отвечают'));
        row.append(head, track, meta);
        container.appendChild(row);
    });
    if (!targets.length) container.innerHTML = '<div class="external-empty-line">цели не настроены</div>';
}

function externalProbeRenderRegions(targets) {
    var container = document.getElementById('externalProbeRegionGrid');
    if (!container) return;
    container.replaceChildren();
    var groups = {};
    targets.forEach(function(target) {
        var name = String(target.server || 'неизвестно');
        if (!groups[name]) groups[name] = [];
        groups[name].push(target);
    });
    Object.keys(groups).forEach(function(name) {
        var items = groups[name];
        var error = items.some(function(target) { return target.state === 'error'; });
        var attention = items.some(function(target) { return target.state !== 'ok'; });
        var pending = items.every(function(target) { return target.state === 'pending'; });
        var state = error ? 'error' : (pending ? 'pending' : (attention ? 'warning' : 'ok'));
        var latencies = items.map(function(target) { return externalProbeNumber(target.latency_ms); }).filter(function(value) { return value !== null; });
        var card = document.createElement('div');
        card.className = 'external-region-card state-' + state;
        var top = document.createElement('div');
        top.className = 'external-region-top';
        var dot = document.createElement('span');
        dot.className = 'external-region-dot';
        var label = document.createElement('strong');
        label.textContent = name;
        top.append(dot, label);
        var count = document.createElement('span');
        count.className = 'external-region-count';
        count.textContent = pending ? '—' : items.filter(function(target) { return target.state === 'ok'; }).length + '/' + items.length;
        var meta = document.createElement('small');
        meta.textContent = pending ? 'ждём первый отчёт' : (latencies.length ? Math.round(latencies.reduce(function(sum, value) { return sum + value; }, 0) / latencies.length) + ' мс' : 'нет замеров');
        card.append(top, count, meta);
        container.appendChild(card);
    });
    if (!targets.length) container.innerHTML = '<div class="external-empty-line">регионы появятся после отчёта</div>';
}

function externalProbeRenderKpis(data, targets) {
    var total = targets.length;
    var ok = targets.filter(function(target) { return target.state === 'ok'; }).length;
    var attention = targets.filter(function(target) { return ['warning', 'pending', 'stale'].indexOf(target.state) !== -1; }).length;
    var errors = targets.filter(function(target) { return target.state === 'error'; }).length;
    var awaiting = total > 0 && targets.every(function(target) { return target.state === 'pending'; });
    externalProbeSetText('externalProbeAvailable', total && !awaiting ? Math.round(ok / total * 100) + '%' : '—');
    externalProbeSetText('externalProbeAvailabilityMeta', awaiting ? 'нет отчёта от ноутбука · ' + total + ' целей ждут проверку' : (total ? ok + ' из ' + total + ' целей · ' + (errors ? errors + ' недоступно' : (attention ? attention + ' требуют внимания' : 'без отклонений')) : 'цели не настроены'));

    var successfulLatencies = targets.filter(function(target) { return target.state === 'ok'; }).map(function(target) { return externalProbeNumber(target.latency_ms); }).filter(function(value) { return value !== null; });
    var median = externalProbeMedian(successfulLatencies);
    externalProbeSetText('externalProbeMedianLatency', median === null ? '—' : median + ' мс');
    externalProbeSetText('externalProbeLatencyMeta', successfulLatencies.length ? 'по ' + successfulLatencies.length + ' успешным туннелям' : 'нет успешных замеров');

    var fastest = targets.filter(function(target) { return target.state === 'ok' && externalProbeNumber(target.latency_ms) !== null; }).sort(function(a, b) { return a.latency_ms - b.latency_ms; })[0];
    externalProbeSetText('externalProbeFastest', fastest ? fastest.latency_ms + ' мс' : '—');
    externalProbeSetText('externalProbeFastestMeta', fastest ? fastest.server + ' · ' + fastest.label : 'нет успешных замеров');

    var ages = targets.map(function(target) { return externalProbeNumber(target.age_seconds); }).filter(function(value) { return value !== null; });
    var oldest = ages.length ? Math.max.apply(Math, ages) : null;
    externalProbeSetText('externalProbeFreshness', externalProbeFormatAge(oldest));
    externalProbeSetText('externalProbeFreshnessMeta', oldest === null ? 'ждём первый отчёт' : 'самый старый результат');

    var overall = externalProbeSafeState(data.status || (errors ? 'error' : (attention ? 'warning' : 'ok')));
    var orbit = document.getElementById('externalLiveOrbit');
    if (orbit) orbit.className = 'external-live-orbit state-' + overall;
    externalProbeSetText('externalLiveState', externalProbeStateLabel(overall));
    externalProbeSetText('externalLiveMeta', awaiting ? 'ноутбук ещё не отправил отчёт' : (total ? 'обновлено · ' + externalProbeFormatAge(oldest) + ' назад' : 'ждём первый отчёт'));
}

function externalProbeRenderEmpty(message) {
    var orbit = document.getElementById('externalLiveOrbit');
    if (orbit) orbit.className = 'external-live-orbit state-warning';
    externalProbeSetText('externalLiveState', 'нет ответа');
    externalProbeSetText('externalLiveMeta', message || 'админка не получила снимок');
    externalProbeSetText('externalProbeAvailable', '—');
    externalProbeSetText('externalProbeMedianLatency', '—');
    externalProbeSetText('externalProbeFastest', '—');
    externalProbeSetText('externalProbeFreshness', '—');
    externalProbeSetText('externalProbeAvailabilityMeta', 'нет доступных данных');
    externalProbeSetText('externalProbeLatencyMeta', 'нет доступных данных');
    externalProbeSetText('externalProbeFastestMeta', 'нет доступных данных');
    externalProbeSetText('externalProbeFreshnessMeta', 'нет доступных данных');
}

async function loadExternalProbe() {
    var list = document.getElementById('externalProbeChecks');
    var summary = document.getElementById('externalProbeSummary');
    if (!list || !summary) return;
    if (externalProbeLoading) return;
    externalProbeLoading = true;
    try {
        var response = await fetch('/admin/api/ops/external-probe', { cache: 'no-store' });
        var data = await response.json();
        if (!response.ok) throw new Error(data.error || 'внешний пробник недоступен');
        var targets = Array.isArray(data.targets) ? data.targets : [];
        externalProbeRenderKpis(data, targets);
        externalProbeRecordHistory(targets);
        externalProbeRenderProtocols(targets);
        externalProbeRenderRegions(targets);
        list.replaceChildren();
        var states = { ok: 0, warning: 0, error: 0, pending: 0, stale: 0 };
        targets.forEach(function(target) {
            states[target.state] = (states[target.state] || 0) + 1;
            var row = document.createElement('div');
            row.className = 'health-check ' + externalProbeSafeState(target.state);
            var dot = document.createElement('span');
            dot.className = 'health-check-dot';
            var label = document.createElement('strong');
            label.textContent = target.server + ' · ' + target.label;
            var detail = document.createElement('span');
            detail.className = 'health-check-detail';
            var trend = target.history_samples_3h
                ? ' · 3ч p95 ' + (target.latency_p95_3h_ms === null ? '—' : Math.round(target.latency_p95_3h_ms) + ' мс')
                    + ' · скачок ' + (target.latency_jitter_3h_ms === null ? '—' : Math.round(target.latency_jitter_3h_ms) + ' мс')
                    + ' · ошибки ' + target.history_failures_3h + '/' + target.history_samples_3h
                : ' · история 3 ч собирается';
            detail.textContent = target.protocol + ' / ' + externalProbeKind(target.kind) + ' · ' + externalProbeDetail(target) + trend;
            row.append(dot, label, detail);
            list.appendChild(row);
        });
        summary.textContent = data.status === 'pending' ? targets.length + ' целей · ждём первый отчёт от ноутбука' : targets.length + ' целей · живы: ' + states.ok + ' · внимание: ' + (states.warning + states.pending + states.stale) + ' · недоступно: ' + states.error;
    } catch (error) {
        list.textContent = 'внешний пробник пока не настроен';
        summary.textContent = 'нет доступных данных';
        externalProbeRenderEmpty('не удалось получить снимок');
    } finally {
        externalProbeLoading = false;
    }
}

function externalProbeApplyInterval(value) {
    var interval = Number(value);
    if (!Number.isFinite(interval)) interval = 30;
    interval = Math.max(15, Math.min(60, Math.round(interval)));
    externalProbeIntervalSeconds = interval;
    externalProbeSetText('externalProbeRefreshKicker', 'внешние проверки · каждые ' + interval + ' с');
    externalProbeSetText('externalProbeFreshnessMeta', 'каждые ' + interval + ' секунд');
    if (externalProbePollTimer) window.clearInterval(externalProbePollTimer);
    if (document.getElementById('externalProbeChecks')) {
        externalProbePollTimer = window.setInterval(loadExternalProbe, interval * 1000);
    }
}

async function loadExternalProbeSettings() {
    var input = document.getElementById('externalProbeInterval');
    if (!input) return;
    try {
        var response = await fetch('/admin/api/ops/external-probe/settings', { cache: 'no-store' });
        var data = await response.json();
        if (!response.ok) throw new Error(data.error || 'настройка недоступна');
        input.value = data.interval_seconds;
        externalProbeApplyInterval(data.interval_seconds);
        externalProbeSetText('externalProbeIntervalMeta', 'stale после ' + data.stale_after_seconds + ' с · ноутбук заберёт настройку автоматически');
    } catch (error) {
        externalProbeSetText('externalProbeIntervalMeta', 'не удалось получить текущий интервал');
    }
}

async function saveExternalProbeSettings() {
    var input = document.getElementById('externalProbeInterval');
    var button = document.getElementById('externalProbeIntervalSave');
    if (!input || !button) return;
    button.disabled = true;
    try {
        var response = await fetch('/admin/api/ops/external-probe/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': getCsrfToken() },
            body: JSON.stringify({ interval_seconds: Number(input.value) })
        });
        var data = await response.json();
        if (!response.ok) throw new Error(data.error || 'не удалось сохранить интервал');
        input.value = data.interval_seconds;
        externalProbeApplyInterval(data.interval_seconds);
        externalProbeSetText('externalProbeIntervalMeta', 'сохранено · stale после ' + data.stale_after_seconds + ' с · ноутбук заберёт настройку автоматически');
        showToast('интервал проверки сохранён', 'success');
        loadExternalProbe();
    } catch (error) {
        showToast(error.message || 'не удалось сохранить интервал', 'error');
    } finally {
        button.disabled = false;
    }
}

loadOpsStats();
loadHealthChecks(false);
loadExternalProbe();
setInterval(loadOpsStats, 15000);
externalProbeApplyInterval(30);
loadExternalProbeSettings();
var syncXrayButton = document.getElementById('syncXrayBtn');
if (syncXrayButton) syncXrayButton.addEventListener('click', triggerXraySync);
var healthCheckButton = document.getElementById('healthCheckBtn');
if (healthCheckButton) healthCheckButton.addEventListener('click', function() { loadHealthChecks(true); });
var externalProbeIntervalSave = document.getElementById('externalProbeIntervalSave');
if (externalProbeIntervalSave) externalProbeIntervalSave.addEventListener('click', saveExternalProbeSettings);
