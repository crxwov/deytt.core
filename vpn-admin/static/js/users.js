function followStepUp(response, data) {
    if (response.status === 428 && data.step_up_url) {
        window.location.assign(data.step_up_url);
        return true;
    }
    return false;
}

async function blockUser(tgId) {
    if (!await confirmAction('пользователь ' + tgId + ' потеряет доступ к vpn.', {acceptLabel: 'заблокировать'})) return;
    try {
        var csrf = getCsrfToken();
        var resp = await fetch('/admin/api/users/' + tgId + '/ban', {
            method: 'POST',
            headers: { 'X-CSRF-Token': csrf }
        });
        var data = await resp.json();
        if (followStepUp(resp, data)) return;
        if (resp.ok) {
            showToast('Пользователь заблокирован', 'success');
            setTimeout(function() { location.reload(); }, 1000);
        } else {
            showToast(data.error || 'Ошибка', 'error');
        }
    } catch(err) {
        showToast('Ошибка сети: ' + err.message, 'error');
    }
}

async function unblockUser(tgId) {
    if (!await confirmAction('доступ пользователя ' + tgId + ' будет восстановлен.', {acceptLabel: 'разблокировать'})) return;
    try {
        var csrf = getCsrfToken();
        var resp = await fetch('/admin/api/users/' + tgId + '/unblock', {
            method: 'POST',
            headers: { 'X-CSRF-Token': csrf }
        });
        var data = await resp.json();
        if (followStepUp(resp, data)) return;
        if (resp.ok) {
            showToast('Пользователь разблокирован', 'success');
            setTimeout(function() { location.reload(); }, 1000);
        } else {
            showToast(data.error || 'Ошибка', 'error');
        }
    } catch(err) {
        showToast('Ошибка сети: ' + err.message, 'error');
    }
}

async function resetKeys(tgId) {
    if (!await confirmAction('все действующие ключи пользователя ' + tgId + ' перестанут работать.', {acceptLabel: 'сбросить ключи'})) return;
    try {
        var csrf = getCsrfToken();
        var resp = await fetch('/admin/api/users/' + tgId + '/reset-keys', {
            method: 'POST',
            headers: { 'X-CSRF-Token': csrf }
        });
        var data = await resp.json();
        if (followStepUp(resp, data)) return;
        if (resp.ok) {
            showToast('Ключи сброшены', 'success');
            setTimeout(function() { location.reload(); }, 1000);
        } else {
            showToast(data.error || 'Ошибка', 'error');
        }
    } catch(err) {
        showToast('Ошибка сети: ' + err.message, 'error');
    }
}

document.querySelectorAll('[data-copy-id]').forEach(function(button) {
    button.addEventListener('click', async function() {
        try {
            await navigator.clipboard.writeText(button.dataset.copyId);
            showToast('Telegram ID скопирован', 'success');
        } catch (error) {
            showToast('Не удалось скопировать Telegram ID', 'error');
        }
    });
});
var userActions = {block: blockUser, unblock: unblockUser, reset: resetKeys};
document.querySelectorAll('[data-user-action]').forEach(function(button) {
    button.addEventListener('click', function() {
        userActions[button.dataset.userAction](Number(button.dataset.tgId));
    });
});
