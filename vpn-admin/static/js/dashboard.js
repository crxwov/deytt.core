(function () {
    'use strict';

    var dashboard = document.querySelector('.dashboard');
    var regData = JSON.parse(dashboard.dataset.regValues || '[]');
    var regLabels = JSON.parse(dashboard.dataset.regLabels || '[]');
    var payData = JSON.parse(dashboard.dataset.payValues || '[]');
    var payLabels = JSON.parse(dashboard.dataset.payLabels || '[]');

    function shortDate(value) {
        var parts = String(value).split('-');
        return parts.length === 3 ? parts[2] + '.' + parts[1] : value;
    }

    regLabels = regLabels.map(shortDate);
    payLabels = payLabels.map(shortDate);

    function setText(id, value) {
        var node = document.getElementById(id);
        if (node && value !== undefined && value !== null) node.textContent = value;
    }

    var renderedActivitySampleAt = dashboard.dataset.usageSampledAt || '';
    var recentActivityTable = document.getElementById('recentActivityTable');
    var recentActivityState = document.getElementById('recentActivityState');
    var recentActivityInvalidated = false;

    function invalidateRecentActivity(message) {
        if (recentActivityTable) recentActivityTable.hidden = true;
        if (recentActivityState) {
            recentActivityState.hidden = false;
            recentActivityState.textContent = message;
        }
        recentActivityInvalidated = true;
    }

    function confirmRecentActivitySample(sampleAt) {
        if (!renderedActivitySampleAt || sampleAt !== renderedActivitySampleAt) {
            invalidateRecentActivity('есть более свежий снимок активности. обновите страницу, чтобы загрузить актуальный список.');
            return false;
        }
        if (recentActivityInvalidated) {
            if (recentActivityTable) recentActivityTable.hidden = false;
            if (recentActivityState && recentActivityTable) recentActivityState.hidden = true;
            recentActivityInvalidated = false;
        }
        return true;
    }

    function localizeActivity(value) {
        if (!value) return 'нет данных';
        if (String(value).toLowerCase() === 'active') return 'сейчас';
        var units = [
            [/([0-9]+)\s+days?/i, '$1 д'], [/([0-9]+)\s+hours?/i, '$1 ч'],
            [/([0-9]+)\s+minutes?/i, '$1 мин'], [/([0-9]+)\s+seconds?/i, '$1 сек']
        ];
        for (var i = 0; i < units.length; i++) {
            var match = String(value).match(units[i][0]);
            if (match) return String(value).replace(units[i][0], units[i][1]).split(',')[0].replace(/\s+ago$/i, '') + ' назад';
        }
        return value;
    }

    function localizeDuration(value) {
        return String(value)
            .replace(/\bdays?\b/gi, 'д')
            .replace(/\bhours?\b/gi, 'ч')
            .replace(/\bminutes?\b/gi, 'мин')
            .replace(/\bseconds?\b/gi, 'сек');
    }

    document.querySelectorAll('[data-activity]').forEach(function (node) {
        node.textContent = localizeActivity(node.dataset.activity);
    });

    var chartInstances = [];
    function renderCharts(windowSize) {
        var visibleRegData = regData.slice(-windowSize);
        var visibleRegLabels = regLabels.slice(-windowSize);
        var visiblePayData = payData.slice(-windowSize);
        var visiblePayLabels = payLabels.slice(-windowSize);
        var hasRegistrations = visibleRegData.some(function (value) { return Number(value) > 0; });
        var hasPayments = visiblePayData.some(function (value) { return Number(value) > 0; });
        if (!hasRegistrations) document.getElementById('regChartWrap').classList.add('is-empty');
        if (!hasPayments) document.getElementById('payChartWrap').classList.add('is-empty');
        if (typeof window.Chart === 'undefined') {
            document.querySelectorAll('.chart-container').forEach(function (node) {
                node.classList.add('is-empty');
                node.querySelector('.chart-fallback').textContent = 'график временно недоступен';
            });
            return;
        }

        var theme = getComputedStyle(document.documentElement);
        var colors = {
            text: theme.getPropertyValue('--muted').trim(), border: theme.getPropertyValue('--line').trim(),
            primary: theme.getPropertyValue('--blue').trim(), fill: theme.getPropertyValue('--blue-soft').trim(),
            money: theme.getPropertyValue('--mint').trim()
        };
        window.Chart.defaults.color = colors.text;
        window.Chart.defaults.borderColor = colors.border;
        window.Chart.defaults.font.family = "'JetBrains Mono', monospace";
        window.Chart.defaults.font.size = 9;
        var common = {
            responsive: true, maintainAspectRatio: false, interaction: { intersect: false, mode: 'index' },
            plugins: { legend: { display: false }, tooltip: { displayColors: false, padding: 9, cornerRadius: 6 } },
            scales: {
                x: { grid: { display: false }, border: { display: false }, ticks: { maxTicksLimit: 5, maxRotation: 0 } },
                y: { beginAtZero: true, border: { display: false }, ticks: { maxTicksLimit: 4, precision: 0 }, grid: { color: colors.border } }
            }
        };
        chartInstances.forEach(function(chart) { chart.destroy(); });
        chartInstances = [new window.Chart(document.getElementById('regChart'), {
            type: 'line', data: { labels: visibleRegLabels, datasets: [{ data: visibleRegData, borderColor: colors.primary, backgroundColor: colors.fill, fill: true, tension: .32, pointRadius: 0, pointHitRadius: 10, borderWidth: 2 }] }, options: common
        }), new window.Chart(document.getElementById('payChart'), {
            type: 'bar', data: { labels: visiblePayLabels, datasets: [{ data: visiblePayData, backgroundColor: colors.money, borderRadius: 3, maxBarThickness: 12 }] }, options: common
        })];
    }

    function updateMeter(id, percent) {
        var bar = document.getElementById(id);
        var value = Math.max(0, Math.min(100, Number(percent) || 0));
        if (!bar) return;
        bar.style.width = value + '%';
        bar.className = 'meter-fill ' + (value > 80 ? 'high' : value > 55 ? 'medium' : '');
    }

    async function loadDashboardStats() {
        try {
            var response = await fetch('/admin/api/dashboard/stats');
            if (!response.ok) throw new Error('dashboard ' + response.status);
            var data = await response.json();
            if (data.usage_available === false || data.active_now === null || !data.usage_sampled_at) {
                setText('activeNow', 'нет данных');
                var sampledAt = data.usage_sampled_at
                    ? new Date(data.usage_sampled_at).toLocaleTimeString('ru-RU')
                    : null;
                var usageMessage = sampledAt
                    ? 'последняя выборка в ' + sampledAt + ' · актуальность не подтверждена'
                    : 'полный актуальный снимок активности пока не сформирован';
                setText('usageSource', usageMessage);
                invalidateRecentActivity('полного актуального снимка активности нет; список скрыт, чтобы не показывать частичные данные. проверьте сбор статистики и обновите страницу.');
                var unavailableNode = document.getElementById('activeNow');
                if (unavailableNode) unavailableNode.classList.remove('live-number-pending');
                return;
            }
            confirmRecentActivitySample(data.usage_sampled_at);
            setText('activeNow', data.active_now);
            setText('usageSource', 'сборщик активности · выборка в ' + new Date(data.usage_sampled_at).toLocaleTimeString('ru-RU'));
            var activeNode = document.getElementById('activeNow');
            if (activeNode) activeNode.classList.remove('live-number-pending');
            setText('totalPeers', data.total_peers);
        } catch (error) {
            console.error('[dashboard]', error);
            setText('activeNow', 'нет данных');
            setText('usageSource', 'источник недоступен или выборка устарела');
            invalidateRecentActivity('полного актуального снимка активности нет; список скрыт, чтобы не показывать частичные данные. обновите страницу после восстановления источника.');
            var activeNode = document.getElementById('activeNow');
            if (activeNode) activeNode.classList.remove('live-number-pending');
        }
    }

    async function loadSystemStats() {
        try {
            var response = await fetch('/admin/api/system/stats');
            if (!response.ok) throw new Error('system ' + response.status);
            var data = await response.json();
            if (data.error || data.cpu_percent === undefined
                || data.ram_percent === undefined || data.disk_percent === undefined) {
                throw new Error('incomplete system snapshot');
            }
            setText('systemSource', 'сервер панели · получено в ' + new Date().toLocaleTimeString('ru-RU'));
            if (data.cpu_percent !== undefined) { setText('sysCpu', data.cpu_percent + '%'); updateMeter('sysCpuBar', data.cpu_percent); }
            if (data.ram_percent !== undefined) {
                setText('sysRam', data.ram_percent + '%'); updateMeter('sysRamBar', data.ram_percent);
                if (data.ram_used_mb !== undefined && data.ram_total_mb !== undefined) setText('sysRamDetail', (data.ram_used_mb / 1024).toFixed(1) + ' / ' + (data.ram_total_mb / 1024).toFixed(1) + ' gb');
            }
            if (data.disk_percent !== undefined) {
                var diskPercent = parseFloat(data.disk_percent) || 0;
                setText('sysDisk', String(data.disk_percent).includes('%') ? data.disk_percent : data.disk_percent + '%'); updateMeter('sysDiskBar', diskPercent);
                if (data.disk_used && data.disk_total) setText('sysDiskDetail', data.disk_used + ' / ' + data.disk_total);
            }
            if (data.uptime) setText('sysUptime', localizeDuration(String(data.uptime).replace(/^up\s+/i, '')));
            if (data.load_1 !== undefined) setText('sysLoad', 'load ' + data.load_1 + ' · ' + data.load_5 + ' · ' + data.load_15);
        } catch (error) {
            console.error('[system]', error);
            setText('systemSource', 'источник недоступен · повтор через 10 секунд');
            ['sysCpu', 'sysRam', 'sysDisk', 'sysUptime'].forEach(function(id) { setText(id, '—'); });
            ['sysRamDetail', 'sysDiskDetail', 'sysLoad'].forEach(function(id) { setText(id, 'не удалось загрузить данные'); });
        }
    }

    document.getElementById('refreshSystem').addEventListener('click', loadSystemStats);
    renderCharts(30);
    window.addEventListener('admin:themechange', function() { renderCharts(30); });
    loadDashboardStats();
    loadSystemStats();
    window.setInterval(loadDashboardStats, 10000);
    window.setInterval(loadSystemStats, 10000);
}());
