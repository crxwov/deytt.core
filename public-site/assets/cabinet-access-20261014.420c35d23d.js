
  (function () {
    "use strict";
    /* ── deytt. Mini App cabinet ─────────────────────────────────────────── */
    /* Telegram Desktop can open the page while telegram-web-app.js is
       unreachable through the desktop network. The launch payload is still
       present in the URL hash, so provide the small auth-compatible subset
       needed by this cabinet instead of treating the client as a browser. */
    function ensureTelegramWebApp() {
      if (window.Telegram && window.Telegram.WebApp) return;
      var hash = String(window.location.hash || "").replace(/^#/, "");
      var outer = {};
      hash.split("&").forEach(function (part) {
        var bits = part.split("=");
        if (bits.length < 2) return;
        var key = bits.shift();
        var value = bits.join("=");
        try {
          key = decodeURIComponent(key.replace(/\+/g, "%20"));
          value = decodeURIComponent(value.replace(/\+/g, "%20"));
        } catch (e) {}
        outer[key] = value;
      });
      if (!outer.tgWebAppData) return;
      var unsafe = {};
      outer.tgWebAppData.split("&").forEach(function (part) {
        var bits = part.split("=");
        if (bits.length < 2) return;
        var key = bits.shift();
        var value = bits.join("=");
        try {
          key = decodeURIComponent(key.replace(/\+/g, "%20"));
          value = decodeURIComponent(value.replace(/\+/g, "%20"));
        } catch (e) {}
        if ((value.charAt(0) === "{" && value.charAt(value.length - 1) === "}") ||
            (value.charAt(0) === "[" && value.charAt(value.length - 1) === "]")) {
          try { value = JSON.parse(value); } catch (e) {}
        }
        unsafe[key] = value;
      });
      window.Telegram = { WebApp: {
        initData: outer.tgWebAppData,
        initDataUnsafe: unsafe,
        colorScheme: outer.tgWebAppColorScheme || "light",
        ready: function () {}, expand: function () {},
        setHeaderColor: function () {}, setBackgroundColor: function () {},
        openTelegramLink: function (url) { window.location.href = url; },
        openLink: function (url) { window.open(url, "_blank"); },
      }};
    }
    ensureTelegramWebApp();
    var tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
    var IN_TG = !!(tg && tg.initData);
    var API = "/api/tg";
    var nativeTelegram = null;
    var app = document.getElementById("app");
    var state = {
      token: "",
      me: null, tariffs: null, keys: null, referral: null, traffic: null,
      view: "sub", clientApp: "happ", busy: false, booting: false, quoteTimers: {}, paymentTimer: null, paymentRun: 0,
    };
    var RU = location.search.indexOf("lang=en") === -1;

    /* ── тексты (ru/en) ──────────────────────────────────────────────────── */
    var L = {
      ru: {
        eyebrow: "deytt. · кабинет", greeting: function (n) { return "привет, " + n; },
        days: "суток до конца", forever: "бессрочно", expired: "истёк", none: "нет активной подписки",
        tariff: "тариф", devices: "устройства", traffic: "трафик", status: "статус",
        active: "активна", inactive: "неактивна", blockedTitle: "доступ ограничен",
        blockedText: "аккаунт заблокирован администратором. напишите в поддержку — разберёмся.",
        tabs: { sub: "подписка", keys: "подключение", account: "аккаунт" },
        promoCode: "промокод", promoApply: "активировать", promoOk: "промокод применён",
        extend: "продлить", addDevices: "больше устройств",
        awg: "amneziawg", happ: "happ", importAwg: "импортировать ключ", copy: "скопировать",
        copied: "скопировано ✓", addHapp: "добавить в happ", myKeys: "мои ключи",
        reset: "сбросить ключи", resetTitle: "сбросить все ключи?",
        resetText: "действующие конфигурации перестанут работать. выдайте новые заново — в боте.",
        cancel: "отмена", confirm: "да, сбросить",
        keysEmpty: "ключей пока нет — создайте их в боте",
        buyStars: "⋆ stars", buyCard: "₽ карта", perMonth: "/ мес",
        customPlan: "свой план", customD: "устройств", customM: "месяцев", total: "итого",
        buy: "купить", refLink: "твоя ссылка", invited: "приглашено",
        refHow: "за приглашённого — +%d суток тебе и ему. друг должен открыть бота по ссылке.",
        share: "поделиться", infoTitle: "полезное",
        infoText: "всё управление подпиской и ключами остаётся доступно в боте — кабинет просто собирает эти действия в одном экране.",
        privacy: "политика конфиденциальности", terms: "условия использования", support: "поддержка",
        lang: "язык", botTheme: "тема бота", themeHint: "тема влияет на баннеры и сообщения бота",
        theme1: "тема 1", theme2: "тема 2", theme3: "тема 3", account: "аккаунт",
        trafficTitle: "трафик", trafficHint: "актуальный расход по активным ключам",
        noTraffic: "активной квоты пока нет", refresh: "обновить", openProxy: "открыть прокси",
        openBot: "открыть бота", retry: "повторить", loading: "загрузка…",
        payPending: "ожидание платежа…", payOk: "оплачено! подписка обновлена",
        payFail: "платёж не подтверждён", netErr: "сервер недоступен — попробуй ещё раз",
        channelNeed: "сначала подпишись на канал бота — потом активируй снова",
        regTitle: "нужен аккаунт deytt.", regText: "кабинет работает с тем же аккаунтом, что и бот. напиши @deyttbot одно сообщение — и возвращайся.",
        notgTitle: "кабинет для telegram", notgText: "эта страница — мини-приложение. открой её внутри telegram через @deyttbot.",
        usedOf: "из", noExpires: "срок не задан",
        devicesUsed: "занято мест", onDevs: "на устройствах",
        settingsHint: "язык влияет и на сообщения бота",
        subNow: "сейчас", extMonths: "плюс месяцев", extDevices: "плюс устройств", extBuy: "продлить",
        feeStars: "⋆", monthsWord: "мес",
      },
      en: {
        eyebrow: "deytt. · cabinet", greeting: function (n) { return "hi, " + n; },
        days: "days left", forever: "unlimited", expired: "expired", none: "no active subscription",
        tariff: "plan", devices: "devices", traffic: "traffic", status: "status",
        active: "active", inactive: "inactive", blockedTitle: "access restricted",
        blockedText: "the account was blocked by an administrator. contact support — we'll sort it out.",
        tabs: { sub: "subscription", keys: "connect", account: "account" },
        promoCode: "promo code", promoApply: "redeem", promoOk: "promo applied",
        extend: "extend", addDevices: "more devices",
        awg: "amneziawg", happ: "happ", importAwg: "import key", copy: "copy",
        copied: "copied ✓", addHapp: "add to happ", myKeys: "my keys",
        reset: "reset keys", resetTitle: "reset all keys?",
        resetText: "current configs will stop working. issue new ones in the bot.",
        cancel: "cancel", confirm: "yes, reset",
        keysEmpty: "no keys yet — create them in the bot",
        buyStars: "⋆ stars", buyCard: "₽ card", perMonth: "/ mo",
        customPlan: "custom plan", customD: "devices", customM: "months", total: "total",
        buy: "buy", refLink: "your link", invited: "invited",
        refHow: "+%d days for you and your friend per invite. they must open the bot via the link.",
        share: "share", infoTitle: "useful links",
        infoText: "subscription and key management stay available in the bot — the cabinet simply brings those actions into one screen.",
        privacy: "privacy policy", terms: "terms of use", support: "support",
        lang: "language", botTheme: "bot theme", themeHint: "the theme affects bot banners and messages",
        theme1: "theme 1", theme2: "theme 2", theme3: "theme 3", account: "account",
        trafficTitle: "traffic", trafficHint: "current usage across active keys",
        noTraffic: "no active quota yet", refresh: "refresh", openProxy: "open proxy",
        openBot: "open the bot", retry: "retry", loading: "loading…",
        payPending: "waiting for payment…", payOk: "paid! subscription updated",
        payFail: "payment not confirmed", netErr: "server unavailable — try again",
        channelNeed: "follow the bot's channel first, then retry",
        regTitle: "deytt. account required", regText: "the cabinet uses the same account as the bot. message @deyttbot once — then come back.",
        notgTitle: "telegram mini app", notgText: "this page is a mini app. open it inside telegram via @deyttbot.",
        usedOf: "of", noExpires: "no expiry set",
        devicesUsed: "slots in use", onDevs: "on devices",
        settingsHint: "language also affects bot messages",
        subNow: "now", extMonths: "extra months", extDevices: "extra devices", extBuy: "extend",
        feeStars: "⋆", monthsWord: "mo",
      },
    };
    function T(key) { return L[RU ? "ru" : "en"][key]; }

    /* ── http ─────────────────────────────────────────────────────────────── */
    function api(path, opts) {
      opts = opts || {};
      var headers = { "Content-Type": "application/json" };
      if (state.token) headers["X-TG-App-Token"] = state.token;
      var attempts = 0;
      var method = opts.method || "GET";
      var maxAttempts = !opts.noRetry && (method === "GET" || opts.retry === true) ? 2 : 1;

      function request() {
        attempts += 1;
        var controller = typeof AbortController === "function" ? new AbortController() : null;
        var timer = controller ? setTimeout(function () { controller.abort(); }, 8000) : null;
        return fetch(API + path, {
          method: method,
          headers: headers,
          body: opts.body ? JSON.stringify(opts.body) : undefined,
          signal: controller ? controller.signal : undefined,
        }).then(function (r) {
          return r.text().then(function (text) {
            var data = {};
            try { data = text ? JSON.parse(text) : {}; } catch (e) { return { status: 502, data: { error: "invalid_response" } }; }
            return { status: r.status, data: data };
          });
        }).then(function (res) {
          if (timer) clearTimeout(timer);
          if (res.status >= 500 && attempts < maxAttempts) {
            return new Promise(function (resolve) {
              setTimeout(function () { resolve(request()); }, attempts * 600);
            });
          }
          return res;
        }).catch(function (error) {
          if (timer) clearTimeout(timer);
          if (attempts >= maxAttempts) throw error;
          return new Promise(function (resolve) {
            setTimeout(function () { resolve(request()); }, attempts * 600);
          });
        });
      }
      return request();
    }

    function haptic(type) {
      try {
        if (!tg || !tg.HapticFeedback) return;
        if (type === "ok" || type === "err") tg.HapticFeedback.notificationOccurred(type === "ok" ? "success" : "error");
        else tg.HapticFeedback.impactOccurred("light");
      } catch (e) {}
    }

    /* ── утилиты ─────────────────────────────────────────────────────────── */
    function esc(s) {
      return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
        return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
      });
    }
    function fmtDate(iso) {
      if (!iso) return T("noExpires");
      var d = new Date(iso);
      if (!isFinite(d.getTime())) return T("noExpires");
      return d.toLocaleDateString(RU ? "ru-RU" : "en-GB", { day: "2-digit", month: "2-digit", year: "numeric" });
    }
    function daysLeft(iso) {
      var ms = new Date(iso).getTime() - Date.now();
      return isFinite(ms) ? Math.max(0, Math.ceil(ms / 86400000)) : 0;
    }
    function copyText(text) {
      function fallback() {
        var ta = document.createElement("textarea");
        ta.value = text; ta.style.cssText = "position:fixed;opacity:0";
        document.body.appendChild(ta); ta.select();
        var copied = false;
        try { copied = document.execCommand("copy"); } catch (e) {}
        ta.remove();
        return copied ? Promise.resolve() : Promise.reject(new Error("clipboard_unavailable"));
      }
      return navigator.clipboard && navigator.clipboard.writeText
        ? navigator.clipboard.writeText(text).catch(fallback) : fallback();
    }
    function copyLabel(btn, text) {
      var original = btn.textContent;
      copyText(text).then(function () {
        haptic("ok"); btn.textContent = T("copied");
        setTimeout(function () { btn.textContent = original; }, 1600);
      }).catch(function () { toast(RU ? "не удалось скопировать — попробуй снова" : "could not copy — try again"); });
    }
    function openUrl(url) {
      if (tg && tg.openTelegramLink && /^https:\/\/t\.me\//.test(url)) { tg.openTelegramLink(url); return; }
      if (!/^https?:\/\//i.test(url)) {
        if (/^(happ|amnezia|tg):\/\//i.test(url)) window.location.href = url;
        return;
      }
      if (tg && tg.openLink) { tg.openLink(url); return; }
      window.open(url, "_blank");
    }

    /* ── тема ─────────────────────────────────────────────────────────────── */
    function syncThemeButton() {
      var btn = document.getElementById("theme-toggle");
      var dark = document.documentElement.dataset.theme === "dark";
      if (btn) {
        btn.setAttribute("aria-pressed", dark ? "true" : "false");
        btn.setAttribute("aria-label", dark ? (RU ? "светлая тема" : "light theme") : (RU ? "тёмная тема" : "dark theme"));
      }
      var canvas = getComputedStyle(document.documentElement).getPropertyValue("--canvas").trim() || (dark ? "#10141e" : "#f5f6fa");
      var meta = document.querySelector('meta[name="theme-color"]');
      if (meta) meta.setAttribute("content", canvas);
      try {
        if (tg && tg.setHeaderColor) tg.setHeaderColor(canvas);
        if (tg && tg.setBackgroundColor) tg.setBackgroundColor(canvas);
      } catch (e) {}
    }
    function initTheme() {
      var btn = document.getElementById("theme-toggle");
      if (btn) btn.addEventListener("click", function () {
        var dark = document.documentElement.dataset.theme === "dark";
        if (dark) delete document.documentElement.dataset.theme;
        else document.documentElement.dataset.theme = "dark";
        try { localStorage.setItem("deytt-cabinet-theme", dark ? "light" : "dark"); } catch (e) {}
        haptic(); syncThemeButton();
      });
      syncThemeButton();
    }

    /* ── рендер: состояния-экраны ─────────────────────────────────────────── */
    function gateScreen(opts) {
      app.innerHTML =
        '<div class="tg-boot gate"><p class="eyebrow">' + esc(T("eyebrow")) + "</p>" +
        "<h2>" + esc(opts.title) + "</h2><p>" + esc(opts.text) + "</p>" +
        (opts.button ? '<a class="tg-button blue" style="max-width:280px;margin-inline:auto" href="' + esc(opts.href) + '" id="gate-btn"><span>' + esc(opts.button) + '</span><span class="arrow">↗</span></a>' : "") +
        (opts.retry ? '<button class="tg-button quiet" id="gate-retry" style="max-width:280px;margin:10px auto 0">' + esc(T("retry")) + "</button>" : "") +
        "</div>";
      var link = document.getElementById("gate-btn");
      if (link && tg) { link.addEventListener("click", function (e) { e.preventDefault(); openUrl(opts.href); }); }
      var retry = document.getElementById("gate-retry");
      if (retry) retry.addEventListener("click", boot);
    }

    function skeletonView() {
      return '<div class="tg-boot"><p class="eyebrow">' + esc(T("eyebrow")) + "</p>" +
        '<div class="skeleton l"></div><div class="skeleton m"></div><div class="skeleton s"></div></div>';
    }

    /* ── каркас кабинета ──────────────────────────────────────────────────── */
    var TABS = ["sub", "keys", "account"];
    function sectionFor(view) {
      return view === "plans" ? "sub" : view === "traffic" ? "keys" :
        ["ref", "cfg", "info"].indexOf(view) >= 0 ? "account" : view;
    }
    function shell() {
      app.innerHTML = '<section id="hero"></section>' +
        '<div class="notice" id="payment-feedback" role="status" hidden></div>' +
        '<section id="view"></section>' +
        '<nav class="cabin-tabs" aria-label="' + esc(RU ? "разделы кабинета" : "cabinet navigation") + '">' +
        TABS.map(function (t) {
          var icons = { sub: '<rect x="4" y="5" width="16" height="14" rx="3"/><path d="M4 10h16M8 15h4"/>', keys: '<path d="M8 12a4 4 0 0 1 4-4h4a4 4 0 1 1 0 8h-1M9 8H8a4 4 0 0 0 0 8h4a4 4 0 0 0 4-4"/>', account: '<circle cx="12" cy="8" r="3"/><path d="M5 21v-2a7 7 0 0 1 14 0v2"/>' };
          return '<button class="cabin-tab" data-tab="' + t + '"><svg viewBox="0 0 24 24" aria-hidden="true">' + icons[t] + '</svg><span>' + esc(T("tabs")[t]) + '</span></button>';
        }).join("") + '</nav>';
      app.querySelectorAll(".cabin-tab").forEach(function (btn) {
        btn.addEventListener("click", function () { switchView(btn.dataset.tab); haptic(); });
      });
      document.documentElement.lang = RU ? "ru" : "en"; syncThemeButton();
      renderHero(); switchView(state.view);
    }
    function switchView(view) {
      state.view = view;
      Object.keys(state.quoteTimers).forEach(function (key) { clearTimeout(state.quoteTimers[key]); });
      app.querySelectorAll(".cabin-tab").forEach(function (b) {
        if (b.dataset.tab === sectionFor(view)) b.setAttribute("aria-current", "page");
        else b.removeAttribute("aria-current");
      });
      document.getElementById("hero").hidden = view !== "sub";
      var host = document.getElementById("view");
      var titles = { keys: RU ? "подключение" : "connect", account: T("account"), plans: RU ? "тариф и оплата" : "plan & payment", traffic: T("traffic"), ref: RU ? "пригласить друга" : "invite a friend", cfg: RU ? "настройки бота" : "bot settings", info: T("infoTitle") };
      var child = TABS.indexOf(view) === -1;
      host.innerHTML = (view !== "sub" ? '<header class="view-heading' + (view === "keys" ? ' connection-heading' : '') + '">' +
        (view === "keys" ? '<div class="cabinet-effect" data-cabinet-effect="waves" aria-hidden="true"></div>' : '') +
        (child ? '<button class="back-link" id="view-back">← ' + esc(RU ? "назад" : "back") + '</button>' : '') +
        '<h1 tabindex="-1">' + esc(titles[view]) + '</h1></header>' : '') +
        '<div class="cabin-view is-active" id="panel"></div>';
      if (child) bind("view-back", function () { switchView(sectionFor(view)); });
      var panel = document.getElementById("panel"); panel.dataset.view = view;
      ({ sub: renderSub, keys: renderKeys, account: renderAccount, plans: renderPlans, ref: renderRef, traffic: renderTraffic, info: renderInfo, cfg: renderCfg })[view](panel);
      if (tg && tg.BackButton) { try { child ? tg.BackButton.show() : tg.BackButton.hide(); } catch (e) {} }
      window.scrollTo({ top: 0, behavior: "instant" });
      var heading = host.querySelector("h1"); if (heading) heading.focus({ preventScroll: true });
    }
    function renderHero() {
      if (!state.me || !document.getElementById("hero")) return;
      var p = state.me.profile, s = p.subscription;
      var status = s.active ? T("active") : s.access_type === "none" ? T("none") : T("expired");
      var count = s.unlimited_time ? "∞" : s.active && s.expires_at ? String(daysLeft(s.expires_at)) : "";
      var unit = s.unlimited_time ? T("forever") : RU ? (new Intl.PluralRules("ru").select(Number(count)) === "one" ? "день остался" : new Intl.PluralRules("ru").select(Number(count)) === "few" ? "дня осталось" : "дней осталось") : "days left";
      document.getElementById("hero").innerHTML =
        '<header class="screen-intro"><p>' + esc(T("greeting")(p.first_name || (RU ? "друг" : "friend"))) + '</p><h1>' + esc(RU ? "твоя подписка" : "your subscription") + '</h1></header>' +
        '<div class="cabin-hero"><div class="cabinet-effect" data-cabinet-effect="molten" aria-hidden="true"></div><div class="hero-data"><div class="hero-top"><div class="hero-plan-group"><span class="hero-eyebrow">' + esc(RU ? "текущий тариф" : "current plan") + '</span><span class="hero-plan">' + esc(s.tariff_name || "deytt./vpn") + '</span></div><span class="badge ' + (s.active ? "ok" : "off") + '">' + (s.active ? '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="m3 8 3 3 7-7"/></svg>' : '') + esc(status) + '</span></div>' +
        (count ? '<div class="cabin-count"><strong>' + esc(count) + '</strong><span>' + esc(unit) + '</span></div>' : '<h1>' + esc(s.active ? T("active") : RU ? "подключим тебя?" : "ready to connect?") + '</h1>') +
        (s.active && s.expires_at ? '<p class="expiry-line">' + esc(RU ? "действует до " : "valid until ") + esc(fmtDate(s.expires_at)) + '</p>' : '') +
        '<div class="hero-stats"><div><span>' + esc(RU ? "устройств в тарифе" : "devices in your plan") + '</span><b>' + (s.device_limit || "∞") + '</b></div>' +
        (s.traffic_total_bytes != null ? '<div><span>' + esc(T("traffic")) + '</span><b>' + mb(s.traffic_total_bytes) + '</b></div>' : '') + '</div></div></div>';
    }
    function renderAccount(panel) {
      var p = state.me.profile;
      var name = (p.first_name || "d").trim() || "d";
      var initial = typeof Intl.Segmenter === "function" ? Array.from(new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(name))[0].segment : Array.from(name)[0];
      panel.innerHTML = '<div class="cabin-card account-card"><div class="avatar-letter" aria-hidden="true">' + esc(initial) + '</div><div class="account-copy"><h2 dir="auto">' + esc(p.first_name || "deytt./vpn") + '</h2><p class="note">' + esc(p.username ? "@" + p.username : "telegram") + '</p></div></div>' +
        '<div class="cabin-card action-list"><button id="account-support">' + esc(T("support")) + '<span>↗</span></button>' +
        '<button id="account-bot">' + esc(T("openBot")) + '<span>↗</span></button>' +
        '<button id="account-ref">' + esc(RU ? "пригласить друга" : "invite a friend") + '<span>→</span></button>' +
        '<button id="account-settings">' + esc(RU ? "настройки бота" : "bot settings") + '<span>→</span></button></div>' +
        '<div class="legal-links"><a href="https://deytt.space/info/#privacy" id="legal-privacy">' + esc(T("privacy")) + '</a><a href="https://deytt.space/info/#terms" id="legal-terms">' + esc(T("terms")) + '</a></div>';
      bind("account-support", function () { openUrl("https://t.me/deytt_support"); });
      bind("account-bot", function () { openUrl("https://t.me/deyttbot"); });
      bind("account-ref", function () { switchView("ref"); });
      bind("account-settings", function () { switchView("cfg"); });
      ["legal-privacy", "legal-terms"].forEach(function (id) { bind(id, function (e) { e.preventDefault(); openUrl(this.href); }); });
    }
    function renderSub(panel) {
      var s = state.me.profile.subscription;
      var html = '<div class="subscription-actions">' +
        (s.traffic_limit_bytes ? '<div class="kv"><span>' + esc(RU ? "квота" : "quota") + '</span><b>' + mb(s.traffic_used_bytes) + ' / ' + mb(s.traffic_limit_bytes) + '</b></div>' : '') +
        '<div class="sub-actions">';
      if (!s.paid_active || s.expires_at && s.device_limit) {
        html += '<button class="tg-button primary" id="go-plans">' + esc(s.paid_active ? (RU ? "продлить подписку" : "renew subscription") : RU ? "выбрать тариф" : "choose a plan") + '</button>';
      } else if (s.unlimited_time || !s.expires_at) html += '<p class="note">' + esc(RU ? "бессрочная подписка — продлевать не нужно" : "unlimited subscription — no renewal needed") + '</p>';
      else html += '<button class="tg-button quiet" id="go-support">' + esc(RU ? "продление через поддержку" : "renew through support") + '</button>';
      html += '<button class="tg-button quiet" id="go-connect">' + esc(RU ? "подключить устройство" : "connect a device") + '<span aria-hidden="true">→</span></button></div></div>' +
        '<details class="cabin-card disclosure"><summary>' + esc(RU ? "есть промокод?" : "have a promo code?") + '</summary><form id="promo-form"><label class="sr-only" for="promo-in">' + esc(T("promoCode")) + '</label><div class="link-box"><input class="field" id="promo-in" placeholder="' + esc(T("promoCode")) + '" autocomplete="off" autocapitalize="none" autocorrect="off" enterkeyhint="done" maxlength="64" required><button class="tg-button blue link-btn" type="submit" id="promo-go">' + esc(T("promoApply")) + '</button></div><div id="promo-msg" role="status"></div></form></details>';
      panel.innerHTML = html;
      bind("go-plans", function () { switchView("plans"); });
      bind("go-support", function () { openUrl("https://t.me/deytt_support"); });
      bind("go-connect", function () { switchView("keys"); });
      document.getElementById("promo-form").addEventListener("submit", function (e) {
        e.preventDefault();
        var input = panel.querySelector("#promo-in"), msg = panel.querySelector("#promo-msg"), btn = panel.querySelector("#promo-go");
        if (!input.value.trim() || btn.disabled) return;
        btnBusy(btn, true);
        api("/promo", { method: "POST", body: { code: input.value.trim() } }).then(function (res) {
          btnBusy(btn, false);
          if (res.data.ok) {
            haptic("ok"); state.tariffs = null;
            if (res.data.profile_response) {
              state.me = res.data.profile_response; renderHero();
              if (panel.isConnected) renderSub(panel);
            } else refreshMe();
            toast(T("promoOk"));
          } else msg.innerHTML = '<div class="notice bad">' + esc(promoError(res.data.error)) + '</div>';
        }).catch(function () { btnBusy(btn, false); msg.innerHTML = '<div class="notice bad">' + esc(T("netErr")) + '</div>'; });
      });
    }
    function promoError(code) {
      var map = {
        promo_invalid: RU ? "промокод не найден" : "promo not found",
        promo_already_used: RU ? "ты уже использовал этот промокод" : "promo already used",
        promo_rate_limited: RU ? "слишком много попыток — подожди" : "too many attempts — wait a bit",
      };
      return map[code] || (RU ? "не удалось применить" : "could not redeem");
    }
    function mb(bytes) {
      var value = Number(bytes);
      if (!isFinite(value) || value <= 0) return "0 mb";
      var v = value / 1048576;
      return new Intl.NumberFormat(RU ? "ru-RU" : "en-GB", { maximumFractionDigits: v >= 1024 ? 1 : 0 }).format(v >= 1024 ? v / 1024 : v) + (v >= 1024 ? " gb" : " mb");
    }
    function btnBusy(btn, busy) {
      if (!btn) return;
      btn.dataset.label = btn.dataset.label || btn.textContent;
      btn.textContent = busy ? T("loading") : btn.dataset.label;
      btn.disabled = !!busy;
      btn.setAttribute("aria-busy", busy ? "true" : "false");
    }

    /* ── ключи ────────────────────────────────────────────────────────────── */
    function renderKeys(panel) {
      panel.innerHTML = '<div class="cabin-view is-active">' + skeletonCard() + "</div>";
      api("/keys").then(function (res) {
        if (res.status !== 200) { panel.innerHTML = noticeView(res); return; }
        if (!panel.isConnected) return;
        var k = res.data; state.keys = k;
        var awg = k.amneziawg, happ = k.happ;
        var html = '<div class="client-switch" role="group" aria-label="' + esc(RU ? "приложение для подключения" : "connection app") + '"><button type="button" data-client-choice="happ" aria-pressed="true">happ</button><button type="button" data-client-choice="awg" aria-pressed="false">amneziawg</button></div>';
        if (!happ.available && !awg.import_url) html += '<div class="cabin-card"><p class="note">' + esc(state.me.profile.subscription.active ? T("keysEmpty") : T("none")) + '</p><button class="tg-button blue" id="keys-empty-action">' + esc(state.me.profile.subscription.active ? T("openBot") : RU ? "выбрать тариф" : "choose a plan") + '</button></div>';
        html += '<div class="cabin-card client-panel" data-client-panel="happ"><h3>happ</h3>' +
          '<p class="note">' + esc(RU ? "добавь готовую подписку в приложение" : "add your ready-to-use subscription to the app") + "</p>" +
          (happ.available
            ? '<div class="btn-row">' +
              (happ.deep_link ? '<button class="tg-button blue" id="happ-open">' + esc(T("addHapp")) + '<span class="arrow">↗</span></button>' : "") +
              '<button class="tg-button quiet" id="happ-copy">' + esc(T("copy")) + "</button></div>"
            : '<p class="empty-line">' + esc(T("keysEmpty")) + "</p>") +
          (happ.devices && happ.devices.length
            ? '<p class="card-label" style="margin-top:14px">' + esc(T("onDevs")) + "</p><ul class=\"device-list\">" +
              happ.devices.map(function (d) {
                return "<li><span class=\"d-name\">" + esc([d.model, d.os].filter(Boolean).join(" · ") || "device") +
                  '</span><span class="d-meta">' + esc(d.blocked ? (RU ? "отключено" : "disconnected") : d.last_seen ? fmtDate(d.last_seen) : "") + "</span></li>";
              }).join("") + "</ul>" : "") +
          "</div>";
        html += '<div class="cabin-card client-panel" data-client-panel="awg"><h3>amneziawg</h3><p class="note">' + esc(RU ? "импортируй готовый ключ в приложение" : "import your ready-to-use key into the app") + '</p>' +
          (awg.active && awg.import_url
            ? '<div class="btn-row"><button class="tg-button blue" id="awg-import">' + esc(T("importAwg")) + '<span class="arrow">↗</span></button>' +
              '<button class="tg-button quiet" id="awg-copy-url">' + esc(T("copy")) + "</button></div>"
            : '<p class="empty-line">' + esc(T("keysEmpty")) + "</p>") +
          (awg.clients && awg.clients.length
            ? '<ul class="device-list" style="margin-top:12px">' + awg.clients.map(function (c) {
                return '<li><span class="d-name">' + esc(c.name) + '</span><span class="d-meta">' + esc(c.ip || "") + " · " + esc(c.created_at ? fmtDate(c.created_at) : "") + "</span></li>";
              }).join("") + "</ul>" : "") +
          "</div>";
        html += '<div class="cabin-card action-list"><button id="traffic-open">' + esc(RU ? "расход трафика" : "traffic usage") + '<span aria-hidden="true">→</span></button></div>';
        if (!state.me.profile.blocked) {
          html += '<details class="cabin-card disclosure"><summary>' + esc(RU ? "сброс ключей" : "reset keys") + "</summary>" +
            '<p class="note">' + esc(T("resetText")) + "</p>" +
            '<button class="tg-button danger-q" id="keys-reset">' + esc(T("resetTitle")) + "</button>" +
            '<div id="reset-msg" role="status"></div></details>';
        }
        panel.innerHTML = '<div class="cabin-view is-active">' + html + "</div>";
        function selectClient(name) {
          state.clientApp = name;
          panel.querySelectorAll("[data-client-choice]").forEach(function (btn) { btn.setAttribute("aria-pressed", btn.dataset.clientChoice === name ? "true" : "false"); });
          panel.querySelectorAll("[data-client-panel]").forEach(function (card) { card.hidden = card.dataset.clientPanel !== name; });
        }
        panel.querySelectorAll("[data-client-choice]").forEach(function (btn) { btn.addEventListener("click", function () { selectClient(btn.dataset.clientChoice); haptic(); }); });
        selectClient(state.clientApp);
        bind("keys-empty-action", function () { if (state.me.profile.subscription.active) openUrl("https://t.me/deyttbot"); else switchView("plans"); });
        bind("happ-open", function () { openUrl(happ.deep_link); });
        bind("happ-copy", function () { copyLabel(this, happ.sub_url); });
        bind("awg-import", function () { openUrl(awg.import_url); });
        bind("awg-copy-url", function () { copyLabel(this, awg.import_url); });
        bind("traffic-open", function () { switchView("traffic"); });
        bind("keys-reset", function () {
          if (!window.confirm(T("resetTitle") + "\n" + T("resetText"))) return;
          var btn = this;
          btnBusy(btn, true);
          api("/keys/reset", { method: "POST", body: { scope: "all" } }).then(function (res) {
            btnBusy(btn, false);
            var msg = panel.querySelector("#reset-msg");
            if (!panel.isConnected) return;
            if (res.data.ok) {
              haptic("ok");
              state.keys = null;
              refreshMe(function () { if (panel.isConnected && state.view === "keys") switchView("keys"); });
            } else { msg.innerHTML = '<div class="notice bad">' + esc(apiError(res)) + "</div>"; }
          }).catch(function () { btnBusy(panel.querySelector("#keys-reset"), false); toast(T("netErr")); });
        });
      }).catch(function () { panel.innerHTML = noticeView({ status: 503, data: { error: "network_error" } }); });
    }
    function bind(id, fn) { var el = document.getElementById(id); if (el) el.addEventListener("click", fn); }
    function reissueHint() {
      var panel = document.getElementById("panel");
      if (!panel) return;
      var hint = document.createElement("div");
      hint.className = "cabin-card";
      hint.innerHTML = '<button class="tg-button blue" id="reissue-bot">' + esc(T("openBot")) + '<span class="arrow">↗</span></button>';
      panel.appendChild(hint);
      bind("reissue-bot", function () { openUrl("https://t.me/deyttbot"); });
    }

    function trafficBlock(title, data, proxy) {
      if (!data) {
        return '<div class="cabin-card"><p class="card-label">' + esc(title) + '</p><p class="empty-line">' + esc(T("noTraffic")) + "</p></div>";
      }
      var html = '<div class="cabin-card"><p class="card-label">' + esc(title) + "</p>" +
        '<div class="kv"><span>' + esc(T("traffic")) + '</span><b class="mono">' + mb(data.used_bytes) + " / " + mb(data.quota_bytes) + "</b></div>" +
        (data.days_left != null ? '<div class="kv"><span>' + esc(T("days")) + '</span><b class="mono">' + data.days_left + "</b></div>" : "");
      if (proxy && data.keys && data.keys.length) {
        html += '<p class="card-label" style="margin-top:14px">' + esc(T("openProxy")) + '</p><ul class="device-list">' +
          data.keys.map(function (key, index) {
            return '<li><span class="d-name">' + esc(key.server_name || key.name || "proxy") + '</span>' +
              '<span class="d-meta">' + esc(mb(key.used_bytes)) + " · " + esc(String(key.curr_connects || 0)) +
              ' <button class="chip" data-proxy-index="' + index + '">' + esc(T("openProxy")) + "</button></span></li>";
          }).join("") + "</ul>";
      }
      return html + "</div>";
    }

    function renderTraffic(panel) {
      panel.innerHTML = '<div class="cabin-view is-active">' + skeletonCard() + "</div>";
      api("/traffic").then(function (res) {
        if (res.status !== 200) { panel.innerHTML = noticeView(res); return; }
        if (!panel.isConnected) return;
        state.traffic = res.data;
        panel.innerHTML = '<div class="cabin-view is-active">' +
          trafficBlock("amneziawg", state.traffic.awg, false) +
          trafficBlock("mtproto", state.traffic.proxy, true) +
          '<button class="tg-button quiet" id="traffic-refresh">' + esc(T("refresh")) + "</button></div>";
        panel.querySelectorAll("[data-proxy-index]").forEach(function (btn) {
          var key = state.traffic.proxy && state.traffic.proxy.keys && state.traffic.proxy.keys[Number(btn.dataset.proxyIndex)];
          if (key && key.link) btn.addEventListener("click", function () { openUrl(key.link); });
        });
        bind("traffic-refresh", function () { renderTraffic(panel); });
      }).catch(function () { panel.innerHTML = noticeView({ status: 503, data: { error: "network_error" } }); });
    }
    function skeletonCard() { return '<div class="skeleton l"></div>'; }
    function noticeView(res) { return '<div class="notice bad" role="status">' + esc(apiError(res)) + '</div><button class="tg-button quiet" data-retry-view>' + esc(T("retry")) + '</button>'; }
    function apiError(res) {
      var code = res.data && res.data.error ? res.data.error : "err_" + res.status;
      var map = { session_expired: RU ? "сессия истекла — открой кабинет заново" : "session expired — reopen the cabinet", blocked: T("blockedTitle"), rate_limited: RU ? "слишком часто — подожди минуту" : "too fast — wait a minute", channel_required: T("channelNeed") };
      map.network_error = T("netErr"); map.invalid_response = T("netErr");
      map.invalid_init_data = RU ? "данные входа устарели — закрой кабинет и открой его снова из бота" : "launch data expired — close and reopen the cabinet from the bot";
      map.extend_unavailable = RU ? "подписка изменилась — обнови кабинет" : "subscription changed — refresh the cabinet";
      map.subscription_active_extend_only = RU ? "подписка уже активна — выбери продление" : "subscription active — choose renewal";
      map.payment_unavailable = RU ? "оплата временно недоступна" : "payment temporarily unavailable";
      return map[code] || (RU ? "не удалось выполнить действие — попробуй снова" : "could not complete the action — try again");
    }

    /* ── тарифы и оплата ─────────────────────────────────────────────────── */
    function renderPlans(panel) {
      var load = state.tariffs ? Promise.resolve({ status: 200, data: state.tariffs }) : api("/tariffs");
      panel.innerHTML = '<div class="cabin-view is-active">' + skeletonCard() + "</div>";
      load.then(function (res) {
        if (res.status !== 200) { panel.innerHTML = noticeView(res); return; }
        if (!panel.isConnected) return;
        state.tariffs = res.data;
        var s = state.me.profile.subscription;
        var html = "";
        if (s.paid_active) {
          html += extendCard(s);
        } else {
          html += '<div class="cabin-card"><p class="card-label">' + esc(RU ? "готовые планы" : "ready plans") + '</p><div class="plan-grid">' +
            state.tariffs.tariffs.map(planCard).join("") + "</div></div>";
          html += customCard();
        }
        panel.innerHTML = '<div class="cabin-view is-active">' + html + "</div>";
        wirePlans(panel);
      }).catch(function () { panel.innerHTML = noticeView({ status: 503, data: { error: "network_error" } }); });
    }
    function planCard(t) {
      return '<div class="plan-card"><span class="name">' + esc(t.name) + "</span>" +
        '<span class="meta">' + t.devices + " " + esc(T("devices")) + " · " + t.months + " " + esc(T("monthsWord")) + "</span>" +
        '<div class="prices"><span class="price-chip">' + t.stars + " ⋆</span>" +
        '<span class="price-chip">' + t.rubles + " ₽</span></div>" +
        '<div class="buy"><button class="tg-button blue" data-buy="stars" data-kind="preset" data-plan="' + esc(t.code) + '">' + esc(T("buyStars")) + "</button>" +
        '<button class="tg-button quiet" data-buy="platega" data-kind="preset" data-plan="' + esc(t.code) + '">' + esc(T("buyCard")) + "</button></div></div>";
    }
    function sliderRow(kind, field, min, max, label) {
      var id = "q-" + kind + "-" + field;
      return '<div class="calc-row"><label for="' + id + '">' + esc(label) + '</label>' +
        '<input type="range" id="' + id + '" min="' + min + '" max="' + max + '" value="' + min + '">' +
        '<output id="o-' + id + '">' + min + "</output></div>";
    }
    function buyRow(kind, extraAttrs) {
      return '<div class="btn-row"><button class="tg-button blue" data-buy="stars" data-kind="' + kind + '" ' + (extraAttrs || "") + ">" + esc(T("buyStars")) + '</button>' +
        '<button class="tg-button quiet" data-buy="platega" data-kind="' + kind + '" ' + (extraAttrs || "") + ">" + esc(T("buyCard")) + "</button></div>";
    }
    function customCard() {
      return '<div class="cabin-card" data-qkind="custom"><p class="card-label">' + esc(T("customPlan")) + "</p>" +
        sliderRow("custom", "devices", 1, 10, T("customD")) +
        sliderRow("custom", "months", 1, 36, T("customM")) +
        '<div class="calc-total"><span>' + esc(T("total")) + '</span><b id="t-custom">—</b></div>' +
        buyRow("custom") + "</div>";
    }
    function extendCard(s) {
      var html = "";
      if (s.expires_at && s.device_limit) {
        html += '<div class="cabin-card" id="ext-block" data-qkind="add_time"><p class="card-label">' + esc(T("extend")) + "</p>" +
          '<p class="note">' + esc(s.tariff_name || "") + " · " + fmtDate(s.expires_at) + "</p>" +
          sliderRow("add_time", "months", 1, 36, T("monthsWord")) +
          '<div class="calc-total"><span>' + esc(T("total")) + '</span><b id="t-add_time">—</b></div>' +
          buyRow("add_time") + "</div>";
        if (s.device_limit < 10) {
          html += '<div class="cabin-card" data-qkind="add_devices"><p class="card-label">' + esc(T("addDevices")) + "</p>" +
            '<p class="note">' + esc(RU ? "докупка устройств до конца текущего срока" : "extra devices until the current expiry") + "</p>" +
            sliderRow("add_devices", "extra", 1, 10 - s.device_limit, T("devices")) +
            '<div class="calc-total"><span>' + esc(T("total")) + '</span><b id="t-add_devices">—</b></div>' +
            buyRow("add_devices") + "</div>";
        }
      } else {
        html += '<div class="cabin-card"><p class="card-label">' + esc(T("extend")) + "</p>" +
          '<p class="empty-line">' + esc(RU ? "бессрочная подписка — продлевать не нужно" : "unlimited subscription — nothing to renew") + "</p></div>";
      }
      return html;
    }
    function vnum(id, fallback) {
      var el = document.getElementById(id);
      var v = el ? parseInt(el.value, 10) : NaN;
      return isNaN(v) ? (fallback || 1) : v;
    }
    function popValue(el) { if (!el) return; el.classList.remove("value-pop"); void el.offsetWidth; el.classList.add("value-pop"); }
    function refreshQuote(card) {
      var kind = card.dataset.qkind;
      var out = card.querySelector("#t-" + kind); if (!out) return;
      var params = ["kind=" + kind];
      if (kind === "custom") params.push("devices=" + vnum("q-custom-devices", 1), "months=" + vnum("q-custom-months", 1));
      if (kind === "add_time") params.push("months=" + vnum("q-add_time-months", 1));
      if (kind === "add_devices") params.push("extra=" + vnum("q-add_devices-extra", 1));
      var revision = (card._quoteRevision || 0) + 1; card._quoteRevision = revision;
      var buttons = card.querySelectorAll("[data-buy]");
      buttons.forEach(function (btn) { btn.disabled = true; }); out.textContent = T("loading");
      clearTimeout(state.quoteTimers[kind]);
      state.quoteTimers[kind] = setTimeout(function () {
        api("/quote?" + params.join("&")).then(function (res) {
          if (!card.isConnected || card._quoteRevision !== revision) return;
          if (res.status === 200) {
            out.textContent = res.data.stars + " ⋆ / " + res.data.rubles + " ₽";
            buttons.forEach(function (btn) { btn.disabled = false; });
          } else out.textContent = apiError(res);
        }).catch(function () {
          if (card.isConnected && card._quoteRevision === revision) out.textContent = T("netErr");
        });
      }, 200);
    }
    function wirePlans(panel) {
      panel.oninput = function (e) {
        if (!e.target || e.target.type !== "range") return;
        var out = document.getElementById("o-" + e.target.id);
        if (out) out.textContent = e.target.value;
        var card = e.target.closest(".cabin-card");
        if (card) refreshQuote(card);
      };
      panel.querySelectorAll(".cabin-card[data-qkind]").forEach(refreshQuote);
      panel.querySelectorAll("[data-buy]").forEach(function (btn) {
        btn.addEventListener("click", function () { checkout(btn); });
      });
    }
    function checkout(btn) {
      if (state.busy) return;
      var kind = btn.dataset.kind, method = btn.dataset.buy;
      var body = { method: method, kind: kind };
      if (kind === "preset") body.plan = btn.dataset.plan;
      if (kind === "custom") { body.devices = vnum("q-custom-devices", 1); body.months = vnum("q-custom-months", 1); }
      if (kind === "add_time") body.months = vnum("q-add_time-months", 1);
      if (kind === "add_devices") body.extra = vnum("q-add_devices-extra", 1);
      state.busy = true; btnBusy(btn, true);
      api("/checkout", { method: "POST", body: body }).then(function (res) {
        btnBusy(btn, false); state.busy = false;
        if (res.status !== 200) { toast(apiError(res)); haptic("err"); return; }
        if (res.data.method === "stars") payStars(res.data.invoice_url);
        else payPlatega(res.data.pay_url, res.data.external_id);
      }).catch(function () { btnBusy(btn, false); state.busy = false; toast(T("netErr")); });
    }
    function payStars(url) {
      if (!tg || !tg.openInvoice) { toast(RU ? "открой кабинет внутри telegram" : "open the cabinet inside telegram"); return; }
      var before = entitlementSnapshot(state.me.profile.subscription);
      tg.openInvoice(url, function (status) {
        if (status === "paid") {
          paymentNotice(T("payPending"));
          pollChange(before);
        } else if (status === "pending") {
          paymentNotice(T("payPending")); toast(T("payPending")); pollChange(before, 12);
        } else if (status !== "cancelled") { toast(T("payFail")); haptic("err"); }
      });
    }
    function startPaymentPoll(check, interval, limit) {
      clearTimeout(state.paymentTimer);
      var run = ++state.paymentRun, tries = 0;
      function step() {
        if (run !== state.paymentRun) return;
        tries += 1;
        Promise.resolve().then(check).catch(function () { return false; }).then(function (done) {
          if (run !== state.paymentRun || done) return;
          if (tries >= limit) { paymentNotice(T("payPending")); toast(T("payPending")); return; }
          state.paymentTimer = setTimeout(step, interval);
        });
      }
      state.paymentTimer = setTimeout(step, interval);
    }
    function payPlatega(url, externalId) {
      if (!url || !externalId) { toast(T("payFail")); return; }
      openUrl(url); paymentNotice(T("payPending")); toast(T("payPending"));
      startPaymentPoll(function () {
        return api("/payment-status?external_id=" + encodeURIComponent(externalId), { noRetry: true }).then(function (res) {
          var st = res.data && res.data.status;
          if (res.status !== 200) return false;
          if (st === "paid" || st === "confirmed") {
            return refreshMe().then(function (ok) { if (ok) { paymentNotice(T("payOk")); toast(T("payOk")); haptic("ok"); } return ok; });
          }
          if (["failed", "cancelled", "canceled", "expired"].indexOf(st) >= 0) { paymentNotice(T("payFail")); toast(T("payFail")); return true; }
          return false;
        });
      }, 5000, 60);
    }
    function pollChange(beforeJson, maxTries) {
      startPaymentPoll(function () {
        return refreshMe().then(function (ok) {
          if (ok && entitlementSnapshot(state.me.profile.subscription) !== beforeJson) {
            paymentNotice(T("payOk")); toast(T("payOk")); haptic("ok"); return true;
          }
          return false;
        });
      }, 2500, maxTries || 12);
    }
    function refreshMe(cb) {
      return api("/me", { noRetry: true }).then(function (res) {
        if (res.status !== 200) return false;
        var changed = entitlementSnapshot(state.me.profile.subscription) !== entitlementSnapshot(res.data.profile.subscription);
        state.me = res.data; renderHero();
        var panel = document.getElementById("panel");
        if (changed && panel && state.view === "sub") renderSub(panel);
        if (changed && panel && state.view === "plans") renderPlans(panel);
        if (cb) cb(); return true;
      }).catch(function () { return false; });
    }
    function entitlementSnapshot(subscription) {
      // Traffic and device activity are not evidence that a payment was fulfilled.
      var fields = ["active", "paid_active", "access_type", "tariff_code", "expires_at", "unlimited_time", "device_limit", "traffic_limit_bytes"];
      return JSON.stringify(fields.map(function (key) { return subscription[key]; }));
    }
    function paymentNotice(text) {
      var el = document.getElementById("payment-feedback");
      if (el) { el.textContent = text; el.hidden = false; }
    }
    function toast(text) {
      var previous = document.getElementById("cabinet-toast"); if (previous) previous._dismiss();
      var el = document.createElement("div"); el.id = "cabinet-toast"; el.setAttribute("role", "status");
      el.className = "notice"; el.style.cssText = "position:fixed;left:50%;transform:translateX(-50%);bottom:calc(96px + env(safe-area-inset-bottom));z-index:90;max-width:88vw;box-shadow:0 8px 32px #00000016";
      el.textContent = text;
      document.body.appendChild(el);
      var remaining = 4500, started = Date.now(), timer;
      el._dismiss = function () { clearTimeout(timer); document.removeEventListener("visibilitychange", visibility); el.remove(); };
      function schedule() { started = Date.now(); timer = setTimeout(el._dismiss, remaining); }
      function visibility() {
        clearTimeout(timer);
        if (document.hidden) remaining = Math.max(0, remaining - (Date.now() - started));
        else schedule();
      }
      document.addEventListener("visibilitychange", visibility);
      if (!document.hidden) schedule();
    }

    /* ── рефералы ─────────────────────────────────────────────────────────── */
    function renderRef(panel) {
      panel.innerHTML = '<div class="cabin-view is-active">' + skeletonCard() + "</div>";
      var load = state.referral ? Promise.resolve({ status: 200, data: state.referral }) : api("/referral");
      load.then(function (res) {
        if (res.status !== 200) { panel.innerHTML = noticeView(res); return; }
        if (!panel.isConnected) return;
        state.referral = res.data;
        panel.innerHTML = '<div class="cabin-view is-active"><div class="cabin-card">' +
          '<p class="card-label">' + esc(T("refLink")) + "</p><h3>+" + res.data.reward_days + " " + esc(RU ? "дней за друга" : "days per friend") + "</h3>" +
          '<p class="note">' + esc(T("refHow").replace("%d", res.data.reward_days)) + "</p>" +
          '<div class="link-box"><code>' + esc(res.data.link) + '</code><button class="tg-button quiet" id="ref-copy">' + esc(T("copy")) + '</button></div>' +
          '<div class="btn-row"><button class="tg-button blue" id="ref-share">' + esc(T("share")) + '<span class="arrow">↗</span></button>' +
          '<span class="ref-count" id="ref-count">' + esc(T("invited")) + ": " + res.data.count + "</span></div>" +
          "</div></div>";
        bind("ref-copy", function () { copyLabel(this, res.data.link); });
        bind("ref-share", function () {
          openUrl("https://t.me/share/url?url=" + encodeURIComponent(res.data.link));
        });
      }).catch(function () { panel.innerHTML = noticeView({status: 503, data: {error: "network_error"}}); });
    }

    /* ── информация ──────────────────────────────────────────────────────── */
    function renderInfo(panel) {
      panel.innerHTML = '<div class="cabin-view is-active"><div class="cabin-card">' +
        '<p class="card-label">' + esc(T("infoTitle")) + '</p><h3>deytt.</h3><p class="note">' + esc(T("infoText")) + '</p>' +
        '<div class="btn-row"><a class="tg-button quiet" href="../info/#privacy">' + esc(T("privacy")) + '</a>' +
        '<a class="tg-button quiet" href="../info/#terms">' + esc(T("terms")) + '</a></div>' +
        '<div class="btn-row"><button class="tg-button blue" id="info-support">' + esc(T("support")) + '<span class="arrow">↗</span></button>' +
        '<button class="tg-button quiet" id="info-bot">' + esc(T("openBot")) + '<span class="arrow">↗</span></button></div>' +
        '</div></div>';
      bind("info-support", function () { openUrl("https://t.me/deytt_support"); });
      bind("info-bot", function () { openUrl("https://t.me/deyttbot"); });
    }

    /* ── настройки ────────────────────────────────────────────────────────── */
    function renderCfg(panel) {
      var p = state.me.profile;
      var langs = [["ru", "русский"], ["en", "english"], ["uk", "українська"], ["kk", "қазақша"]];
      var themes = [["theme1", T("theme1")], ["theme2", T("theme2")], ["theme3", T("theme3")]];
      panel.innerHTML = '<div class="cabin-view is-active">' +
        '<div class="cabin-card"><p class="card-label">' + esc(T("lang")) + '</p><p class="note">' + esc(T("settingsHint")) + "</p>" +
        '<div class="chip-row" id="cfg-langs">' + langs.map(function (l) {
          return '<button class="chip" data-v="' + l[0] + '" aria-pressed="' + (p.lang === l[0]) + '">' + esc(l[1]) + "</button>";
        }).join("") + "</div></div>" +
        '<div class="cabin-card"><p class="card-label">' + esc(T("botTheme")) + '</p><p class="note">' + esc(T("themeHint")) + "</p>" +
        '<div class="chip-row" id="cfg-themes">' + themes.map(function (theme) {
          return '<button class="chip" data-v="' + theme[0] + '" aria-pressed="' + ((p.ui_theme || "theme3") === theme[0]) + '">' + esc(theme[1]) + "</button>";
        }).join("") + "</div>" +
        "</div></div>";
      document.getElementById("cfg-langs").addEventListener("click", function (e) {
        var chip = e.target.closest(".chip"); if (!chip || this.dataset.busy === "true") return;
        var group = this; group.dataset.busy = "true"; group.querySelectorAll(".chip").forEach(function (c) { c.disabled = true; });
        api("/settings", { method: "POST", body: { lang: chip.dataset.v } }).then(function (res) {
          if (res.status === 200) {
            state.me.profile.lang = chip.dataset.v;
            RU = chip.dataset.v !== "en";
            haptic("ok"); shell();
          } else toast(apiError(res));
        }).catch(function () { toast(T("netErr")); }).finally(function () { group.dataset.busy = "false"; group.querySelectorAll(".chip").forEach(function (c) { c.disabled = false; }); });
      });
      document.getElementById("cfg-themes").addEventListener("click", function (e) {
        var chip = e.target.closest(".chip"); if (!chip || this.dataset.busy === "true") return;
        var group = this; group.dataset.busy = "true"; group.querySelectorAll(".chip").forEach(function (c) { c.disabled = true; });
        api("/settings", { method: "POST", body: { theme: chip.dataset.v } }).then(function (res) {
          if (res.status === 200) {
            this.querySelectorAll(".chip").forEach(function (c) { c.setAttribute("aria-pressed", c === chip ? "true" : "false"); });
            state.me.profile.ui_theme = chip.dataset.v; haptic("ok");
          } else toast(apiError(res));
        }.bind(this)).catch(function () { toast(T("netErr")); }).finally(function () { group.dataset.busy = "false"; group.querySelectorAll(".chip").forEach(function (c) { c.disabled = false; }); });
      });
    }

    /* ── boot ─────────────────────────────────────────────────────────────── */
    function boot() {
      if (state.booting) return;
      if (!IN_TG) {
        gateScreen({ title: T("notgTitle"), text: T("notgText"), button: T("openBot"), href: "https://t.me/deyttbot" });
        return;
      }
      state.booting = true;
      try {
        tg.ready(); tg.expand(); syncThemeButton();
      } catch (e) {}
      app.innerHTML = skeletonView();
      freshAuth().then(function (res) {
        if (res.status === 403 && res.data.error === "blocked") {
          gateScreen({ title: T("blockedTitle"), text: T("blockedText"), button: T("support"), href: "https://t.me/deytt_support" }); return;
        }
        if (res.status === 404 && res.data && res.data.error === "not_registered") {
          gateScreen({ title: T("regTitle"), text: T("regText"), button: T("openBot"), href: "https://t.me/deyttbot" });
          return;
        }
        if (res.status !== 200) {
          gateScreen({ title: T("netErr"), text: apiError(res), retry: true });
          return;
        }
        var launchUser = tg.initDataUnsafe && tg.initDataUnsafe.user;
        if (launchUser && String(res.data.profile.tg_id) !== String(launchUser.id)) {
          state.token = ""; gateScreen({ title: T("netErr"), text: T("netErr"), retry: true }); return;
        }
        state.me = res.data;
        if (state.me.profile.blocked) {
          gateScreen({ title: T("blockedTitle"), text: T("blockedText"), button: T("support"), href: "https://t.me/deytt_support" });
          return;
        }
        RU = state.me.profile.lang !== "en";
        shell();
      }).catch(function () {
        gateScreen({ title: T("netErr"), text: T("netErr"), retry: true });
      }).finally(function () { state.booting = false; });
    }
    function freshAuth() {
      return api("/auth", { method: "POST", body: { init_data: tg.initData } }).then(function (res) {
        if (res.status === 200 && res.data.token) {
          state.token = res.data.token;
          delete res.data.token;
        }
        return res;
      });
    }
    function adoptTelegramSdk() {
      var candidate = window.Telegram && window.Telegram.WebApp;
      if (!candidate || candidate === nativeTelegram) return;
      nativeTelegram = candidate; tg = candidate; IN_TG = !!tg.initData;
      try {
        tg.ready(); tg.expand();
        if (tg.BackButton) {
          tg.BackButton.onClick(function () { if (state.me) switchView(sectionFor(state.view)); });
          if (state.me && TABS.indexOf(state.view) === -1) tg.BackButton.show();
        }
      } catch (e) {}
      syncThemeButton();
      if (IN_TG && !state.me && !state.token) boot();
    }
    document.getElementById("telegram-sdk").addEventListener("load", adoptTelegramSdk);
    app.addEventListener("click", function (e) { if (e.target.closest("[data-retry-view]")) switchView(state.view); });
    document.addEventListener("visibilitychange", function () { if (!document.hidden && state.me && state.token) refreshMe(); });
    document.addEventListener("focusin", function (e) { if (e.target.matches("input:not([type=range]), textarea")) document.body.classList.add("keyboard-open"); });
    document.addEventListener("focusout", function () { setTimeout(function () { if (!document.activeElement.matches("input:not([type=range]), textarea")) document.body.classList.remove("keyboard-open"); }, 0); });
    initTheme();
    adoptTelegramSdk();
    boot();
  })();
