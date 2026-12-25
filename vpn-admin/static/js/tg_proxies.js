const tgproxyCsrf = document.querySelector('meta[name="csrf-token"]').content;

async function tgproxyApi(method, url, payload) {
    const response = await fetch(url, {
        method,
        headers: {'Content-Type': 'application/json', 'X-CSRF-Token': tgproxyCsrf},
        body: payload === undefined ? undefined : JSON.stringify(payload),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || 'ошибка сервера');
    return result;
}

function tgproxyCopy(text) {
    if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text);
    } else {
        const area = document.createElement('textarea');
        area.value = text;
        document.body.appendChild(area);
        area.select();
        document.execCommand('copy');
        area.remove();
    }
}

function busy(button, text, on) {
    if (!button) return;
    if (on) {
        button.dataset.label = button.textContent;
        button.disabled = true;
        button.textContent = text || '…';
    } else {
        button.disabled = false;
        button.textContent = button.dataset.label || button.textContent;
    }
}

function reportDeploy(deploy) {
    if (!deploy) return;
    if (deploy.error) showToast(`конфиг не применён: ${deploy.error}`, 'error');
    else if (deploy.changed) showToast('конфиг узла обновлён', 'success');
}

document.addEventListener('click', async (event) => {
    const target = event.target.closest('button');
    if (!target) return;
    const row = target.closest('tr');
    const proxyId = row ? row.dataset.proxyId : null;
    const nodeId = row ? row.dataset.nodeId : null;

    try {
        if (target.classList.contains('link-copy')) {
            tgproxyCopy(target.dataset.link);
            showToast('ссылка скопирована', 'success');
        } else if (target.classList.contains('proxy-revoke')) {
            if (!confirm(`Отозвать ключ ${target.dataset.name}? Пользователь потеряет доступ к прокси.`)) return;
            busy(target, 'отзыв…', true);
            const result = await tgproxyApi('POST', `/admin/api/tg-proxies/${proxyId}/revoke`);
            reportDeploy(result.deploy);
            location.reload();
        } else if (target.classList.contains('proxy-restore')) {
            busy(target, 'возврат…', true);
            const result = await tgproxyApi('POST', `/admin/api/tg-proxies/${proxyId}/restore`);
            reportDeploy(result.deploy);
            location.reload();
        } else if (target.classList.contains('proxy-delete')) {
            if (!confirm(`Удалить ключ ${target.dataset.name} вместе со статистикой?`)) return;
            busy(target, 'удаление…', true);
            const result = await tgproxyApi('DELETE', `/admin/api/tg-proxies/${proxyId}`);
            reportDeploy(result.deploy);
            location.reload();
        } else if (target.classList.contains('proxy-save')) {
            const popover = target.closest('.edit-popover');
            const payload = {};
            popover.querySelectorAll('input[field]').forEach((input) => {
                payload[input.getAttribute('field')] = input.value;
            });
            busy(target, 'сохранение…', true);
            const result = await tgproxyApi('PUT', `/admin/api/tg-proxies/${proxyId}`, payload);
            reportDeploy(result.deploy);
            showToast('обновлено', 'success');
            setTimeout(() => location.reload(), 350);
        } else if (target.classList.contains('node-save')) {
            const payload = {
                server_id: parseInt(nodeId, 10),
                endpoint: row.querySelector('.node-endpoint').value.trim(),
                port: parseInt(row.querySelector('.node-port').value, 10),
                tls_domain: row.querySelector('.node-tls').value.trim(),
                enabled: true,
            };
            busy(target, 'сохранение…', true);
            const result = await tgproxyApi('POST', '/admin/api/tg-proxies/nodes', payload);
            reportDeploy(result.deploy);
            showToast('узел сохранён', 'success');
            setTimeout(() => location.reload(), 350);
        } else if (target.classList.contains('node-disable')) {
            if (!confirm('Выключить узел? Все активные ключи на нём будут отозваны.')) return;
            busy(target, 'выключение…', true);
            await tgproxyApi('POST', '/admin/api/tg-proxies/nodes', {server_id: parseInt(nodeId, 10), enabled: false});
            showToast('узел выключен, ключи отозваны', 'success');
            setTimeout(() => location.reload(), 400);
        } else if (target.classList.contains('node-bootstrap')) {
            busy(target, 'установка…', true);
            const result = await tgproxyApi('POST', `/admin/api/tg-proxies/nodes/${nodeId}/bootstrap`);
            reportDeploy(result.deploy);
            showToast('движок установлен на узел', 'success');
            setTimeout(() => location.reload(), 500);
        } else if (target.classList.contains('node-sync')) {
            busy(target, 'перезаливка…', true);
            const result = await tgproxyApi('POST', '/admin/api/tg-proxies/sync', {server_id: parseInt(nodeId, 10)});
            const first = (result.results || [])[0] || {};
            if (first.error) showToast(`ошибка: ${first.error}`, 'error');
            else showToast(first.changed ? 'конфиг перезалит' : 'конфиг уже актуален', 'success');
            setTimeout(() => location.reload(), 400);
        } else if (target.id === 'syncAllButton') {
            busy(target, 'синхронизация…', true);
            const result = await tgproxyApi('POST', '/admin/api/tg-proxies/sync', {});
            const failed = (result.results || []).filter((item) => item.error);
            showToast(failed.length ? `готово, ошибок: ${failed.length}` : 'все узлы синхронизированы', failed.length ? 'error' : 'success');
            setTimeout(() => location.reload(), 500);
        } else if (target.id === 'refreshStatsButton') {
            busy(target, 'снятие…', true);
            const result = await tgproxyApi('POST', '/admin/api/tg-proxies/stats-refresh');
            showToast(`статистика обновлена (${result.updated} ключей)`, 'success');
            setTimeout(() => location.reload(), 400);
        }
    } catch (error) {
        showToast(error.message, 'error');
        busy(target, null, false);
    }
});

// Режимы ограничены возможностями узла: с fake-TLS демон отвергает raw-рукопожатия,
// без TLS-домена нерабочими оказываются ee-ссылки.
(function bindProxyModeGuards() {
    const serverSel = document.getElementById('proxyServer');
    const modeSel = document.getElementById('proxyMode');
    if (!serverSel || !modeSel) return;
    const apply = () => {
        const opt = serverSel.selectedOptions[0];
        const tls = !opt || opt.dataset.tls === undefined || opt.dataset.tls === '1';
        for (const mode of modeSel.options) {
            if (mode.value === 'classic') mode.disabled = tls;
            if (mode.value === 'tls') mode.disabled = !tls;
        }
        if (modeSel.selectedOptions[0] && modeSel.selectedOptions[0].disabled) {
            modeSel.value = tls ? 'tls' : 'secure';
        }
    };
    serverSel.addEventListener('change', apply);
    apply();
})();

const proxyForm = document.getElementById('proxyForm');
if (proxyForm) {
    proxyForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        const button = document.getElementById('createProxyButton');
        busy(button, 'выдаём…', true);
        try {
            const form = new FormData(proxyForm);
            const payload = Object.fromEntries([...form.entries()].filter(([, v]) => v !== ''));
            const result = await tgproxyApi('POST', '/admin/api/tg-proxies', payload);
            const proxy = result.proxy;
            tgproxyCopy(proxy.link);
            reportDeploy(result.deploy);
            if (proxy.status === 'active') showToast('ключ создан — tg://ссылка скопирована', 'success');
            location.href = `/admin/tg-proxies?created=${proxy.id}`;
        } catch (error) {
            showToast(error.message, 'error');
            busy(button, null, false);
        }
    });
}
