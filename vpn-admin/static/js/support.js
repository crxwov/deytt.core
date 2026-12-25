(() => {
    const list = document.getElementById("supportTicketList");
    const form = document.getElementById("supportFilters");
    if (!list || !form) return;

    const query = document.getElementById("supportQuery");
    const replyText = document.getElementById("supportReplyText");
    const statusFilter = document.getElementById("supportStatusFilter");
    const pageLabel = document.getElementById("supportPageLabel");
    const previous = document.getElementById("supportPrevious");
    const next = document.getElementById("supportNext");
    const total = document.getElementById("supportTotal");
    const statusMessage = document.getElementById("supportStatus");
    const errorMessage = document.getElementById("supportError");
    const dateFormatter = new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "short" });
    const params = new URLSearchParams(window.location.search);
    let currentPage = Math.max(1, Number.parseInt(params.get("page") || "1", 10) || 1);
    let activeTicket = Number.parseInt(params.get("ticket") || "", 10) || null;
    let pageCount = 1;
    const pendingReplies = new Map();

    statusFilter.value = ["open", "closed", "all"].includes(params.get("status")) ? params.get("status") : "open";
    query.value = (params.get("q") || "").slice(0, 100);

    function setError(message) {
        errorMessage.textContent = message || "";
        errorMessage.hidden = !message;
    }

    function date(value) {
        if (!value) return "время неизвестно";
        const parsed = new Date(value);
        return Number.isNaN(parsed.getTime()) ? "время неизвестно" : dateFormatter.format(parsed);
    }

    function pluralTickets(value) {
        const lastTwo = value % 100;
        if (lastTwo >= 11 && lastTwo <= 14) return "обращений";
        const last = value % 10;
        return last === 1 ? "обращение" : last >= 2 && last <= 4 ? "обращения" : "обращений";
    }

    function newRequestId() {
        if (crypto.randomUUID) return crypto.randomUUID();
        const bytes = crypto.getRandomValues(new Uint8Array(16));
        bytes[6] = (bytes[6] & 0x0f) | 0x40;
        bytes[8] = (bytes[8] & 0x3f) | 0x80;
        const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
        return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
    }

    function urlParams() {
        const current = new URLSearchParams();
        current.set("status", statusFilter.value);
        if (query.value.trim()) current.set("q", query.value.trim());
        if (currentPage > 1) current.set("page", String(currentPage));
        if (activeTicket) current.set("ticket", String(activeTicket));
        return current;
    }

    function syncUrl() {
        const queryString = urlParams().toString();
        window.history.replaceState(null, "", `${window.location.pathname}${queryString ? `?${queryString}` : ""}`);
    }

    async function request(path, options = {}) {
        const headers = { Accept: "application/json", ...(options.headers || {}) };
        if (options.method && options.method !== "GET") {
            headers["Content-Type"] = "application/json";
            headers["X-CSRF-Token"] = document.querySelector('meta[name="csrf-token"]')?.content || "";
        }
        const response = await fetch(path, { credentials: "same-origin", cache: "no-store", ...options, headers });
        const type = response.headers.get("content-type") || "";
        const data = type.includes("application/json") ? await response.json() : {};
        if (response.status === 428 && data.step_up_url) {
            window.location.assign(data.step_up_url);
            throw new Error("повторное подтверждение входа");
        }
        if (!response.ok) {
            const error = new Error(data.error || "не удалось выполнить запрос");
            error.status = response.status;
            throw error;
        }
        return data;
    }

    function renderTicket(ticket) {
        const item = document.createElement("li");
        item.className = "support-ticket-row";
        const button = document.createElement("button");
        button.type = "button";
        button.className = "support-ticket";
        button.setAttribute("aria-current", String(ticket.id === activeTicket));
        button.setAttribute("aria-label", `обращение ${ticket.id}, telegram ${ticket.tg_id}`);

        const top = document.createElement("span");
        top.className = "support-ticket-top";
        const name = document.createElement("span");
        name.className = "support-ticket-name";
        name.textContent = ticket.username ? `@${ticket.username.replace(/^@/, "")}` : ticket.first_name || `telegram ${ticket.tg_id}`;
        const ticketId = document.createElement("span");
        ticketId.className = "support-ticket-id";
        ticketId.textContent = `#${ticket.id}`;
        top.append(name, ticketId);

        const preview = document.createElement("span");
        preview.className = "support-ticket-preview";
        preview.textContent = ticket.preview || "без текста обращения";

        const bottom = document.createElement("span");
        bottom.className = "support-ticket-bottom";
        const telegramId = document.createElement("span");
        telegramId.textContent = `telegram ${ticket.tg_id}`;
        const updated = document.createElement("time");
        updated.dateTime = ticket.updated_at || "";
        updated.textContent = date(ticket.updated_at);
        bottom.append(telegramId, updated);
        button.append(top, preview, bottom);
        button.addEventListener("click", () => selectTicket(ticket.id));
        item.append(button);
        return item;
    }

    async function loadList() {
        setError("");
        statusMessage.textContent = "загружаю очередь…";
        const params = new URLSearchParams({ status: statusFilter.value, page: String(currentPage) });
        if (query.value.trim()) params.set("q", query.value.trim());
        try {
            const data = await request(`/admin/api/support/tickets?${params}`);
            list.replaceChildren(...data.tickets.map(renderTicket));
            document.getElementById("supportListEmpty").hidden = data.tickets.length > 0;
            total.textContent = `${data.total} ${pluralTickets(data.total)}`;
            pageCount = Math.max(1, Math.ceil(data.total / data.page_size));
            pageLabel.textContent = `страница ${currentPage} из ${pageCount}`;
            previous.disabled = currentPage <= 1;
            next.disabled = currentPage >= pageCount;
            statusMessage.textContent = "очередь обновлена";
            syncUrl();
            const ids = data.tickets.map((ticket) => ticket.id);
            if (!activeTicket || (!ids.includes(activeTicket) && !new URLSearchParams(window.location.search).has("ticket"))) {
                activeTicket = ids[0] || null;
            }
            if (activeTicket) await loadThread(activeTicket);
            else showEmptyThread();
            list.querySelectorAll(".support-ticket").forEach((button, index) => {
                button.setAttribute("aria-current", String(data.tickets[index].id === activeTicket));
            });
        } catch (error) {
            statusMessage.textContent = "очередь недоступна";
            list.replaceChildren();
            document.getElementById("supportListEmpty").hidden = false;
            document.getElementById("supportListEmpty").textContent = "очередь не загружена";
            document.getElementById("supportTotal").textContent = "—";
            showEmptyThread();
            setError(error.message);
        }
    }

    function showEmptyThread(title = "выберите обращение") {
        const empty = document.getElementById("supportThreadEmpty");
        empty.querySelector("h2").textContent = title;
        empty.hidden = false;
        document.getElementById("supportThreadView").hidden = true;
    }

    function renderMessage(message) {
        const item = document.createElement("li");
        item.className = `support-message support-message-${message.sender === "support" ? "support" : "user"}`;
        const meta = document.createElement("div");
        meta.className = "support-message-meta";
        const author = document.createElement("span");
        author.textContent = message.sender === "support"
            ? (message.admin_username ? `поддержка · ${message.admin_username}` : "поддержка")
            : "пользователь";
        const time = document.createElement("time");
        time.dateTime = message.created_at || "";
        time.textContent = date(message.created_at);
        meta.append(author, time);

        const text = document.createElement("p");
        text.className = "support-message-text";
        text.textContent = message.text;
        item.append(meta, text);

        if (message.sender === "support" && ["pending", "verification_required"].includes(message.delivery_status)) {
            const state = document.createElement("p");
            state.className = "support-message-meta support-message-state";
            state.textContent = message.delivery_status === "pending" ? "доставка ожидает проверки" : "не удалось подтвердить доставку";
            const actions = document.createElement("div");
            actions.className = "support-delivery-actions";
            actions.append(
                deliveryButton(message.id, "delivered", "подтвердить доставку"),
                deliveryButton(message.id, "failed", "отметить как не доставлено"),
            );
            item.append(state, actions);
        } else if (message.sender === "support" && message.delivery_status === "failed") {
            const state = document.createElement("p");
            state.className = "support-message-meta support-message-state";
            state.textContent = "ответ не доставлен";
            item.append(state);
        }
        return item;
    }

    function deliveryButton(messageId, deliveryStatus, label) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = label;
        button.addEventListener("click", async () => {
            const prompt = deliveryStatus === "delivered"
                ? "Вы проверили Telegram и подтвердили, что пользователь получил этот ответ?"
                : "Вы проверили Telegram и подтвердили, что ответ не был доставлен? После этого его можно будет отправить заново.";
            if (!window.confirm(prompt)) return;
            button.disabled = true;
            try {
                await request(`/admin/api/support/messages/${messageId}/delivery`, {
                    method: "POST",
                    body: JSON.stringify({ delivery_status: deliveryStatus }),
                });
                pendingReplies.delete(activeTicket);
                await loadThread(activeTicket);
            } catch (error) {
                setError(error.message);
                button.disabled = false;
            }
        });
        return button;
    }

    async function loadThread(ticketId) {
        if (!ticketId) return showEmptyThread();
        showEmptyThread("загружаю переписку…");
        try {
            const data = await request(`/admin/api/support/tickets/${ticketId}`);
            activeTicket = data.ticket.id;
            const pending = pendingReplies.get(activeTicket);
            if (pending && !data.messages.some((message) => message.request_id === pending.requestId
                && ["pending", "verification_required"].includes(message.delivery_status))) {
                pendingReplies.delete(activeTicket);
            }
            document.getElementById("supportThreadEmpty").hidden = true;
            const view = document.getElementById("supportThreadView");
            view.hidden = false;
            document.getElementById("supportTicketNumber").textContent = `#${data.ticket.id}`;
            document.getElementById("supportUserTitle").textContent = data.ticket.username
                ? `@${data.ticket.username.replace(/^@/, "")}`
                : data.ticket.first_name || `telegram ${data.ticket.tg_id}`;
            document.getElementById("supportUserMeta").textContent = `telegram id ${data.ticket.tg_id} · создано ${date(data.ticket.created_at)}`;
            const closed = data.ticket.status !== "open";
            const deliveryUncertain = data.messages.some(
                (message) => message.sender === "support" && ["pending", "verification_required"].includes(message.delivery_status),
            );
            document.getElementById("supportClose").hidden = closed;
            document.getElementById("supportClose").disabled = deliveryUncertain;
            document.getElementById("supportClose").title = deliveryUncertain
                ? "сначала подтвердите доставку ответа в Telegram"
                : "";
            document.getElementById("supportReplyForm").hidden = closed || deliveryUncertain;
            document.getElementById("supportMessages").replaceChildren(...data.messages.map(renderMessage));
            document.getElementById("supportDeliveryHint").hidden = !data.messages.some(
                (message) => message.sender === "support" && ["pending", "verification_required"].includes(message.delivery_status),
            );
            document.getElementById("supportMessages").scrollTop = document.getElementById("supportMessages").scrollHeight;
            syncUrl();
        } catch (error) {
            showEmptyThread("не удалось открыть переписку");
            setError(error.message);
        }
    }

    async function selectTicket(ticketId) {
        if (activeTicket && activeTicket !== ticketId && replyText.value.trim()
            && !window.confirm("Отбросить незаконченный ответ и открыть другое обращение?")) return;
        if (activeTicket !== ticketId) replyText.value = "";
        activeTicket = ticketId;
        syncUrl();
        list.querySelectorAll(".support-ticket").forEach((button) => {
            button.setAttribute("aria-current", String(button.getAttribute("aria-label").startsWith(`обращение ${ticketId},`)));
        });
        await loadThread(ticketId);
    }

    form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (replyText.value.trim() && !window.confirm("Отбросить незаконченный ответ и сменить фильтр?")) return;
        replyText.value = "";
        currentPage = 1;
        activeTicket = null;
        syncUrl();
        loadList();
    });
    previous.addEventListener("click", () => {
        if (replyText.value.trim() && !window.confirm("Отбросить незаконченный ответ и сменить страницу?")) return;
        replyText.value = "";
        currentPage = Math.max(1, currentPage - 1);
        activeTicket = null;
        loadList();
    });
    next.addEventListener("click", () => {
        if (replyText.value.trim() && !window.confirm("Отбросить незаконченный ответ и сменить страницу?")) return;
        replyText.value = "";
        currentPage = Math.min(pageCount, currentPage + 1);
        activeTicket = null;
        loadList();
    });

    window.addEventListener("beforeunload", (event) => {
        if (!replyText.value.trim()) return;
        event.preventDefault();
        event.returnValue = "";
    });

    document.getElementById("supportReplyForm").addEventListener("submit", async (event) => {
        event.preventDefault();
        const text = replyText;
        const send = document.getElementById("supportSend");
        const value = text.value.trim();
        if (!activeTicket || !value) return;
        let pendingReply = pendingReplies.get(activeTicket);
        if (pendingReply && pendingReply.text !== value) {
            setError("предыдущий ответ ещё не подтверждён; сначала проверьте его состояние в Telegram");
            return;
        }
        if (!pendingReply) {
            pendingReply = { requestId: newRequestId(), text: value };
            pendingReplies.set(activeTicket, pendingReply);
        }
        send.disabled = true;
        setError("");
        try {
            const data = await request(`/admin/api/support/tickets/${activeTicket}/reply`, {
                method: "POST",
                body: JSON.stringify({ request_id: pendingReply.requestId, text: value }),
            });
            pendingReplies.delete(activeTicket);
            text.value = "";
            statusMessage.textContent = data.message.delivery_status === "delivered"
                ? "ответ доставлен пользователю"
                : data.message.delivery_status === "failed"
                    ? "ответ не доставлен; после проверки можно отправить его заново"
                    : "результат доставки нужно проверить в Telegram; повторная отправка отключена";
            await loadThread(activeTicket);
            await loadList();
        } catch (error) {
            if (error.status && error.status < 500) pendingReplies.delete(activeTicket);
            setError(error.message);
            await loadThread(activeTicket);
        } finally {
            send.disabled = false;
        }
    });

    document.getElementById("supportClose").addEventListener("click", async () => {
        const draftNotice = replyText.value.trim() ? " Незаконченный ответ будет удалён." : "";
        if (!activeTicket || !window.confirm(`Закрыть обращение? Пользователь увидит закрытый статус в приложении.${draftNotice}`)) return;
        const button = document.getElementById("supportClose");
        button.disabled = true;
        try {
            await request(`/admin/api/support/tickets/${activeTicket}/close`, { method: "POST", body: "{}" });
            replyText.value = "";
            activeTicket = null;
            await loadList();
        } catch (error) {
            setError(error.message);
        } finally {
            button.disabled = false;
        }
    });

    loadList();
})();
