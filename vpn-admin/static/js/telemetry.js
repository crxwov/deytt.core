(() => {
    const form = document.getElementById("telemetryFilters");
    if (!form) return;

    const periodInput = document.getElementById("telemetryPeriod");
    const userInput = document.getElementById("telemetryUser");
    const status = document.getElementById("telemetryStatus");
    const filterError = document.getElementById("telemetryFilterError");
    let chart = null;
    let activeRequest = 0;

    const params = new URLSearchParams(window.location.search);
    if (["24h", "7d", "90d", "24m"].includes(params.get("period"))) {
        periodInput.value = params.get("period");
    }
    if (/^[1-9]\d*$/.test(params.get("tg_id") || "")) {
        userInput.value = params.get("tg_id");
    }

    function cell(row, value, className) {
        const item = document.createElement("td");
        item.textContent = value == null ? "не указано" : String(value);
        if (className) item.className = className;
        row.append(item);
        return item;
    }

    function emptyRow(body, count, message) {
        const row = document.createElement("tr");
        const item = cell(row, message, "telemetry-empty-row");
        item.colSpan = count;
        body.replaceChildren(row);
    }

    function bytes(value) {
        const amount = Number(value);
        if (!Number.isFinite(amount)) return "нет данных";
        if (amount >= 1e9) return `${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(amount / 1e9)} ГБ`;
        if (amount >= 1e6) return `${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 }).format(amount / 1e6)} МБ`;
        if (amount >= 1e3) return `${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 }).format(amount / 1e3)} КБ`;
        return `${new Intl.NumberFormat("ru-RU").format(amount)} Б`;
    }

    const dateFormatter = new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "short" });
    function date(value) {
        if (!value) return "не указано";
        const parsed = new Date(value);
        return Number.isNaN(parsed.getTime()) ? "не указано" : dateFormatter.format(parsed);
    }

    async function fetchJson(path, query) {
        const url = new URL(path, window.location.origin);
        Object.entries(query).forEach(([key, value]) => {
            if (value !== "" && value != null) url.searchParams.set(key, value);
        });
        const response = await fetch(url, {
            credentials: "same-origin",
            cache: "no-store",
            headers: { Accept: "application/json" },
        });
        const type = response.headers.get("content-type") || "";
        if (response.status === 428 && type.includes("application/json")) {
            const data = await response.json();
            if (data.step_up_url) window.location.assign(data.step_up_url);
            throw new Error("reauth");
        }
        if (response.status === 401 || response.status === 403 || !type.includes("application/json")) {
            throw new Error("reauth");
        }
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "unavailable");
        return data;
    }

    function renderSources(sources) {
        const body = document.getElementById("trafficSources");
        if (!sources.length) return emptyRow(body, 3, "за период нет записей истории");
        const rows = sources.map((source) => {
            const row = document.createElement("tr");
            cell(row, source.source_id);
            cell(row, bytes(source.rx_bytes));
            cell(row, bytes(source.tx_bytes));
            return row;
        });
        body.replaceChildren(...rows);
    }

    function showChartEmpty(message) {
        const canvas = document.getElementById("trafficChart");
        const empty = document.getElementById("trafficEmpty");
        if (chart) chart.destroy();
        chart = null;
        canvas.hidden = true;
        empty.hidden = false;
        empty.textContent = message;
    }

    function renderChart(data) {
        const canvas = document.getElementById("trafficChart");
        const summary = document.getElementById("trafficSummary");
        const points = data.series || [];
        const rxTotal = points.reduce((sum, point) => sum + Number(point.rx_bytes || 0), 0);
        const txTotal = points.reduce((sum, point) => sum + Number(point.tx_bytes || 0), 0);
        if (!points.length) {
            showChartEmpty("истории за этот период пока нет");
            summary.textContent = "история появится после накопления новых снимков";
            return;
        }

        canvas.hidden = false;
        document.getElementById("trafficEmpty").hidden = true;
        const labels = points.map((point) => new Date(point.bucket_start).toLocaleString("ru-RU"));
        const style = getComputedStyle(document.documentElement);
        const textColor = style.getPropertyValue("--muted").trim() || "#a0aaa2";
        const gridColor = style.getPropertyValue("--line").trim() || "#343d37";
        const rxColor = style.getPropertyValue("--blue").trim() || "#d99974";
        const txColor = style.getPropertyValue("--cyan").trim() || "#97bdb6";
        const datasets = [
            { label: "RX счётчика", data: points.map((point) => point.rx_bytes), borderColor: rxColor, pointRadius: 0, borderWidth: 2, tension: 0.18 },
            { label: "TX счётчика", data: points.map((point) => point.tx_bytes), borderColor: txColor, pointRadius: 0, borderWidth: 2, tension: 0.18 },
        ];
        const options = {
            responsive: true,
            maintainAspectRatio: false,
            animation: false,
            interaction: { intersect: false, mode: "index" },
            plugins: {
                legend: { display: false },
                tooltip: { callbacks: { label: (item) => `${item.dataset.label}: ${bytes(item.raw)}` } },
            },
            scales: {
                x: { grid: { display: false }, ticks: { color: textColor, maxTicksLimit: 8, maxRotation: 0 } },
                y: { beginAtZero: true, grid: { color: gridColor }, ticks: { color: textColor, callback: bytes } },
            },
        };
        if (chart) {
            chart.data.labels = labels;
            chart.data.datasets = datasets;
            chart.options = options;
            chart.update("none");
        } else if (window.Chart) {
            chart = new Chart(canvas, { type: "line", data: { labels, datasets }, options });
        } else {
            showChartEmpty("график не загрузился; обновите страницу");
        }
        summary.textContent = `сумма источников за период: RX ${bytes(rxTotal)} · TX ${bytes(txTotal)} · начало истории ${date(data.history_from)}`;
    }

    async function loadTraffic(requestId, query) {
        const freshness = document.getElementById("trafficFreshness");
        try {
            const data = await fetchJson("/admin/api/telemetry/traffic", query);
            if (requestId !== activeRequest) return true;
            renderChart(data);
            renderSources(data.sources || []);
            freshness.textContent = data.freshness.collector_fresh
                ? `снимок актуален · ${date(data.freshness.sampled_at)}`
                : `нет свежего снимка${data.freshness.sampled_at ? ` · последний ${date(data.freshness.sampled_at)}` : ""}`;
            document.getElementById("telemetryCoverage").textContent = data.history_available
                ? "График складывает счётчики источников; поток на нескольких узлах может учитываться повторно. Пустые интервалы могут означать нулевую дельту или пропуск сбора. Сравнивайте источники отдельно."
                : "Записей истории за период пока нет. История начинается после установки телеметрии; отсутствие записей не означает нулевой трафик.";
            return true;
        } catch (error) {
            if (requestId === activeRequest) {
                freshness.textContent = error.message === "reauth" ? "нужно повторно подтвердить MFA" : "источник трафика недоступен";
                showChartEmpty("источник трафика недоступен");
                document.getElementById("trafficSummary").textContent = "трафик недоступен; проверьте сборщик и базу данных, затем обновите данные";
                emptyRow(document.getElementById("trafficSources"), 3, "данные источника недоступны");
            }
            return false;
        }
    }

    function renderDevices(devices) {
        const body = document.getElementById("appDevices");
        if (!devices.length) return emptyRow(body, 3, "нет известных устройств");
        const labels = { mobile: "мобильное", desktop: "компьютерное" };
        body.replaceChildren(...devices.map((device) => {
            const row = document.createElement("tr");
            cell(row, labels[device.platform] || device.platform);
            cell(row, device.known_devices);
            cell(row, device.seen_30d);
            return row;
        }));
    }

    function renderGroups(groups) {
        const body = document.getElementById("appErrorGroups");
        if (!groups.length) return emptyRow(body, 4, "событий пока нет; это не подтверждает отсутствие ошибок у клиентов");
        body.replaceChildren(...groups.map((group) => {
            const row = document.createElement("tr");
            cell(row, `${group.platform} · ${group.version}`);
            cell(row, group.code);
            cell(row, group.count);
            cell(row, date(group.last_seen_at));
            return row;
        }));
    }

    function renderRecent(events) {
        const body = document.getElementById("recentAppErrors");
        if (!events.length) return emptyRow(body, 4, "событий пока нет");
        body.replaceChildren(...events.map((event) => {
            const row = document.createElement("tr");
            cell(row, date(event.created_at));
            const ownerCell = cell(row, "");
            const ownerLink = document.createElement("a");
            ownerLink.href = `/admin/tg-users/${encodeURIComponent(String(event.tg_id))}`;
            ownerLink.textContent = `telegram · ${event.tg_id}`;
            ownerCell.append(ownerLink);
            cell(row, `${event.platform} · ${event.version}`);
            cell(row, event.code);
            return row;
        }));
    }

    async function loadApps(requestId, query) {
        try {
            const data = await fetchJson("/admin/api/telemetry/apps", { tg_id: query.tg_id });
            if (requestId !== activeRequest) return true;
            renderDevices(data.devices || []);
            renderGroups(data.groups || []);
            renderRecent(data.recent || []);
            document.getElementById("appEventWindow").textContent = `события: последние ${data.event_retention_days} дней`;
            document.getElementById("appEventSummary").textContent = data.event_count_30d
                ? `${new Intl.NumberFormat("ru-RU").format(data.event_count_30d)} событий за 30 дней${data.first_event_at ? ` · первые ${date(data.first_event_at)}` : ""}`
                : "событий пока нет; диагностика появится после обновления клиентов ./connect";
            return true;
        } catch (error) {
            if (requestId === activeRequest) {
                const unavailable = error.message === "reauth" ? "нужно повторно подтвердить MFA" : "данные приложений недоступны";
                document.getElementById("appEventSummary").textContent = `${unavailable}; повторите запрос или проверьте базу данных`;
                emptyRow(document.getElementById("appDevices"), 3, unavailable);
                emptyRow(document.getElementById("appErrorGroups"), 4, unavailable);
                emptyRow(document.getElementById("recentAppErrors"), 4, unavailable);
            }
            return false;
        }
    }

    function safeReleaseUrl(value) {
        try {
            const url = new URL(value);
            return url.protocol === "https:" && url.hostname === "github.com"
                && url.pathname.startsWith("/crxwov/deytt.connect/releases/") ? url.href : null;
        } catch (_) {
            return null;
        }
    }

    function renderReleases(data) {
        const body = document.getElementById("releaseAssets");
        const freshness = document.getElementById("releaseFreshness");
        if (!data.available) {
            freshness.textContent = "GitHub недоступен";
            return emptyRow(body, 5, "сведения о выпусках сейчас недоступны");
        }
        freshness.textContent = `${data.stale ? "GitHub недоступен · сохранённая копия · " : "проверено · "}${date(data.checked_at)}`;
        const rows = [];
        (data.releases || []).forEach((release) => {
            if (!release.assets.length) {
                const row = document.createElement("tr");
                cell(row, `${release.tag}${release.prerelease ? " · предварительный" : ""}`);
                cell(row, "не указано");
                cell(row, "нет артефактов");
                cell(row, "не указано");
                cell(row, "не указано");
                rows.push(row);
                return;
            }
            release.assets.forEach((asset) => {
                const row = document.createElement("tr");
                cell(row, `${release.tag}${release.prerelease ? " · предварительный" : ""}`);
                cell(row, asset.platform);
                const file = cell(row, "");
                const href = safeReleaseUrl(asset.url);
                if (href) {
                    const link = document.createElement("a");
                    link.href = href;
                    link.rel = "noopener noreferrer";
                    link.textContent = asset.name;
                    file.append(link);
                } else {
                    file.textContent = asset.name;
                }
                cell(row, asset.download_count == null ? "не указан" : new Intl.NumberFormat("ru-RU").format(asset.download_count));
                cell(row, asset.digest || "не опубликован", "telemetry-digest");
                rows.push(row);
            });
        });
        if (!rows.length) return emptyRow(body, 5, "в GitHub пока нет опубликованных выпусков");
        body.replaceChildren(...rows);
    }

    async function loadReleases(requestId) {
        try {
            const data = await fetchJson("/admin/api/telemetry/releases", {});
            if (requestId === activeRequest) renderReleases(data);
            return true;
        } catch (error) {
            if (requestId === activeRequest) {
                document.getElementById("releaseFreshness").textContent = "не удалось проверить GitHub";
                emptyRow(document.getElementById("releaseAssets"), 5, "сведения о выпусках недоступны");
            }
            return false;
        }
    }

    async function refresh() {
        const tgId = userInput.value.trim();
        if (tgId && !/^[1-9]\d*$/.test(tgId)) {
            filterError.hidden = false;
            filterError.textContent = "введите положительный Telegram ID или очистите поле";
            userInput.focus();
            return;
        }
        filterError.hidden = true;
        filterError.textContent = "";
        const requestId = ++activeRequest;
        const query = { period: periodInput.value, tg_id: tgId };
        const url = new URL(window.location.href);
        url.searchParams.set("period", query.period);
        if (tgId) url.searchParams.set("tg_id", tgId);
        else url.searchParams.delete("tg_id");
        window.history.replaceState({}, "", url);
        status.textContent = "обновление источников…";
        const results = await Promise.all([
            loadTraffic(requestId, query),
            loadApps(requestId, query),
            loadReleases(requestId),
        ]);
        if (requestId !== activeRequest) return;
        status.textContent = results.every(Boolean)
            ? "источники обновлены"
            : "часть источников не ответила; состояние показано отдельно";
    }

    form.addEventListener("submit", (event) => {
        event.preventDefault();
        refresh();
    });
    window.addEventListener("popstate", () => {
        const next = new URLSearchParams(window.location.search);
        if (["24h", "7d", "90d", "24m"].includes(next.get("period"))) periodInput.value = next.get("period");
        userInput.value = /^[1-9]\d*$/.test(next.get("tg_id") || "") ? next.get("tg_id") : "";
        refresh();
    });
    const themeObserver = new MutationObserver(() => {
        if (!chart) return;
        chart.destroy();
        chart = null;
        refresh();
    });
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    refresh();
})();
