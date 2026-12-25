function getCsrf() {
    return document.getElementById('csrfToken').value;
}

document.getElementById('addProfileForm').addEventListener('submit', async function(e) {
    e.preventDefault();

    var configStr = document.getElementById('configJson').value;
    try {
        JSON.parse(configStr);
    } catch(err) {
        showToast('Невалидный JSON в config', 'error');
        return;
    }

    try {
        var resp = await fetch('/admin/api/profiles', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRF-Token': getCsrf()
            },
            body: JSON.stringify({
                protocol: document.getElementById('protocol').value,
                name: document.getElementById('name').value,
                display_name: document.getElementById('displayName').value,
                description: document.getElementById('description').value,
                config_json: configStr,
                port: parseInt(document.getElementById('port').value)
            })
        });

        var data = await resp.json();
        if (resp.ok && data.id) {
            showToast('Профиль создан', 'success');
            setTimeout(function() { location.reload(); }, 1000);
        } else {
            showToast(data.error || 'Ошибка создания', 'error');
        }
    } catch(err) {
        showToast('Ошибка сети: ' + err.message, 'error');
    }
});

window.toggleProfile = async function(id, currentActive) {
    try {
        var resp = await fetch('/admin/api/profiles/' + id, {
            method: 'PUT',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRF-Token': getCsrf()
            },
            body: JSON.stringify({ is_active: !currentActive })
        });

        var data = await resp.json();
        if (resp.ok) {
            showToast(!currentActive ? 'Профиль включён' : 'Профиль отключён', 'success');
            setTimeout(function() { location.reload(); }, 1000);
        } else {
            showToast(data.error || 'Ошибка', 'error');
        }
    } catch(err) {
        showToast('Ошибка сети: ' + err.message, 'error');
    }
};

window.deleteProfile = async function(btn) {
    var id = btn.getAttribute('data-profile-id');
    var name = btn.getAttribute('data-profile-name');
    if (!await confirmAction('профиль «' + name + '» будет удалён. новые ключи больше не смогут его использовать.', {acceptLabel: 'удалить профиль'})) return;

    try {
        var resp = await fetch('/admin/api/profiles/' + id, {
            method: 'DELETE',
            headers: { 'X-CSRF-Token': getCsrf() }
        });

        var data = await resp.json();
        if (resp.ok) {
            showToast('Профиль удалён', 'success');
            setTimeout(function() { location.reload(); }, 1000);
        } else {
            showToast(data.error || 'Ошибка удаления', 'error');
        }
    } catch(err) {
        showToast('Ошибка сети: ' + err.message, 'error');
    }
};

document.querySelectorAll('.profile-toggle').forEach(function(button) {
    button.addEventListener('click', function() {
        toggleProfile(Number(button.dataset.profileId), button.dataset.active === 'true');
    });
});
document.querySelectorAll('.profile-delete').forEach(function(button) {
    button.addEventListener('click', function() { deleteProfile(button); });
});
