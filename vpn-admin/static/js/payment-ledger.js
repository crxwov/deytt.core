(() => {
  const form = document.getElementById('paymentFilters');
  if (!form) return;

  const statusFilter = document.getElementById('paymentStatusFilter');
  const providerFilter = document.getElementById('paymentProviderFilter');
  const searchInput = document.getElementById('paymentQuery');
  const rows = document.getElementById('paymentRows');
  const empty = document.getElementById('paymentEmpty');
  const error = document.getElementById('paymentError');
  const status = document.getElementById('paymentStatus');
  const total = document.getElementById('paymentTotal');
  const pageLabel = document.getElementById('paymentPageLabel');
  const previous = document.getElementById('paymentPrevious');
  const next = document.getElementById('paymentNext');
  const params = new URLSearchParams(window.location.search);
  statusFilter.value = params.get('status') || 'all';
  providerFilter.value = params.get('provider') || 'all';
  searchInput.value = params.get('q') || '';
  let page = Math.max(1, Number.parseInt(params.get('page') || '1', 10) || 1);

  const labels = {
    recorded: 'начисление записано',
    needs_review: 'проверить начисление',
    unknown: 'результат неизвестен',
    reversed: 'есть отметка отмены или оспаривания',
  };
  const issues = {
    user_missing: 'пользователь не найден',
    incompatible_device_limit: 'лимит устройств не совпал',
    subscription_transition_rejected: 'условия подписки изменились',
  };

  function cell(label, value, className = '') {
    const td = document.createElement('td');
    td.dataset.label = label;
    if (className) td.className = className;
    td.textContent = value;
    return td;
  }

  function paymentRow(payment) {
    const row = document.createElement('tr');
    const user = document.createElement('td');
    user.dataset.label = 'пользователь';
    const link = document.createElement('a');
    link.className = 'payment-user-link';
    link.href = `/admin/tg-users/${encodeURIComponent(payment.tg_id)}`;
    link.textContent = payment.first_name || payment.username || String(payment.tg_id);
    user.append(link);
    if (payment.username) {
      const username = document.createElement('span');
      username.className = 'payment-user-handle';
      username.textContent = `@${payment.username}`;
      user.append(username);
    }

    const provider = payment.provider === 'platega' ? 'Platega' : 'Telegram Stars';
    const amount = payment.amount_source === 'legacy_tariff'
      ? `тариф ${payment.legacy_tariff_amount} RUB · сумма не сохранена`
      : payment.amount_source === 'legacy_stars'
        ? `${payment.paid_amount} XTR · старая запись`
        : `${payment.paid_amount} ${payment.currency || ''}`.trim();
    const paymentState = payment.status === 'reversed' ? labels.reversed : 'подтверждён';
    const entitlement = labels[payment.entitlement_status] || labels.unknown;
    const issue = issues[payment.entitlement_issue];
    row.append(
      cell('дата', payment.created_at ? new Date(payment.created_at).toLocaleString('ru-RU') : '—'),
      user,
      cell('способ · тариф', `${provider} · ${payment.tariff_code}`),
      cell('сумма', amount, 'payment-amount'),
      cell('номер транзакции', payment.transaction_id, 'payment-transaction'),
      cell('оплата', paymentState, payment.status === 'reversed' ? 'payment-state payment-state-warning' : 'payment-state'),
      cell('начисление', issue ? `${entitlement} · ${issue}` : entitlement,
        payment.entitlement_status === 'needs_review' ? 'payment-state payment-state-warning' : 'payment-state'),
    );
    return row;
  }

  function updateUrl(nextPage) {
    const query = new URLSearchParams({
      status: statusFilter.value,
      provider: providerFilter.value,
      q: searchInput.value.trim(),
      page: String(nextPage),
    });
    window.history.replaceState(null, '', `${window.location.pathname}?${query}`);
  }

  async function load(nextPage = page) {
    page = nextPage;
    updateUrl(page);
    error.hidden = true;
    empty.hidden = true;
    rows.replaceChildren();
    total.textContent = '—';
    status.textContent = 'загрузка реестра…';
    try {
      const query = new URLSearchParams(window.location.search);
      const response = await fetch(`/admin/api/payments?${query}`, {
        credentials: 'same-origin',
        headers: { Accept: 'application/json' },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'не удалось загрузить реестр');
      if (!Array.isArray(data.payments)) throw new Error('неверный ответ реестра');

      for (const payment of data.payments) rows.append(paymentRow(payment));
      empty.hidden = data.payments.length > 0;
      total.textContent = `${data.total} ${data.total === 1 ? 'запись' : 'записей'}`;
      const pages = Math.max(1, Math.ceil(data.total / data.page_size));
      page = data.page;
      pageLabel.textContent = `страница ${page} из ${pages}`;
      previous.disabled = page <= 1;
      next.disabled = page >= pages;
      status.textContent = `${data.source} · обновлено ${new Date(data.generated_at).toLocaleTimeString('ru-RU')}`;
    } catch (exception) {
      rows.replaceChildren();
      total.textContent = '—';
      pageLabel.textContent = 'данные недоступны';
      status.textContent = 'реестр не обновлён';
      error.textContent = exception.message || 'не удалось загрузить реестр платежей';
      error.hidden = false;
    }
  }

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    load(1);
  });
  previous.addEventListener('click', () => load(Math.max(1, page - 1)));
  next.addEventListener('click', () => load(page + 1));
  load(page);
})();
