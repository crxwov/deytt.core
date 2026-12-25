const promoCsrf = document.querySelector('meta[name="csrf-token"]').content;
const rewardType = document.getElementById('rewardType');
const rewardValue = document.getElementById('rewardValue');
const rewardValueField = document.getElementById('rewardValueField');
const rewardTariff = document.getElementById('rewardTariff');
const rewardTariffField = document.getElementById('rewardTariffField');
const discountField = document.getElementById('discountField');
const discountPercent = document.getElementById('discountPercent');

function syncRewardField() {
    const hasTerm = ['months', 'days', 'trial_discount'].includes(rewardType.value);
    const hasTariff = ['tariff', 'trial_discount'].includes(rewardType.value);
    const hasDiscount = ['discount', 'trial_discount'].includes(rewardType.value);
    rewardValueField.hidden = !hasTerm;
    rewardValue.disabled = !hasTerm;
    rewardValue.required = hasTerm;
    rewardValue.max = ['days', 'trial_discount'].includes(rewardType.value) ? '365' : '60';
    rewardValue.previousElementSibling.textContent = ['days', 'trial_discount'].includes(rewardType.value) ? 'дней доступа' : 'месяцев доступа';
    if (rewardType.value === 'trial_discount') {
        rewardValue.value = '14';
        rewardTariff.value = 'ultra';
    }
    rewardTariffField.hidden = !hasTariff;
    rewardTariff.disabled = !hasTariff;
    rewardTariff.required = hasTariff;
    discountField.hidden = !hasDiscount;
    discountPercent.disabled = !hasDiscount;
    discountPercent.required = hasDiscount;
}

rewardType.addEventListener('change', syncRewardField);
syncRewardField();

let createInFlight = false;
document.getElementById('promoForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    if (createInFlight) return;
    createInFlight = true;
    const createButton = document.getElementById('createPromoButton');
    const form = new FormData(event.currentTarget);
    const payload = Object.fromEntries(form.entries());
    if (payload.expires_at) {
        payload.expires_at = new Date(payload.expires_at).toISOString();
    }
    createButton.disabled = true;
    createButton.textContent = 'создаём…';
    try {
        const response = await fetch('/admin/api/promos', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRF-Token': promoCsrf},
            body: JSON.stringify(payload)
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'не удалось создать промокод');
        showToast(result.message, 'success');
        setTimeout(() => location.reload(), 350);
    } catch (error) {
        showToast(error.message, 'error');
        createInFlight = false;
        createButton.disabled = false;
        createButton.textContent = 'создать промокод';
    }
});

document.querySelectorAll('.promo-toggle').forEach((button) => {
    button.addEventListener('click', async () => {
        if (button.disabled) return;
        const nextActive = button.dataset.active !== 'true';
        const accepted = await confirmAction(
            nextActive ? 'код снова станет доступен для активации.' : 'новые активации будут запрещены, история сохранится.',
            {
                title: nextActive ? 'включить промокод?' : 'приостановить промокод?',
                acceptLabel: nextActive ? 'включить' : 'приостановить'
            }
        );
        if (!accepted) return;
        button.disabled = true;
        try {
            const response = await fetch(`/admin/api/promos/${button.dataset.id}`, {
                method: 'PATCH',
                headers: {'Content-Type': 'application/json', 'X-CSRF-Token': promoCsrf},
                body: JSON.stringify({is_active: nextActive})
            });
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || 'не удалось изменить промокод');
            showToast(result.message, 'success');
            setTimeout(() => location.reload(), 350);
        } catch (error) {
            showToast(error.message, 'error');
            button.disabled = false;
        }
    });
});

document.querySelectorAll('.promo-copy').forEach((button) => {
    button.addEventListener('click', async () => {
        try {
            await navigator.clipboard.writeText(button.dataset.code);
            showToast('код скопирован', 'success');
        } catch (_) {
            showToast('не удалось скопировать код', 'error');
        }
    });
});

document.querySelectorAll('.promo-delete').forEach((button) => {
    button.addEventListener('click', async () => {
        const accepted = await confirmAction(
            `промокод ${button.dataset.code} и история его активаций будут удалены.`,
            {title: 'удалить промокод?', acceptLabel: 'удалить'}
        );
        if (!accepted || button.disabled) return;
        button.disabled = true;
        try {
            const response = await fetch(`/admin/api/promos/${button.dataset.id}`, {
                method: 'DELETE',
                headers: {'X-CSRF-Token': promoCsrf}
            });
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || 'не удалось удалить промокод');
            showToast(result.message, 'success');
            setTimeout(() => location.reload(), 350);
        } catch (error) {
            showToast(error.message, 'error');
            button.disabled = false;
        }
    });
});
