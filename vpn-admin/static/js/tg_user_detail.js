var TG_ID = Number(document.querySelector('.page-header').dataset.tgId);

function followStepUp(response, data) {
    if (response.status === 428 && data.step_up_url) {
        window.location.assign(data.step_up_url);
        return true;
    }
    return false;
}

async function blockUser() {
    if (!await confirmAction('пользователь потеряет доступ к vpn.', {acceptLabel: 'заблокировать'})) return;
    try {
        var csrf = getCsrfToken();
        var resp = await fetch('/admin/api/users/' + TG_ID + '/ban', {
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

async function unblockUser() {
    if (!await confirmAction('доступ пользователя будет восстановлен.', {acceptLabel: 'разблокировать'})) return;
    try {
        var csrf = getCsrfToken();
        var resp = await fetch('/admin/api/users/' + TG_ID + '/unblock', {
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

async function resetKeys() {
    if (!await confirmAction('все действующие ключи пользователя перестанут работать.', {acceptLabel: 'сбросить ключи'})) return;
    try {
        var csrf = getCsrfToken();
        var resp = await fetch('/admin/api/users/' + TG_ID + '/reset-keys', {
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

async function attachClient(event) {
    event.preventDefault();
    var select = document.getElementById('attach-client-id');
    var clientId = select ? parseInt(select.value, 10) : 0;
    if (!clientId) return;
    try {
        var resp = await fetch('/admin/api/users/' + TG_ID + '/attach-client', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRF-Token': getCsrfToken()
            },
            body: JSON.stringify({ client_id: clientId })
        });
        var data = await resp.json();
        if (followStepUp(resp, data)) return;
        if (resp.ok) {
            showToast(data.message || 'ключ привязан', 'success');
            setTimeout(function() { location.reload(); }, 700);
        } else {
            showToast(data.error || 'не удалось привязать ключ', 'error');
        }
    } catch(err) {
        showToast('ошибка сети: ' + err.message, 'error');
    }
}

async function forgetUser() {
    if (!await confirmAction('ключи будут отключены, токен и состояние сброшены. историю действий мы сохраним.', {acceptLabel: 'забыть пользователя'})) return;
    try {
        var csrf = getCsrfToken();
        var resp = await fetch('/admin/api/tg-users/' + TG_ID + '/forget', {
            method: 'POST',
            headers: { 'X-CSRF-Token': csrf }
        });
        var data = await resp.json();
        if (followStepUp(resp, data)) return;
        if (resp.ok) {
            showToast('пользователь забыт', 'success');
            setTimeout(function() { window.location.href = '/admin/users'; }, 1000);
        } else {
            showToast(data.error || 'Ошибка', 'error');
        }
    } catch(err) {
        showToast('Ошибка сети: ' + err.message, 'error');
    }
}

async function setHappDevice(deviceId, action) {
    var revoke = action === 'revoke';
    var prompt = revoke
        ? 'устройство потеряет доступ после обновления подписки Happ; действующее соединение не оборвётся.'
        : 'устройство снова сможет получать подписку Happ, если лимит устройств не исчерпан.';
    if (!await confirmAction(prompt, {acceptLabel: revoke ? 'отозвать устройство' : 'восстановить устройство'})) return;
    try {
        var resp = await fetch('/admin/api/tg-users/' + TG_ID + '/happ-devices/' + deviceId + '/' + action, {
            method: 'POST', headers: { 'X-CSRF-Token': getCsrfToken() }
        });
        var data = await resp.json();
        if (followStepUp(resp, data)) return;
        if (!resp.ok) {
            showToast(data.error || 'не удалось изменить доступ устройства', 'error');
            return;
        }
        showToast(revoke ? 'устройство будет отозвано при следующем обновлении подписки' : 'устройство восстановлено', 'success');
        setTimeout(function() { location.reload(); }, 700);
    } catch (error) {
        showToast('ошибка сети: ' + error.message, 'error');
    }
}

var userActions = {
    block: blockUser,
    unblock: unblockUser,
    reset: resetKeys,
    forget: forgetUser
};
document.querySelectorAll('[data-user-action]').forEach(function(button) {
    button.addEventListener('click', userActions[button.dataset.userAction]);
});
document.querySelectorAll('[data-happ-device-action]').forEach(function(button) {
    button.addEventListener('click', function() {
        setHappDevice(Number(button.dataset.deviceId), button.dataset.happDeviceAction);
    });
});
var attachClientForm = document.getElementById('attachClientForm');
if (attachClientForm) attachClientForm.addEventListener('submit', attachClient);
