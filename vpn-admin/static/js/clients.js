var CLIENTS = Array.from(document.querySelectorAll('.access-key[data-client-id]')).map(function(row) {
    return {
        id: Number(row.dataset.clientId),
        name: row.dataset.name,
        type: row.dataset.type,
        config: row.dataset.config,
        csrf: getCsrfToken(),
        active: row.dataset.active === 'true',
        rx: row.dataset.rx,
        tx: row.dataset.tx,
        last: row.dataset.last,
        ip: row.dataset.ip,
        protocols: row.dataset.protocols || row.dataset.type
    };
});

var currentCsrf = "";
var POLLING_INTERVAL = 5000;
var pollingTimer = null;

function startPolling() {
    if (pollingTimer) return;
    pollingTimer = setInterval(updateStats, POLLING_INTERVAL);
}

function stopPolling() {
    if (pollingTimer) { clearInterval(pollingTimer); pollingTimer = null; }
}

async function updateStats() {
    try {
        var response = await fetch('/admin/api/clients/stats');
        if (!response.ok) return;
        var data = await response.json();
        if (!data.clients) return;

        for (var clientId in data.clients) {
            var stats = data.clients[clientId];
            var clientIndex = CLIENTS.findIndex(function(c) { return c.id == clientId; });
            if (clientIndex !== -1) {
                CLIENTS[clientIndex].active = stats.active;
                CLIENTS[clientIndex].rx = stats.rx;
                CLIENTS[clientIndex].tx = stats.tx;
                CLIENTS[clientIndex].last = stats.last_seen;
                if (stats.ip) CLIENTS[clientIndex].ip = stats.ip;
                updateClientUI(clientId, stats);
            }
        }
        sortClientRowsByActivity();

        var activeCount = data.active_count || 0;
        var totalCount = data.total_count || CLIENTS.length;
        var onlineCount = document.getElementById('onlineCount');
        if (onlineCount) onlineCount.textContent = activeCount;
    } catch (e) { console.error('[POLLING]', e); }
}

function updateClientUI(clientId, stats) {
    var rows = document.querySelectorAll('.access-key[data-client-id="' + clientId + '"]');
    rows.forEach(function(row) {
        row.dataset.active = stats.active ? 'true' : 'false';
        row.dataset.last = stats.last_seen || 'never';
        if (stats.ip) row.dataset.ip = stats.ip;
        var dot = row.querySelector('.dot');
        if (dot) { stats.active ? dot.classList.add('on') : dot.classList.remove('on'); }
        var stateLabel = row.querySelector('.client-state');
        if (stateLabel) stateLabel.textContent = stats.active ? 'подключён' : 'не подключён';
        var ipCell = row.querySelector('.client-ip-cell');
        if (ipCell && stats.ip) ipCell.textContent = stats.ip;
        var trafficCells = row.querySelectorAll('.client-traffic-cell');
        if (trafficCells.length >= 2) {
            trafficCells[0].textContent = stats.rx;
            trafficCells[1].textContent = stats.tx;
        }
        var lastCell = row.querySelector('.client-activity-cell');
        if (lastCell) lastCell.textContent = localizeActivity(stats.last_seen);
        var card = row.closest('.user-card');
        if (card) {
            var cardOnline = Boolean(card.querySelector('.access-key .dot.on'));
            card.dataset.online = cardOnline ? 'true' : 'false';
            var cardDot = card.querySelector('.user-card-status .dot');
            var cardState = card.querySelector('.user-card-state');
            if (cardDot) cardDot.classList.toggle('on', cardOnline);
            if (cardState) cardState.textContent = cardOnline ? 'в сети' : 'не в сети';
        }
    });

    var modal = document.getElementById('modal');
    if (modal && modal.classList.contains('active')) {
        var mName = document.getElementById('mName');
        var client = CLIENTS.find(function(c) { return c.id == clientId; });
        if (client && mName && mName.innerText === client.name) {
            document.getElementById('mStatus').innerText = stats.active ? 'в сети' : 'не в сети';
            document.getElementById('mStatus').style.color = stats.active ? 'var(--success)' : 'var(--danger)';
            document.getElementById('mRx').innerText = stats.rx;
            document.getElementById('mTx').innerText = stats.tx;
            document.getElementById('mLast').innerText = localizeActivity(stats.last_seen);
        }
    }
}

function activityAgeSeconds(value) {
    var text = String(value || 'never').trim();
    if (text === 'active') return 0;
    if (text === 'never') return Number.POSITIVE_INFINITY;
    var units = {second: 1, minute: 60, hour: 3600, day: 86400};
    var total = 0;
    var matched = false;
    text.replace(/(\d+)\s*(second|minute|hour|day)s?/gi, function(_, amount, unit) {
        total += Number(amount) * units[unit.toLowerCase()];
        matched = true;
        return _;
    });
    if (matched) return total;
    var timestamp = Date.parse(text.replace(' ', 'T'));
    return Number.isNaN(timestamp)
        ? Number.POSITIVE_INFINITY
        : Math.max(0, (Date.now() - timestamp) / 1000);
}

function sortClientRowsByActivity() {
    var body = document.getElementById('userAccessGrid');
    if (!body) return;
    var rows = Array.from(body.querySelectorAll('.user-card'));
    rows.sort(function(left, right) {
        var leftActive = left.dataset.online === 'true' ? 0 : 1;
        var rightActive = right.dataset.online === 'true' ? 0 : 1;
        if (leftActive !== rightActive) return leftActive - rightActive;
        return (left.dataset.search || '').localeCompare(right.dataset.search || '');
    });
    rows.forEach(function(row) { body.appendChild(row); });
}

function localizeActivity(value) {
    var text = String(value || 'never');
    if (text === 'active') return 'сейчас';
    if (text === 'never') return 'не подключался';
    return text
        .replace(/(\d+) seconds? ago/i, '$1 сек назад')
        .replace(/(\d+) minutes? ago/i, '$1 мин назад')
        .replace(/(\d+) hours? ago/i, '$1 ч назад')
        .replace(/(\d+) days? ago/i, '$1 дн назад');
}

document.addEventListener('DOMContentLoaded', function() {
    document.querySelectorAll('.client-activity-cell').forEach(function(cell) {
        cell.textContent = localizeActivity(cell.textContent.trim());
    });
    startPolling();
});

function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).catch(function() { fallbackCopy(text); });
        return true;
    }
    return fallbackCopy(text);
}

function fallbackCopy(text) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0';
    document.body.appendChild(ta);
    ta.focus(); ta.select();
    try { document.execCommand('copy'); return true; } catch(e) { return false; }
    finally { document.body.removeChild(ta); }
}

function makeConfigBlock(label, text, cssClass, copyLabel, downloadUrl, downloadName) {
    var block = document.createElement('div');
    block.className = 'config-block';

    var lbl = document.createElement('div');
    lbl.className = 'lbl';
    lbl.textContent = label;
    block.appendChild(lbl);

    var ta = document.createElement('textarea');
    ta.className = 'config-textarea' + (cssClass ? ' ' + cssClass : '');
    ta.value = text;
    ta.readOnly = true;
    ta.onclick = function() { ta.select(); };
    block.appendChild(ta);

    var actions = document.createElement('div');
    actions.className = 'block-actions';

    var copyBtn = document.createElement('button');
    copyBtn.className = 'btn btn-secondary';
    copyBtn.textContent = copyLabel;
    copyBtn.onclick = function(e) {
        e.stopPropagation();
        ta.select();
        if (copyText(text)) {
            copyBtn.textContent = 'Скопировано';
            showToast(label + ' скопировано', 'success');
            setTimeout(function() { copyBtn.textContent = copyLabel; }, 2000);
        }
    };
    actions.appendChild(copyBtn);

    if (downloadUrl) {
        var dlBtn = document.createElement('a');
        dlBtn.href = downloadUrl;
        dlBtn.download = downloadName || 'config.conf';
        dlBtn.className = 'btn btn-success';
        dlBtn.textContent = 'Скачать .conf';
        actions.appendChild(dlBtn);
    }

    block.appendChild(actions);
    return block;
}

window.openModal = function(id) {
    var client = CLIENTS.find(function(c) { return c.id == id; });
    if (!client) return;

    currentCsrf = client.csrf;
    document.getElementById('mName').innerText = client.name;

    var t = document.getElementById('mType');
    t.innerText = client.protocols || ({wireguard: 'AmneziaWG', hysteria: 'Hysteria 2', multi: 'AmneziaWG, Hysteria 2'}[client.type] || client.type);

    var s = document.getElementById('mStatus');
    s.innerText = client.active ? 'в сети' : 'не в сети';
    s.style.color = client.active ? 'var(--success)' : 'var(--danger)';

    document.getElementById('mRx').innerText = client.rx;
    document.getElementById('mTx').innerText = client.tx;
    document.getElementById('mLast').innerText = localizeActivity(client.last);

    var acts = document.getElementById('mActs');
    acts.innerHTML = '';
    var container = document.getElementById('configContainer');
    container.innerHTML = '';

    if (client.type === 'multi') {
        try { var multiData = JSON.parse(client.config); } catch(e) { var multiData = null; }
        if (multiData) {
            if (multiData.hysteria_sub_url) {
                container.appendChild(makeConfigBlock('Happ URL подписки · Hysteria 2 + VLESS / XHTTP', multiData.hysteria_sub_url, '', 'Копировать URL'));
            } else if (multiData.hysteria) {
                var hyUris = multiData.hysteria.split('\n').filter(function(u) { return u.trim().length > 0; });
                container.appendChild(makeConfigBlock('Happ-подписка · Hysteria 2 + VLESS / XHTTP (' + hyUris.length + ' маршрутов)', multiData.hysteria, '', 'Копировать подписку'));
            }
            if (multiData.amneziawg) {
                container.appendChild(makeConfigBlock('AmneziaWG конфиг', multiData.amneziawg, 'awg', 'Копировать конфиг', '/admin/client/' + client.id + '/config', client.name + '.conf'));
            }
        }
    } else if (client.type === 'hysteria') {
        var subUrl = '';
        try {
            var hyData = JSON.parse(client.config);
            if (hyData.hysteria_sub_url) subUrl = hyData.hysteria_sub_url;
            else if (hyData.sub_token) subUrl = window.location.origin + '/sub/token/' + hyData.sub_token + document.getElementById('modal').dataset.hysteriaFormat;
        } catch(e) {
            if (client.config.startsWith('http')) subUrl = client.config;
        }
        if (subUrl) {
            var parsedSubUrl = new URL(subUrl, window.location.origin);
            parsedSubUrl.searchParams.set('format', 'hysteria');
            subUrl = parsedSubUrl.toString();
        }
        if (subUrl) {
            container.appendChild(makeConfigBlock('подписка Happ · Hysteria 2 + VLESS / XHTTP', subUrl, '', 'копировать url'));
            var encryptDiv = document.createElement('div');
            encryptDiv.style.marginTop = '10px';
            var encBtn = document.createElement('button');
            encBtn.className = 'btn btn-secondary';
            encBtn.textContent = 'Зашифровать для Happ';
            encBtn.onclick = function() { encryptForHapp(subUrl, encBtn); };
            encryptDiv.appendChild(encBtn);
            container.appendChild(encryptDiv);
        } else {
            container.appendChild(makeConfigBlock('Конфигурация', client.config, '', 'Копировать'));
        }
    } else if (client.type === 'wireguard') {
        container.appendChild(makeConfigBlock('AmneziaWG конфиг', client.config, 'awg', 'Копировать конфиг', '/admin/client/' + client.id + '/config', client.name + '.conf'));
        var vpnKeyDiv = document.createElement('div');
        vpnKeyDiv.style.marginTop = '10px';
        var vpnKeyBtn = document.createElement('button');
        vpnKeyBtn.className = 'btn btn-secondary';
        vpnKeyBtn.textContent = 'Получить vpn:// ключ (AmneziaVPN)';
        vpnKeyBtn.onclick = function() { loadVpnKey(client.id, vpnKeyBtn); };
        vpnKeyDiv.appendChild(vpnKeyBtn);
        container.appendChild(vpnKeyDiv);
    } else {
        container.appendChild(makeConfigBlock('Ссылка', client.config, '', 'Копировать ссылку'));
    }

    var d = document.createElement('button');
    d.className = 'btn btn-danger';
    d.innerText = 'удалить ключ';
    d.onclick = async function(e) {
        e.stopPropagation();
        if (await confirmAction('ключ «' + client.name + '» будет удалён, подключение перестанет работать.', {acceptLabel: 'удалить ключ'})) {
            var f = document.createElement('form');
            f.method = 'POST';
            f.action = '/admin/client/delete/' + client.id;
            var tok = document.createElement('input');
            tok.type = 'hidden'; tok.name = 'csrf_token'; tok.value = currentCsrf;
            f.appendChild(tok);
            document.body.appendChild(f);
            f.submit();
        }
    };
    acts.appendChild(d);

    document.getElementById('modal').classList.add('active');
    document.body.style.overflow = 'hidden';
};

document.getElementById('mClose').onclick = function() {
    document.getElementById('modal').classList.remove('active');
    document.body.style.overflow = '';
};

document.getElementById('modal').onclick = function(e) {
    if (e.target.id === 'modal') {
        document.getElementById('modal').classList.remove('active');
        document.body.style.overflow = '';
    }
};

document.addEventListener('keydown', function(e) {
    if (e.key === 'Escape') {
        var modal = document.getElementById('modal');
        if (modal && modal.classList.contains('active')) {
            modal.classList.remove('active');
            document.body.style.overflow = '';
        }
    }
});

function toggleProfileSelector() {
    var type = document.getElementById('clientTypeSelect').value;
    var wrap = document.getElementById('awgProfileWrap');
    wrap.style.display = (type === 'wireguard') ? 'grid' : 'none';
    updateProfileHint();
}

function updateProfileHint() {
    var sel = document.getElementById('awgProfileSelect');
    var hint = document.getElementById('awgProfileHint');
    if (sel && hint) {
        var opt = sel.options[sel.selectedIndex];
        hint.textContent = opt ? (opt.getAttribute('data-desc') || '') : '';
    }
}

function generateHappCryptoLink(subUrl) {
    return 'happ://add/' + encodeURIComponent(subUrl);
}

window.encryptForHapp = function(url, btnElement) {
    if (!url) { showToast('Нет URL для шифрования', 'error'); return; }
    var btn = btnElement || (window.event && window.event.target);
    if (!btn) return;
    var originalText = btn.textContent;
    var happLink = generateHappCryptoLink(url);
    copyText(happLink);
    showToast('Ссылка Happ скопирована', 'success');
    btn.textContent = 'Скопировано';
    setTimeout(function() { btn.textContent = originalText; btn.disabled = false; }, 3000);
};

window.filterClients = function() {
    var q = document.getElementById('searchInput').value.toLowerCase();
    var typeFilter = document.getElementById('filterType').value;
    var statusFilter = document.getElementById('filterStatus').value;

    var rows = document.querySelectorAll('.user-card');
    rows.forEach(function(row) {
        var searchable = (row.getAttribute('data-search') || '').toLowerCase();
        var dot = row.querySelector('.dot');
        var show = true;
        if (q && searchable.indexOf(q) === -1) show = false;
        if (typeFilter && (row.dataset.protocols || '').toLowerCase().indexOf(typeFilter) === -1) show = false;
        if (statusFilter === 'online' && dot && !dot.classList.contains('on')) show = false;
        if (statusFilter === 'offline' && dot && dot.classList.contains('on')) show = false;
        row.style.display = show ? '' : 'none';
    });
};

window.massDelete = async function(criterion) {
    var msg = criterion === 'inactive'
        ? 'все уже отключённые ключи будут удалены из базы.'
        : 'будут удалены только ключи старше 7 дней, которыми ни разу не пользовались.';
    if (!await confirmAction(msg, {acceptLabel: 'удалить ключи'})) return;

    try {
        var csrf = getCsrfToken();
        var resp = await fetch('/admin/api/clients/mass-delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
            body: JSON.stringify({ criterion: criterion })
        });
        var data = await resp.json();
        if (resp.ok) {
            showToast('Удалено: ' + data.count + ' клиентов', 'success');
            setTimeout(function() { location.reload(); }, 1500);
        } else {
            showToast(data.error || 'Ошибка', 'error');
        }
    } catch(err) {
        showToast('Ошибка сети: ' + err.message, 'error');
    }
};

window.loadVpnKey = function(clientId, btnElement) {
    if (!btnElement) return;
    var originalText = btnElement.textContent;
    btnElement.textContent = 'Генерация...';
    btnElement.disabled = true;

    fetch('/admin/client/' + clientId + '/vpn-key')
    .then(function(r) { return r.json().then(function(data) { return {response: r, data: data}; }); })
    .then(function(result) {
        var data = result.data;
        if (result.response.status === 428 && data.step_up_url) {
            window.location.assign(data.step_up_url);
            return;
        }
        if (data && data.key) {
            var container = document.getElementById('configContainer');
            var block = makeConfigBlock('vpn:// ключ (AmneziaVPN)', data.key, '', 'Копировать ключ');
            container.appendChild(block);
            btnElement.parentElement.style.display = 'none';
            showToast('vpn:// ключ загружен', 'success');
        } else {
            showToast('Ошибка: ' + (data.error || 'не удалось получить ключ'), 'error');
            btnElement.textContent = originalText; btnElement.disabled = false;
        }
    })
    .catch(function(err) {
        showToast('Ошибка сети: ' + err.message, 'error');
        btnElement.textContent = originalText; btnElement.disabled = false;
    });
};

toggleProfileSelector();
document.getElementById('awgProfileSelect').addEventListener('change', updateProfileHint);
document.getElementById('searchInput').addEventListener('input', filterClients);
document.getElementById('filterType').addEventListener('change', filterClients);
document.getElementById('filterStatus').addEventListener('change', filterClients);
document.getElementById('clientTypeSelect').addEventListener('change', toggleProfileSelector);
document.querySelectorAll('[data-mass-delete]').forEach(function(button) {
    button.addEventListener('click', function() { massDelete(button.dataset.massDelete); });
});
document.querySelectorAll('.access-key[data-client-id]').forEach(function(row) {
    row.addEventListener('click', function() { openModal(Number(row.dataset.clientId)); });
    row.addEventListener('keydown', function(event) {
        if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            openModal(Number(row.dataset.clientId));
        }
    });
});
document.querySelectorAll('.user-card-toggle').forEach(function(toggle) {
    toggle.addEventListener('click', function() {
        var card = toggle.closest('.user-card');
        var body = card.querySelector('.user-card-body');
        var open = card.classList.toggle('is-open');
        toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
        if (open) {
            window.clearTimeout(body._v7CloseTimer);
            body.hidden = false;
            window.requestAnimationFrame(function() {
                if (card.classList.contains('is-open')) body.classList.add('is-visible');
            });
        } else {
            body.classList.remove('is-visible');
            body._v7CloseTimer = window.setTimeout(function() {
                if (!card.classList.contains('is-open')) body.hidden = true;
            }, 230);
        }
    });
});
document.querySelectorAll('[data-copy-value]').forEach(function(button) {
    button.addEventListener('click', function(event) {
        event.stopPropagation();
        if (copyText(button.dataset.copyValue)) showToast('ссылка скопирована', 'success');
    });
});
document.querySelectorAll('.proxy-revoke').forEach(function(button) {
    button.addEventListener('click', async function(event) {
        event.stopPropagation();
        if (!await confirmAction('ключ «' + button.dataset.name + '» будет отозван, подключение к прокси перестанет работать.', {acceptLabel: 'отозвать ключ'})) return;
        button.disabled = true;
        button.textContent = 'отзыв…';
        try {
            var response = await fetch('/admin/api/tg-proxies/' + button.dataset.proxyId + '/revoke', {
                method: 'POST',
                headers: {'X-CSRF-Token': getCsrfToken(), 'Content-Type': 'application/json'}
            });
            var result = await response.json().catch(function() { return {}; });
            if (!response.ok) throw new Error(result.error || 'не удалось отозвать ключ');
            showToast('прокси-ключ отозван', 'success');
            setTimeout(function() { location.reload(); }, 500);
        } catch (error) {
            button.disabled = false;
            button.textContent = 'отозвать';
            showToast(error.message, 'error');
        }
    });
});
