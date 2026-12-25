(() => {
    const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';

    async function send(url, method, body) {
        const options = { method, headers: { 'X-CSRF-Token': csrf } };
        if (body !== undefined) {
            options.headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify(body);
        }
        const response = await fetch(url, options);
        const result = await response.json().catch(() => ({}));
        if (response.status === 428 && result.step_up_url) {
            window.location.assign(result.step_up_url);
            const error = new Error('нужно повторно подтвердить вход');
            error.stepUpRequired = true;
            throw error;
        }
        if (!response.ok) throw new Error(result.error || 'операция не выполнена');
        return result;
    }

    document.getElementById('staffForm')?.addEventListener('submit', async (event) => {
        event.preventDefault();
        const form = event.currentTarget;
        const button = form.querySelector('button[type="submit"]');
        const result = document.getElementById('staffResult');
        button.disabled = true;
        try {
            const body = Object.fromEntries(new FormData(form));
            const created = await send('/admin/api/security/staff', 'POST', body);
            result.textContent = `Логин: ${created.username}\nВременный пароль: ${created.temporary_password}\nСкопируйте пароль сейчас: он больше не будет показан. Обновите страницу после сохранения.`;
            result.hidden = false;
            form.reset();
        } catch (error) {
            if (error.stepUpRequired) return;
            result.textContent = error.message;
            result.hidden = false;
        } finally {
            button.disabled = false;
        }
    });

    document.querySelectorAll('[data-confirm-device]').forEach(form => {
        form.addEventListener('submit', async event => {
            event.preventDefault();
            if (await confirmAction('при следующем входе из этого браузера понадобится код mfa', { acceptLabel: 'отозвать доверие' })) {
                form.submit();
            }
        });
    });

    document.addEventListener('click', async (event) => {
        const revoke = event.target.closest('[data-revoke-session]');
        const revokeOthers = event.target.closest('[data-revoke-others]');
        const saveStaff = event.target.closest('[data-save-staff]');
        const resetMfa = event.target.closest('[data-reset-mfa]');
        try {
            if (revoke) {
                const row = revoke.closest('[data-session-id]');
                if (!await confirmAction('завершить выбранную сессию?')) return;
                await send(`/admin/api/security/sessions/${encodeURIComponent(row.dataset.sessionId)}/revoke`, 'POST');
                row.remove();
            } else if (revokeOthers) {
                if (!await confirmAction('завершить все остальные сессии этой учётной записи?')) return;
                await send('/admin/api/security/sessions/revoke-others', 'POST');
                window.location.reload();
            } else if (saveStaff) {
                const row = saveStaff.closest('[data-staff-id]');
                await send(`/admin/api/security/staff/${encodeURIComponent(row.dataset.staffId)}`, 'PATCH', {
                    role: row.querySelector('[data-staff-role]').value,
                    active: row.querySelector('[data-staff-active]').checked
                });
                window.location.reload();
            } else if (resetMfa) {
                const row = resetMfa.closest('[data-staff-id]');
                if (!await confirmAction('сбросить MFA? Сотрудник заново настроит подтверждение при следующем входе.')) return;
                await send(`/admin/api/security/staff/${encodeURIComponent(row.dataset.staffId)}/reset-mfa`, 'POST');
                window.location.reload();
            }
        } catch (error) {
            if (!error.stepUpRequired) showToast(error.message, 'error');
        }
    });
})();
