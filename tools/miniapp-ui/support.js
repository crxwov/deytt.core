const MIN_TICKET_LENGTH = 20;
const SUPPORT_URL = "https://t.me/deytt_support";

const COPY = {
  ru: {
    title: "поддержка",
    refresh: "обновить",
    history: "мои обращения",
    selectTicket: "выбрать обращение",
    loading: "загружаем переписку…",
    noTicket: "здесь появится переписка с поддержкой",
    ticketOpen: "обращение открыто",
    ticketClosed: "обращение закрыто",
    ticketUnknown: "обращение",
    newTitle: "новое обращение",
    category: "тема обращения",
    bug: "сообщить об ошибке",
    key: "не работает подключение",
    other: "другой вопрос",
    protocol: "протокол",
    awg: "amneziawg",
    happ: "happ",
    details: "опиши вопрос",
    create: "отправить обращение",
    reply: "сообщение",
    send: "отправить",
    close: "закрыть обращение",
    closeConfirm: "Закрыть это обращение? Продолжить переписку в нём будет нельзя.",
    cancel: "отмена",
    direct: "написать напрямую",
    user: "вы",
    support: "поддержка",
    none: "пока нет сообщений",
    error: "не удалось загрузить переписку — попробуй обновить",
    tooShort: "добавь ещё немного деталей",
    detailsShort: "для этой темы нужно не меньше 20 символов",
    rateLimited: "слишком много сообщений — подожди и попробуй снова",
    sessionExpired: "сессия истекла — открой кабинет заново",
    blocked: "доступ к аккаунту ограничен",
    channelRequired: "сначала подпишись на канал бота",
    ticketNotOpen: "обращение уже закрыто или недоступно",
    ticketNotFound: "обращение больше недоступно — обнови список",
    notRegistered: "сначала создай аккаунт через бота",
    generic: "не удалось выполнить действие — попробуй снова",
    sending: "отправляем…",
    closing: "закрываем…",
  },
  en: {
    title: "support",
    refresh: "refresh",
    history: "my requests",
    selectTicket: "choose a request",
    loading: "loading conversation…",
    noTicket: "your support conversation will appear here",
    ticketOpen: "conversation open",
    ticketClosed: "conversation closed",
    ticketUnknown: "conversation",
    newTitle: "new request",
    category: "request topic",
    bug: "report a bug",
    key: "connection is not working",
    other: "another question",
    protocol: "protocol",
    awg: "amneziawg",
    happ: "happ",
    details: "describe the issue",
    create: "send request",
    reply: "message",
    send: "send",
    close: "close conversation",
    closeConfirm: "Close this conversation? You will not be able to continue it.",
    cancel: "cancel",
    direct: "message support directly",
    user: "you",
    support: "support",
    none: "no messages yet",
    error: "could not load the conversation — try refreshing",
    tooShort: "please add a little more detail",
    detailsShort: "this topic requires at least 20 characters",
    rateLimited: "too many messages — wait a bit and try again",
    sessionExpired: "session expired — reopen the cabinet",
    blocked: "account access is restricted",
    channelRequired: "join the bot channel first",
    ticketNotOpen: "this conversation is closed or unavailable",
    ticketNotFound: "this conversation is no longer available — refresh the list",
    notRegistered: "create an account through the bot first",
    generic: "could not complete the action — try again",
    sending: "sending…",
    closing: "closing…",
  },
};

function responseError(response, text) {
  const code = response && response.data && response.data.error;
  if (code === "too_short") return text.tooShort;
  if (code === "details_too_short") return text.detailsShort;
  if (code === "rate_limited") return text.rateLimited;
  if (code === "session_expired") return text.sessionExpired;
  if (code === "blocked") return text.blocked;
  if (code === "channel_required") return text.channelRequired;
  if (code === "ticket_not_open") return text.ticketNotOpen;
  if (code === "ticket_not_found") return text.ticketNotFound;
  if (code === "not_registered") return text.notRegistered;
  return text.generic;
}

function formatMessageDate(value, locale) {
  if (!value) return "";
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "";
  return date.toLocaleString(locale, {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function renderMessage(message, esc, text, locale) {
  const isUser = message.sender === "user";
  const sender = isUser ? text.user : text.support;
  const time = formatMessageDate(message.created_at, locale);
  return '<article class="support-message ' + (isUser ? "is-user" : "is-support") + '" aria-label="' + esc(sender) + '">' +
    '<div class="support-message-meta"><span>' + esc(sender) + '</span>' +
    (time ? '<time datetime="' + esc(message.created_at) + '">' + esc(time) + "</time>" : "") +
    '</div><p dir="auto">' + esc(message.text) + "</p></article>";
}

export function renderSupportView({ panel, api, esc, ru, toast, confirm, openUrl }) {
  if (!panel || !panel.isConnected) return;

  const text = COPY[ru ? "ru" : "en"];
  const locale = ru ? "ru-RU" : "en-GB";
  let busy = false;
  let thread = { ticket: null, messages: [] };
  let tickets = [];
  let selectedTicketId = null;
  let confirmingClose = false;

  panel.innerHTML = '<section class="cabin-view is-active support-thread" aria-labelledby="support-title">' +
    '<div class="support-thread-head"><div><p class="card-label">' + esc(text.title) + '</p><h2 id="support-title">' + esc(text.title) +
    '</h2></div><button type="button" class="tg-button quiet" data-support-refresh>' + esc(text.refresh) + '</button></div>' +
    '<p class="support-error" data-support-error role="alert" aria-live="polite" hidden></p>' +
    '<div class="support-thread-content" data-support-content aria-live="polite"><p class="note">' + esc(text.loading) + '</p></div>' +
    '<a class="tg-button quiet support-direct" href="' + SUPPORT_URL + '" data-support-direct>' + esc(text.direct) + '</a>' +
    '</section>';

  const content = panel.querySelector("[data-support-content]");
  const errorNode = panel.querySelector("[data-support-error]");
  const refreshButton = panel.querySelector("[data-support-refresh]");
  const directLink = panel.querySelector("[data-support-direct]");

  function showError(message) {
    if (!panel.isConnected) return;
    errorNode.textContent = message || "";
    errorNode.hidden = !message;
  }

  function setBusy(value) {
    if (!panel.isConnected) return;
    busy = value;
    refreshButton.disabled = value;
    panel.querySelectorAll(".support-compose button, .support-close-button").forEach(function (button) {
      button.disabled = value;
    });
    panel.querySelectorAll(".support-compose textarea, .support-compose select, [data-support-ticket-select]").forEach(function (field) {
      field.disabled = value;
    });
  }

  function updateProtocolVisibility(form) {
    const category = form.querySelector('[name="category"]');
    const protocolWrap = form.querySelector("[data-support-protocol]");
    const applicable = category.value === "bug_report" || category.value === "key_not_work";
    protocolWrap.hidden = !applicable;
  }

  function composeForm(isReply) {
    if (isReply) {
      return '<form class="cabin-card support-compose" data-support-reply>' +
        '<label class="field"><span>' + esc(text.reply) + '</span><textarea name="text" maxlength="4000" rows="3" required></textarea></label>' +
        '<button type="submit" class="tg-button primary">' + esc(text.send) + '</button></form>';
    }
    return '<form class="cabin-card support-compose" data-support-create>' +
      '<h3 class="card-label">' + esc(text.newTitle) + '</h3>' +
      '<label class="field"><span>' + esc(text.category) + '</span><select name="category">' +
      '<option value="other">' + esc(text.other) + '</option>' +
      '<option value="bug_report">' + esc(text.bug) + '</option>' +
      '<option value="key_not_work">' + esc(text.key) + '</option></select></label>' +
      '<label class="field" data-support-protocol hidden><span>' + esc(text.protocol) + '</span><select name="protocol">' +
      '<option value="awg">' + esc(text.awg) + '</option><option value="happ">' + esc(text.happ) + '</option></select></label>' +
      '<label class="field"><span>' + esc(text.details) + '</span><textarea name="text" maxlength="4000" minlength="5" rows="4" required></textarea></label>' +
      '<button type="submit" class="tg-button primary">' + esc(text.create) + '</button></form>';
  }

  function renderThread() {
    if (!panel.isConnected) return;
    const ticket = thread.ticket;
    const messages = Array.isArray(thread.messages) ? thread.messages : [];
    const status = ticket && ticket.status === "open" ? text.ticketOpen : ticket && ticket.status === "closed" ? text.ticketClosed : text.ticketUnknown;
    const conversation = messages.length
      ? messages.map(function (message) { return renderMessage(message, esc, text, locale); }).join("")
      : '<p class="note">' + esc(ticket ? text.none : text.noTicket) + '</p>';
    const isOpen = ticket && ticket.status === "open";
    const historySelector = tickets.length
      ? '<label class="field support-history"><span>' + esc(text.history) +
        '<select data-support-ticket-select aria-label="' + esc(text.selectTicket) + '">' +
        tickets.map(function (item) {
          const date = formatMessageDate(item.created_at, locale);
          const state = item.status === "open" ? text.ticketOpen : text.ticketClosed;
          const label = [date, state, item.preview].filter(Boolean).join(" · ");
          return '<option value="' + esc(item.id) + '"' + (String(item.id) === String(selectedTicketId) ? " selected" : "") +
            '>' + esc(label) + '</option>';
        }).join("") + '</select></label>'
      : "";
    content.innerHTML = historySelector + (ticket
      ? '<div class="support-ticket-status"><span class="support-status-dot" aria-hidden="true"></span><span>' + esc(status) + '</span></div>'
      : "") +
      '<div class="support-conversation">' + conversation + '</div>' +
      (isOpen
        ? '<div class="support-thread-actions"><button type="button" class="tg-button quiet support-close-button" data-support-close>' + esc(text.close) + '</button></div>' + composeForm(true)
        : composeForm(false));

    const createForm = content.querySelector("[data-support-create]");
    if (createForm) {
      const category = createForm.querySelector('[name="category"]');
      category.addEventListener("change", function () { updateProtocolVisibility(createForm); });
      createForm.addEventListener("submit", submitCreate);
    }
    const replyForm = content.querySelector("[data-support-reply]");
    if (replyForm) replyForm.addEventListener("submit", submitReply);
    const closeButton = content.querySelector("[data-support-close]");
    if (closeButton) closeButton.addEventListener("click", submitClose);
    const ticketSelect = content.querySelector("[data-support-ticket-select]");
    if (ticketSelect) ticketSelect.addEventListener("change", function () {
      const nextId = ticketSelect.value;
      ticketSelect.value = selectedTicketId == null ? "" : String(selectedTicketId);
      loadThread(nextId, false);
    });
    setBusy(busy);
  }

  function captureDraft() {
    const createForm = content.querySelector("[data-support-create]");
    if (createForm) {
      return {
        ticketId: selectedTicketId,
        mode: "create",
        category: createForm.querySelector('[name="category"]').value,
        protocol: createForm.querySelector('[name="protocol"]').value,
        message: createForm.querySelector('[name="text"]').value,
      };
    }
    const replyForm = content.querySelector("[data-support-reply]");
    if (replyForm) {
      return { ticketId: selectedTicketId, mode: "reply", message: replyForm.querySelector('[name="text"]').value };
    }
    return null;
  }

  function restoreDraft(draft) {
    if (!draft || !panel.isConnected) return;
    if (draft.mode === "create") {
      const form = content.querySelector("[data-support-create]");
      if (!form) return;
      form.querySelector('[name="category"]').value = draft.category;
      form.querySelector('[name="protocol"]').value = draft.protocol;
      form.querySelector('[name="text"]').value = draft.message;
      updateProtocolVisibility(form);
    } else if (draft.mode === "reply" && String(draft.ticketId) === String(selectedTicketId)) {
      const form = content.querySelector("[data-support-reply]");
      if (form) form.querySelector('[name="text"]').value = draft.message;
    }
  }

  async function fetchThread(ticketId, draft) {
    const listResponse = await api("/support/tickets");
    if (!panel.isConnected) return;
    if (listResponse.status !== 200) {
      showError(responseError(listResponse, text));
      return;
    }
    const nextTickets = Array.isArray(listResponse.data && listResponse.data.tickets) ? listResponse.data.tickets : [];
    let targetId = ticketId == null ? selectedTicketId : ticketId;
    if (targetId != null && !nextTickets.some(function (item) { return String(item.id) === String(targetId); })) {
      showError(text.ticketNotFound);
      return;
    }
    if (targetId == null && nextTickets.length) targetId = nextTickets[0].id;
    const path = targetId == null ? "/support" : "/support?ticket_id=" + encodeURIComponent(targetId);
    const response = await api(path);
    if (!panel.isConnected) return;
    if (response.status !== 200) {
      showError(responseError(response, text));
      return;
    }
    tickets = nextTickets;
    thread = response.data || { ticket: null, messages: [] };
    selectedTicketId = thread.ticket ? thread.ticket.id : null;
    renderThread();
    restoreDraft(draft);
  }

  async function loadThread(ticketId, preserveDraft) {
    if (busy || !panel.isConnected) return;
    const draft = preserveDraft ? captureDraft() : null;
    setBusy(true);
    showError("");
    try {
      await fetchThread(ticketId, draft);
    } catch (error) {
      if (panel.isConnected) showError(text.error);
    } finally {
      if (panel.isConnected) setBusy(false);
    }
  }

  async function submitCreate(event) {
    event.preventDefault();
    if (busy || !panel.isConnected) return;
    const form = event.currentTarget;
    const formData = new FormData(form);
    const category = String(formData.get("category") || "other");
    const message = String(formData.get("text") || "").trim();
    const protocol = String(formData.get("protocol") || "awg");
    if (message.length < (category === "other" ? 5 : MIN_TICKET_LENGTH)) {
      showError(category === "other" ? text.tooShort : text.detailsShort);
      return;
    }
    showError("");
    setBusy(true);
    const button = form.querySelector('button[type="submit"]');
    const initialLabel = button.textContent;
    button.textContent = text.sending;
    try {
      const response = await api("/support", {
        method: "POST",
        body: { text: message, category: category, protocol: category === "other" ? null : protocol },
      });
      if (!panel.isConnected) return;
      if (response.status !== 200) {
        showError(responseError(response, text));
        return;
      }
      if (typeof toast === "function") toast(ru ? "обращение отправлено" : "request sent");
      // Commit the acknowledged mutation locally before refreshing. A failed
      // follow-up GET must not leave a sent draft available for a second POST.
      selectedTicketId = response.data.ticket_id;
      const createdAt = new Date().toISOString();
      thread = { ticket: { id: selectedTicketId, status: "open" }, messages: [{ sender: "user", text: message, created_at: createdAt }] };
      tickets.unshift({ id: selectedTicketId, status: "open", created_at: createdAt, preview: message.slice(0, 80) });
      renderThread();
      await fetchThread(response.data.ticket_id, null);
    } catch (error) {
      if (panel.isConnected) showError(text.error);
    } finally {
      if (panel.isConnected) {
        button.textContent = initialLabel;
        setBusy(false);
      }
    }
  }

  async function submitReply(event) {
    event.preventDefault();
    if (busy || !panel.isConnected || !thread.ticket || thread.ticket.status !== "open") return;
    const form = event.currentTarget;
    const message = String(new FormData(form).get("text") || "").trim();
    if (!message) {
      showError(text.tooShort);
      return;
    }
    showError("");
    setBusy(true);
    const button = form.querySelector('button[type="submit"]');
    const initialLabel = button.textContent;
    button.textContent = text.sending;
    try {
      const response = await api("/support/messages", {
        method: "POST",
        body: { ticket_id: thread.ticket.id, text: message },
      });
      if (!panel.isConnected) return;
      if (response.status !== 200) {
        showError(responseError(response, text));
        return;
      }
      if (typeof toast === "function") toast(ru ? "сообщение отправлено" : "message sent");
      form.reset();
      if (response.data.message) thread.messages.push(response.data.message);
      renderThread();
      await fetchThread(selectedTicketId, null);
    } catch (error) {
      if (panel.isConnected) showError(text.error);
    } finally {
      if (panel.isConnected) {
        button.textContent = initialLabel;
        setBusy(false);
      }
    }
  }

  async function submitClose() {
    if (busy || confirmingClose || !panel.isConnected || !thread.ticket || thread.ticket.status !== "open") return;
    confirmingClose = true;
    try {
      if (!await confirm(text.closeConfirm)) return;
    } catch (error) {
      return;
    } finally {
      confirmingClose = false;
    }
    if (!panel.isConnected || busy) return;
    showError("");
    setBusy(true);
    const button = panel.querySelector("[data-support-close]");
    const initialLabel = button.textContent;
    button.textContent = text.closing;
    try {
      const response = await api("/support/close", {
        method: "POST",
        body: { ticket_id: thread.ticket.id },
      });
      if (!panel.isConnected) return;
      if (response.status !== 200) {
        showError(responseError(response, text));
        return;
      }
      thread.ticket.status = "closed";
      const summary = tickets.find(function (item) { return String(item.id) === String(selectedTicketId); });
      if (summary) summary.status = "closed";
      renderThread();
      await fetchThread(selectedTicketId, null);
    } catch (error) {
      if (panel.isConnected) showError(text.error);
    } finally {
      if (panel.isConnected) {
        if (button.isConnected) button.textContent = initialLabel;
        setBusy(false);
      }
    }
  }

  refreshButton.addEventListener("click", function () { loadThread(selectedTicketId, true); });
  directLink.addEventListener("click", function (event) {
    if (typeof openUrl !== "function") return;
    event.preventDefault();
    openUrl(SUPPORT_URL);
  });

  loadThread(null, false);
}
