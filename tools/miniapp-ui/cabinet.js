
import { renderSupportView } from './support.js';
import { renderDevicesView } from './devices.js';
import { renderHelpView } from './help.js';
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
    var KEY_OPERATION_TIMEOUT = 195000;
    var nativeTelegram = null;
    var app = document.getElementById("app");
    var state = {
      token: "",
      me: null, tariffs: null, keys: null, referral: null, traffic: null,
      view: "sub", clientApp: "happ", busy: false, keyOperation:false, booting: false, quoteTimers: {}, paymentTimer: null, paymentRun: 0,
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
        buyStars: "⋆ stars", buyCard: "сбп / карты / крипта", perMonth: "/ мес",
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
        buyStars: "⋆ stars", buyCard: "sbp / cards / crypto", perMonth: "/ mo",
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
        var timer = controller ? setTimeout(function () { controller.abort(); }, opts.timeout || 8000) : null;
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
      try {
        if (localStorage.getItem("deytt-cabinet-theme") === "dark") {
          document.documentElement.dataset.theme = "dark";
        } else {
          delete document.documentElement.dataset.theme;
        }
      } catch (e) {}
      var btn = document.getElementById("theme-toggle");
      if (btn) btn.addEventListener("click", function () {
        var dark = document.documentElement.dataset.theme === "dark";
        setAppearance(dark ? 'light' : 'dark');
      });
      syncThemeButton();
    }
    function setAppearance(theme) {
      if (theme==='dark') document.documentElement.dataset.theme='dark'; else delete document.documentElement.dataset.theme;
      try {localStorage.setItem('deytt-cabinet-theme',theme);}catch(e){}
      document.querySelectorAll('[data-appearance]').forEach(function(btn){btn.setAttribute('aria-pressed',btn.dataset.appearance===theme?'true':'false');});
      haptic();syncThemeButton();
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
      return ["plans", "upgrade"].indexOf(view) >= 0 ? "sub" : ["traffic", "devices", "proxy", "exports"].indexOf(view) >= 0 ? "keys" :
        ["ref", "cfg", "info", "support", "help", "forget"].indexOf(view) >= 0 ? "account" : view;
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
    function updateTopbarTitle() {
      var el = document.getElementById("topbar-title");
      if (!el) return;
      var titles = { keys: RU ? "подключение" : "connect", account: T("account"), plans: RU ? "тариф и оплата" : "plan & payment", traffic: RU ? "трафик и прокси" : "traffic & proxy", ref: RU ? "пригласить друга" : "invite a friend", cfg: RU ? "настройки" : "settings", info: T("infoTitle"), support: RU ? "поддержка" : "support", devices: RU ? "твои устройства" : "your devices", help: RU ? "помощь" : "help", forget: RU ? "удаление аккаунта" : "delete account", proxy: RU ? "прокси для telegram" : "telegram proxy", upgrade: RU ? "настроить подписку" : "adjust subscription", exports: RU ? "ключи и приложения" : "keys & apps" };
      var child = TABS.indexOf(state.view) === -1;
      if (state.view === "sub" && state.me && state.me.profile) {
        var p = state.me.profile;
        var name = p.first_name || (RU ? "друг" : "friend");
        el.innerHTML = '<div class="topbar-intro"><p class="topbar-greeting">' + esc(T("greeting")(name)) + '</p><h1 class="topbar-heading">' + esc(RU ? "твоя подписка" : "your subscription") + '</h1></div>';
      } else if (child) {
        el.innerHTML = '<div class="topbar-intro"><button class="back-link" id="view-back">← ' + esc(RU ? "назад" : "back") + '</button><h1 class="topbar-heading">' + esc(titles[state.view] || "") + '</h1></div>';
        bind("view-back", function () { switchView(sectionFor(state.view)); });
      } else if (titles[state.view]) {
        el.innerHTML = '<div class="topbar-intro"><h1 class="topbar-heading">' + esc(titles[state.view]) + '</h1></div>';
      } else {
        el.innerHTML = "";
      }
    }
    function switchView(view) {
      state.view = view;
      Object.keys(state.quoteTimers).forEach(function (key) { clearTimeout(state.quoteTimers[key]); });
      app.querySelectorAll(".cabin-tab").forEach(function (b) {
        if (b.dataset.tab === sectionFor(view)) b.setAttribute("aria-current", "page");
        else b.removeAttribute("aria-current");
      });
      document.getElementById("hero").hidden = view !== "sub";
      updateTopbarTitle();
      var host = document.getElementById("view");
      var child = TABS.indexOf(view) === -1;
      host.innerHTML = '<div class="cabin-view is-active" id="panel"></div>';
      var panel = document.getElementById("panel"); panel.dataset.view = view;
      ({ sub: renderSub, keys: renderKeys, account: renderAccount, plans: renderPlans, ref: renderRef, traffic: renderTraffic, info: renderInfo, cfg: renderCfg, support: renderSupport, devices: renderDevices, help: renderHelp, forget: renderForget, proxy: renderProxy, upgrade: renderUpgrade, exports: renderExports })[view](panel);
      if (tg && tg.BackButton) { try { child ? tg.BackButton.show() : tg.BackButton.hide(); } catch (e) {} }
      window.scrollTo({ top: 0, behavior: "instant" });
      var heading = document.querySelector(".topbar-heading") || host.querySelector("h1") || document.querySelector("h1"); if (heading) heading.focus({ preventScroll: true });
    }
    function renderHero() {
      if (!state.me || !document.getElementById("hero")) return;
      updateTopbarTitle();
      var p = state.me.profile, s = p.subscription;
      var status = s.active ? T("active") : s.access_type === "none" ? T("none") : T("expired");
      var count = s.unlimited_time ? "∞" : s.active && s.expires_at ? String(daysLeft(s.expires_at)) : "";
      var unit = s.unlimited_time ? T("forever") : RU ? (new Intl.PluralRules("ru").select(Number(count)) === "one" ? "день остался" : new Intl.PluralRules("ru").select(Number(count)) === "few" ? "дня осталось" : "дней осталось") : "days left";
      document.getElementById("hero").innerHTML =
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
      panel.innerHTML = '<div class="cabin-card account-card"><div class="cabinet-effect" data-cabinet-effect="plasma" aria-hidden="true"></div><div class="avatar-letter" aria-hidden="true">' + esc(initial) + '</div><div class="account-copy"><p class="profile-eyebrow">' + esc(RU ? "твой deytt" : "your deytt") + '</p><h2 dir="auto">' + esc(p.first_name || "deytt./vpn") + '</h2><p class="note">' + esc(p.username ? "@" + p.username : "telegram") + '</p></div>' +
        (p.service_days != null ? '<p class="profile-since">' + esc(RU ? "с нами с " : "with us since ") + esc(fmtDate(p.registered_at)) + '</p>' : '') + '</div>' +
        '<div class="section-caption">' + esc(RU ? "твой доступ" : "your access") + '</div><div class="cabin-card action-list">' +
        navRow("account-devices", RU ? "устройства" : "devices", RU ? "управляй своим доступом" : "manage your access", "devices") +
        navRow("account-ref", RU ? "пригласить друга" : "invite a friend", RU ? "ссылка и бонусные дни" : "your link and bonus days", "gift") +
        navRow("account-settings", RU ? "настройки" : "settings", RU ? "язык и оформление" : "language & appearance", "settings") + '</div>' +
        '<div class="section-caption">' + esc(RU ? "всегда рядом" : "here to help") + '</div><div class="cabin-card action-list">' +
        navRow("account-support", T("support"), RU ? "вопросы и история переписки" : "requests and conversation", "support") +
        navRow("account-help", RU ? "как всё работает" : "how it works", RU ? "подключение и ответы на вопросы" : "connection guides & answers", "book") +
        navRow("account-bot", T("openBot"), RU ? "перейти в чат telegram" : "open telegram chat", "chat") + '</div>' +
        '<div class="legal-links"><a href="https://deytt.space/info/#privacy" id="legal-privacy">' + esc(T("privacy")) + '</a><a href="https://deytt.space/info/#terms" id="legal-terms">' + esc(T("terms")) + '</a></div>';
      loadOwnAvatar(panel.querySelector('.avatar-letter'));
      bind("account-support", function () { switchView("support"); });
      bind("account-devices", function () { switchView("devices"); });
      bind("account-help", function () { switchView("help"); });
      bind("account-bot", function () { openUrl("https://t.me/deyttbot"); });
      bind("account-ref", function () { switchView("ref"); });
      bind("account-settings", function () { switchView("cfg"); });
      ["legal-privacy", "legal-terms"].forEach(function (id) { bind(id, function (e) { e.preventDefault(); openUrl(this.href); }); });
    }
    function uiIcon(name) {
      var paths = { devices:'<rect x="3" y="4" width="12" height="11" rx="2"/><rect x="16" y="9" width="5" height="11" rx="1"/><path d="M7 20h6M10 15v5"/>', gift:'<rect x="4" y="8" width="16" height="4" rx="1"/><path d="M6 12v8h12v-8M12 8v12"/><path d="M12 8C6 8 6 2 9 3c2 0 3 5 3 5Zm0 0c6 0 6-6 3-5-2 0-3 5-3 5Z"/>', settings:'<path d="m9 3-1 3-3 1 1 3-2 2 2 2-1 3 3 1 1 3h6l1-3 3-1-1-3 2-2-2-2 1-3-3-1-1-3Z"/><circle cx="12" cy="12" r="3"/>', support:'<path d="M4 13v-2a8 8 0 0 1 16 0v2M20 16v1a4 4 0 0 1-4 4h-3"/><rect x="3" y="12" width="4" height="6" rx="2"/><rect x="17" y="12" width="4" height="6" rx="2"/>', book:'<path d="M12 5v15M3 4h4a7 7 0 0 1 5 2 7 7 0 0 1 5-2h4v15h-4a7 7 0 0 0-5 2 7 7 0 0 0-5-2H3Z"/>', chat:'<path d="M20 14a4 4 0 0 1-4 4H8l-5 3V7a4 4 0 0 1 4-4h9a4 4 0 0 1 4 4Z"/><path d="M7 8h10M7 12h7"/>', key:'<circle cx="8" cy="9" r="4"/><path d="m11 12 8 8 2-2-2-2 2-2-2-2-2 2"/>', traffic:'<path d="M5 19V9M12 19V4M19 19v-6"/>' };
      return '<svg viewBox="0 0 24 24" aria-hidden="true">' + (paths[name] || paths.key) + '</svg>';
    }
    function navRow(id, title, description, icon) {
      return '<button id="' + id + '" type="button"><span class="row-icon">' + uiIcon(icon) + '</span><span class="row-copy"><strong>' + esc(title) + '</strong><small>' + esc(description) + '</small></span><span class="row-arrow" aria-hidden="true">→</span></button>';
    }
    function loadOwnAvatar(slot) {
      if (!slot || !state.token) return;
      var controller = new AbortController(), timeout = setTimeout(function () { controller.abort(); }, 8000);
      fetch(API + '/me/avatar', { headers:{'X-TG-App-Token':state.token}, signal:controller.signal }).then(function (res) {
        if (res.status !== 200 || !/^image\/(png|jpeg|webp)$/.test(res.headers.get('content-type') || '')) return null;
        return res.blob();
      }).then(function (blob) {
        if (!blob || blob.size > 2 * 1024 * 1024 || !slot.isConnected) return;
        var reader = new FileReader(); reader.onload = function () {
          if (!slot.isConnected) return;
          var img = document.createElement('img'); img.alt = ''; img.src = reader.result; img.onload = function () { if(slot.isConnected)slot.appendChild(img); };
        }; reader.readAsDataURL(blob);
      }).catch(function () {}).finally(function () { clearTimeout(timeout); });
    }
    function renderSupport(panel) { renderSupportView({ panel:panel, api:api, esc:esc, ru:RU, toast:toast, confirm:window.confirm.bind(window), openUrl:openUrl }); }
    function renderDevices(panel) { renderDevicesView({ panel:panel, api:api, esc:esc, ru:RU, toast:toast, confirm:window.confirm.bind(window) }); }
    function renderHelp(panel) { renderHelpView({ panel:panel, esc:esc, ru:RU, openUrl:openUrl, onConnect:function () { switchView('keys'); }, onSupport:function () { switchView('support'); }, onAbout:function () { switchView('info'); } }); }
    function renderForget(panel) {
      panel.innerHTML = '<div class="cabin-card"><h2>' + esc(RU ? 'сначала сохрани важное' : 'save what you need first') + '</h2><p class="note">' + esc(RU ? 'удаление профиля, подписки и ключей подтверждается в боте. скопируй команду, отправь её в чат deytt и внимательно прочитай подтверждение.' : 'profile, subscription and key deletion is confirmed in the bot. copy the command, send it to deytt and read the confirmation.') + '</p><div class="command-box"><code>/forget_me</code><button class="chip" id="forget-copy">' + esc(T('copy')) + '</button></div><button class="tg-button primary" id="forget-bot">' + esc(T('openBot')) + '</button></div>';
      bind('forget-copy', function () { copyLabel(this, '/forget_me'); }); bind('forget-bot', function () { openUrl('https://t.me/deyttbot'); });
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
        '<div class="quick-grid"><button id="quick-devices"><span class="row-icon">' + uiIcon('devices') + '</span><strong>' + esc(RU ? 'устройства' : 'devices') + '</strong><small>' + esc(RU ? 'управление доступом' : 'manage access') + '</small></button><button id="quick-support"><span class="row-icon">' + uiIcon('support') + '</span><strong>' + esc(RU ? 'поддержка' : 'support') + '</strong><small>' + esc(RU ? 'мы на связи' : 'here to help') + '</small></button></div>' +
        '<details class="cabin-card disclosure"><summary>' + esc(RU ? "есть промокод?" : "have a promo code?") + '</summary><form id="promo-form"><label class="sr-only" for="promo-in">' + esc(T("promoCode")) + '</label><div class="link-box"><input class="field" id="promo-in" placeholder="' + esc(T("promoCode")) + '" autocomplete="off" autocapitalize="none" autocorrect="off" enterkeyhint="done" maxlength="64" required><button class="tg-button blue link-btn" type="submit" id="promo-go">' + esc(T("promoApply")) + '</button></div><div id="promo-msg" role="status"></div></form></details>';
      panel.innerHTML = html;
      bind("go-plans", function () { switchView("plans"); });
      bind("go-support", function () { openUrl("https://t.me/deytt_support"); });
      bind("go-connect", function () { switchView("keys"); });
      bind('quick-devices', function () { switchView('devices'); }); bind('quick-support', function () { switchView('support'); });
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
        var html = '<div class="client-switch" role="group" aria-label="' + esc(RU ? "приложение для подключения" : "connection app") + '">' +
          '<button type="button" data-client-choice="happ" aria-pressed="true">happ</button>' +
          '<button type="button" data-client-choice="connect" aria-pressed="false">./connect</button>' +
          '<button type="button" data-client-choice="awg" aria-pressed="false">amneziawg</button>' +
          '</div>';
        if (!happ.available && !awg.import_url) html += '<div class="cabin-card"><p class="note">' + esc(state.me.profile.subscription.active ? T("keysEmpty") : T("none")) + '</p><button class="tg-button blue" id="keys-empty-action">' + esc(state.me.profile.subscription.active ? (RU ? 'создать ключи' : 'create keys') : RU ? "выбрать тариф" : "choose a plan") + '</button></div>';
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
          '<p class="note" style="margin-top:14px;font-size:12.5px;color:var(--copy)">' + esc(RU ? "также доступно наше приложение " : "also available as our app ") + '<button type="button" class="back-link" id="happ-to-connect" style="display:inline;min-height:auto;font-size:12.5px;font-weight:600;vertical-align:baseline">./connect (пк и телефоны)</button></p>' +
          "</div>";
        html += '<div class="cabin-card client-panel" data-client-panel="connect"><h3>deytt./connect</h3>' +
          '<p class="note">' + esc(RU ? "наше приложение для пк и телефонов" : "our app for pc and phones") + "</p>" +
          '<div class="btn-row"><button class="tg-button blue" id="connect-download">' + esc(RU ? "скачать ./connect" : "download ./connect") + '<span class="arrow">↗</span></button></div>' +
          '<div class="btn-row" style="margin-top:8px"><button class="tg-button quiet" id="connect-win">' + esc(RU ? "windows (пк)" : "windows (pc)") + '<span class="arrow">↗</span></button>' +
          '<button class="tg-button quiet" id="connect-apk">' + esc(RU ? "android (телефон)" : "android (phone)") + '<span class="arrow">↗</span></button></div>' +
          '<p class="note" style="margin-top:14px;margin-bottom:0">' + esc(RU ? "вход в один клик через telegram · выбор маршрута на интерактивном глобусе · без ручной настройки ключей" : "one-click telegram sign-in · interactive globe route selection · no manual key configuration") + "</p>" +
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
          '<p class="note" style="margin-top:14px;font-size:12.5px;color:var(--copy)">' + esc(RU ? "также доступно наше приложение " : "also available as our app ") + '<button type="button" class="back-link" id="awg-to-connect" style="display:inline;min-height:auto;font-size:12.5px;font-weight:600;vertical-align:baseline">./connect (пк и телефоны)</button></p>' +
          "</div>";
        html += '<div class="cabin-card action-list">' + navRow('traffic-open', RU ? 'трафик и прокси' : 'traffic & proxy', RU ? 'квоты и подключение telegram' : 'quotas & telegram connection', 'traffic') + navRow('keys-devices', RU ? 'подключённые устройства' : 'connected devices', RU ? 'отключить или вернуть доступ' : 'revoke or restore access', 'devices') + navRow('keys-exports', RU ? 'все ключи и приложения' : 'all keys & apps', RU ? 'amneziawg 1.5 · 3.1 · ./connect' : 'amneziawg 1.5 · 3.1 · ./connect', 'key') + '</div>';
        if (!state.me.profile.blocked) {
          html += '<details class="cabin-card disclosure"><summary>' + esc(RU ? "сброс ключей" : "reset keys") + "</summary>" +
            '<p class="note">' + esc(T("resetText")) + "</p>" +
            '<button class="tg-button danger-q" id="keys-reset">' + esc(T("resetTitle")) + "</button>" +
            '<label class="reset-scope"><span>' + esc(RU ? 'какие ключи обновить' : 'keys to renew') + '</span><select class="field" id="keys-reset-scope"><option value="all">' + esc(RU ? 'все ключи' : 'all keys') + '</option><option value="happ">happ</option><option value="awg">amneziawg</option></select></label><div id="reset-msg" role="status"></div></details>';
        }
        panel.innerHTML = '<div class="cabin-view is-active">' + html + "</div>";
        function selectClient(name) {
          state.clientApp = name;
          panel.querySelectorAll("[data-client-choice]").forEach(function (btn) { btn.setAttribute("aria-pressed", btn.dataset.clientChoice === name ? "true" : "false"); });
          panel.querySelectorAll("[data-client-panel]").forEach(function (card) { card.hidden = card.dataset.clientPanel !== name; });
        }
        panel.querySelectorAll("[data-client-choice]").forEach(function (btn) { btn.addEventListener("click", function () { selectClient(btn.dataset.clientChoice); haptic(); }); });
        selectClient(state.clientApp);
        bind("keys-empty-action", function () { if (state.me.profile.subscription.active) generateKeys(this); else switchView("plans"); });
        bind("happ-open", function () { openUrl(happ.deep_link); });
        bind("happ-copy", function () { copyLabel(this, happ.sub_url); });
        bind("happ-to-connect", function () { selectClient("connect"); haptic(); });
        bind("connect-download", function () { openUrl("https://deytt.space/download/"); });
        bind("connect-win", function () { openUrl("https://deytt.space/download/#windows"); });
        bind("connect-apk", function () { openUrl("https://deytt.space/download/#android"); });
        bind("awg-import", function () { openUrl(awg.import_url); });
        bind("awg-copy-url", function () { copyLabel(this, awg.import_url); });
        bind("awg-to-connect", function () { selectClient("connect"); haptic(); });
        bind("traffic-open", function () { switchView("traffic"); });
        bind('keys-devices', function () { switchView('devices'); }); bind('keys-exports', function () { switchView('exports'); });
        bind("keys-reset", function () {
          if(state.keyOperation){toast(RU ? 'операция с ключами ещё выполняется' : 'key operation is still running');return;}
          var scope = panel.querySelector('#keys-reset-scope').value;
          var scopeName=scope==='all' ? (RU ? 'все ключи' : 'all keys') : scope==='awg' ? 'amneziawg' : 'happ';
          if (!window.confirm((RU ? 'обновить ' : 'renew ') + scopeName + '?\n' + (RU ? 'сохранённые профили потребуется добавить заново.' : 'saved profiles will need to be imported again.'))) return;
          var btn = this;
          state.keyOperation=true;
          btnBusy(btn, true);
          api("/keys/reset", { method: "POST", timeout:KEY_OPERATION_TIMEOUT, body: { scope: scope } }).then(function (res) {
            btnBusy(btn, false);
            var msg = panel.querySelector("#reset-msg");
            if (!panel.isConnected) return;
            if (res.data.ok) {
              haptic("ok");
              state.keys = null;
              refreshMe(function () { if (panel.isConnected && state.view === "keys") switchView("keys"); });
            } else { msg.innerHTML = '<div class="notice bad">' + esc(apiError(res)) + "</div>"; }
          }).catch(function () { toast(RU ? 'не удалось получить ответ. обнови список ключей: операция могла завершиться на сервере.' : 'no response received. refresh your keys: the server operation may have completed.'); }).finally(function(){state.keyOperation=false;btnBusy(btn,false);});
        });
      }).catch(function () { panel.innerHTML = noticeView({ status: 503, data: { error: "network_error" } }); });
    }
    function bind(id, fn) { var el = document.getElementById(id); if (el) el.addEventListener("click", fn); }
    function generateKeys(btn) {
      if (btn.disabled) return;
      if(state.keyOperation){toast(RU ? 'операция с ключами ещё выполняется' : 'key operation is still running');return;}
      state.keyOperation=true;
      btnBusy(btn, true);
      toast(RU ? 'готовим ключи — это может занять немного времени' : 'preparing keys — this may take a moment');
      api('/keys/generate', {method:'POST', timeout:KEY_OPERATION_TIMEOUT}).then(function(res){
        if (res.status!==200 || !res.data.ok) { toast(apiError(res)); return; }
        state.keys=null;
        return refreshMe().then(function(){ if (state.view==='keys' || state.view==='exports') switchView(state.view); toast(RU ? 'ключи готовы' : 'keys are ready'); });
      }).catch(function(){toast(RU ? 'не удалось получить ответ. обнови список ключей: операция могла завершиться на сервере.' : 'no response received. refresh your keys: the server operation may have completed.');}).finally(function(){state.keyOperation=false;btnBusy(btn,false);});
    }
    function renderExports(panel) {
      panel.innerHTML = skeletonCard();
      api('/keys').then(function(res){
        if (!panel.isConnected) return;
        if (res.status!==200) { panel.innerHTML=noticeView(res); return; }
        var awg=res.data.amneziawg, happ=res.data.happ;
        panel.innerHTML='<div class="cabin-card"><p class="card-label">amneziawg</p><h2>' + esc(RU ? 'выбери версию приложения' : 'choose your app version') + '</h2><p class="note">' + esc(RU ? 'готовая подписка откроется на странице импорта. выбери нужный сервер там.' : 'your subscription opens on the import page. select the server there.') + '</p><div class="btn-row">' +
          (awg.import_url ? '<button class="tg-button blue" data-import-version="31">amneziawg 3.1 ↗</button><button class="tg-button quiet" data-import-version="15">amneziawg 1.5 ↗</button>' : '<p class="note">' + esc(T('keysEmpty')) + '</p>') + '</div></div>' +
          '<div class="cabin-card"><p class="card-label">happ</p><h2>' + esc(RU ? 'одна подписка для всех маршрутов' : 'one subscription for your routes') + '</h2><div class="btn-row">' + (happ.available ? '<button class="tg-button blue" id="export-happ">' + esc(T('addHapp')) + ' ↗</button><button class="tg-button quiet" id="export-copy">' + esc(T('copy')) + '</button>' : '') + '</div></div>' +
          '<div class="cabin-card"><p class="card-label">deytt./connect</p><h2>' + esc(RU ? 'на телефоне и компьютере' : 'on phone & desktop') + '</h2><p class="note">' + esc(RU ? 'установи приложение и войди через свой telegram.' : 'install the app and sign in with your telegram.') + '</p><button class="tg-button primary" id="connect-download">' + esc(RU ? 'скачать ./connect' : 'download ./connect') + ' ↗</button></div>' +
          (state.me.profile.subscription.active ? '<button class="tg-button quiet" id="keys-generate">' + esc(RU ? 'подготовить недостающие ключи' : 'prepare missing keys') + '</button>' : '');
        panel.querySelectorAll('[data-import-version]').forEach(function(btn){btn.addEventListener('click',function(){var url=new URL(awg.import_url);url.searchParams.set('version',btn.dataset.importVersion);openUrl(url.href);});});
        bind('export-happ',function(){openUrl(happ.deep_link || happ.sub_url);}); bind('export-copy',function(){copyLabel(this,happ.sub_url);});
        bind('connect-download',function(){openUrl('https://deytt.space/download/');}); bind('keys-generate',function(){generateKeys(this);});
      }).catch(function(){if(panel.isConnected)panel.innerHTML=noticeView({status:503,data:{error:'network_error'}});});
    }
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
          '<div class="btn-row"><button class="tg-button primary" id="traffic-proxy">' + esc(RU ? 'подключить или продлить прокси' : 'start or renew proxy') + '</button><button class="tg-button quiet" id="traffic-refresh">' + esc(T("refresh")) + "</button></div></div>";
        panel.querySelectorAll("[data-proxy-index]").forEach(function (btn) {
          var key = state.traffic.proxy && state.traffic.proxy.keys && state.traffic.proxy.keys[Number(btn.dataset.proxyIndex)];
          if (key && key.link) btn.addEventListener("click", function () { openUrl(key.link); });
        });
        bind("traffic-refresh", function () { renderTraffic(panel); });
        bind('traffic-proxy', function () { switchView('proxy'); });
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
      map.keys_unavailable = RU ? 'не удалось подготовить ключи — попробуй ещё раз или напиши поддержке' : 'could not prepare keys — retry or contact support';
      map.key_generation_unavailable = RU ? 'выдача этой версии ключей сейчас недоступна' : 'these keys are currently unavailable';
      map.keys_busy = RU ? 'операция с ключами ещё выполняется — проверь их через немного времени' : 'a key operation is still running — check your keys shortly';
      map.subscription_required = RU ? 'сначала подключи VPN-подписку' : 'activate a VPN subscription first';
      map.proxy_only = RU ? 'этот тариф даёт доступ к прокси; для VPN выбери подписку' : 'this plan includes proxy access; choose a VPN subscription for VPN keys';
      map.proxy_grant_unavailable = RU ? 'включённая выдача прокси недоступна — можно выбрать отдельный пакет' : 'included proxy grant is unavailable — choose a separate package';
      map.proxy_grant_subscription_required = RU ? 'включённый прокси доступен с активной платной VPN-подпиской' : 'included proxy needs an active paid VPN subscription';
      map.required_channel = T('channelNeed');
      map.required_channel_check_failed = RU ? 'не удалось проверить канал — попробуй позже' : 'could not verify channel membership — retry later';
      map.channel_check_unavailable = map.required_channel_check_failed;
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
        if (s.paid_active && s.expires_at && s.device_limit) html += '<button class="tg-button quiet" id="go-upgrade">' + esc(RU ? 'изменить срок и устройства вместе' : 'adjust term and devices together') + '</button>';
        panel.innerHTML = '<div class="cabin-view is-active">' + html + "</div>";
        wirePlans(panel);
        bind('go-upgrade', function () { switchView('upgrade'); });
      }).catch(function () { panel.innerHTML = noticeView({ status: 503, data: { error: "network_error" } }); });
    }
    function planCard(t) {
      var key = 'preset_' + t.code;
      return '<div class="plan-card" data-qkind="' + esc(key) + '" data-kind="preset" data-plan="' + esc(t.code) + '"><span class="name">' + esc(t.name) + "</span>" +
        '<span class="meta">' + t.devices + " " + esc(T("devices")) + " · " + t.months + " " + esc(T("monthsWord")) + "</span>" +
        '<div class="prices"><b class="price-chip" id="t-' + esc(key) + '">' + t.rubles + ' ₽ / ' + t.stars + ' ⋆</b></div>' + addonRows(key) +
        '<div class="buy"><button class="tg-button blue" data-buy="platega" data-kind="preset" data-plan="' + esc(t.code) + '">' + esc(T("buyCard")) + "</button>" +
        '<button class="tg-button quiet" data-buy="stars" data-kind="preset" data-plan="' + esc(t.code) + '">' + esc(T("buyStars")) + "</button></div></div>";
    }
    function renderProxy(panel) {
      panel.innerHTML=skeletonCard();
      var catalog=state.tariffs ? Promise.resolve({status:200,data:state.tariffs}) : api('/tariffs');
      Promise.all([catalog,api('/traffic')]).then(function(results){
        if (!panel.isConnected) return;
        if (results[0].status!==200 || results[1].status!==200) {panel.innerHTML=noticeView(results[0].status!==200?results[0]:results[1]);return;}
        state.tariffs=results[0].data; state.traffic=results[1].data;
        var proxy=state.traffic.proxy;
        panel.innerHTML=(proxy ? trafficBlock(RU ? 'твой прокси' : 'your proxy',proxy,true) : '') +
          (state.me.profile.subscription.paid_active && !proxy ? '<div class="cabin-card included-proxy"><span class="row-icon">' + uiIcon('gift') + '</span><h2>' + esc(RU ? 'прокси из подписки' : 'included proxy') + '</h2><p class="note">' + esc(RU ? 'активируй доступ из своей VPN-подписки. возможность выдачи проверится перед подключением.' : 'activate proxy access included with your VPN subscription. availability is checked before activation.') + '</p><button class="tg-button quiet" id="proxy-grant">' + esc(RU ? 'получить прокси' : 'activate proxy') + '</button></div>' : '') +
          '<div class="cabin-card" data-qkind="proxy"><p class="card-label">mtproto</p><h2>' + esc(RU ? 'свой пакет для telegram' : 'your telegram package') + '</h2><p class="note">' + esc(RU ? 'прокси работает внутри telegram. отдельный пакет можно купить без VPN-подписки.' : 'proxy works inside telegram. a separate package does not require a VPN subscription.') + '</p>' +
          sliderRow('proxy','proxy_gb',10,200,RU ? 'трафик, gb' : 'traffic, gb',10,10) + sliderRow('proxy','months',1,36,T('monthsWord')) +
          '<div class="calc-total"><span>' + esc(T('total')) + '</span><b id="t-proxy">—</b></div>' + buyRow('proxy') + '</div>';
        panel.querySelectorAll('[data-proxy-index]').forEach(function(btn){btn.addEventListener('click',function(){openUrl(proxy.keys[Number(btn.dataset.proxyIndex)].link);});});
        wirePlans(panel);
        bind('proxy-grant',function(){
          var btn=this; if(btn.disabled || !window.confirm(RU ? 'активировать прокси из подписки?' : 'activate your included proxy?'))return;
          btnBusy(btn,true);api('/proxy/grant',{method:'POST'}).then(function(res){
            if(res.status!==200 || !res.data.ok){toast(apiError(res));return;}
            state.traffic=null;toast(RU ? 'прокси готов' : 'proxy ready');if(panel.isConnected)renderProxy(panel);
          }).catch(function(){toast(T('netErr'));}).finally(function(){btnBusy(btn,false);});
        });
      }).catch(function(){if(panel.isConnected)panel.innerHTML=noticeView({status:503,data:{error:'network_error'}});});
    }
    function renderUpgrade(panel) {
      var s=state.me.profile.subscription;
      if (!s.paid_active || !s.expires_at || !s.device_limit) { panel.innerHTML='<div class="notice">' + esc(RU ? 'этот вариант доступен для активной подписки со сроком и лимитом устройств' : 'this option requires an active finite subscription with a device limit') + '</div>';return; }
      panel.innerHTML='<div class="cabin-card" data-qkind="upgrade"><p class="card-label" data-plan-name>' + esc(s.tariff_name || 'deytt./vpn') + '</p><h2>' + esc(RU ? 'больше свободы' : 'more room') + '</h2><p class="note">' + esc(RU ? 'увеличь срок, количество устройств или оба параметра. цена рассчитывается с учётом оставшихся дней.' : 'add time, devices or both. the price includes your remaining subscription term.') + '</p>' +
        sliderRow('upgrade','months',0,36,RU ? 'добавить мес.' : 'extra months',1) + sliderRow('upgrade','extra',0,Math.max(0,maxDeviceCount()-s.device_limit),RU ? 'ещё устройств' : 'extra devices',0) +
        '<div class="calc-total"><span>' + esc(T('total')) + '</span><b id="t-upgrade">—</b></div>' + buyRow('upgrade') + '</div>';
      wirePlans(panel);
    }
    function sliderRow(kind, field, min, max, label, initial, step) {
      var id = "q-" + kind + "-" + field;
      var value = initial == null ? min : initial;
      return '<div class="calc-row"><label for="' + id + '">' + esc(label) + '</label>' +
        '<input type="range" id="' + id + '" min="' + min + '" max="' + max + '" step="' + (step || 1) + '" value="' + value + '">' +
        '<output id="o-' + id + '">' + value + "</output></div>";
    }
    function addonRows(kind) {
      if (!state.tariffs || !state.tariffs.addons) return '';
      return '<details class="addon-options"><summary>' + esc(RU ? 'добавить трафик и прокси' : 'add traffic & proxy') + '</summary><p class="note">' + esc(RU ? '30 gb amneziawg включены. дополнительные пакеты действуют на выбранный срок.' : '30 gb amneziawg included. extra packages use the selected term.') + '</p>' + sliderRow(kind,'awg_extra_gb',0,200,RU ? 'awg, +gb' : 'awg, +gb',0,10) + sliderRow(kind,'proxy_gb',0,200,RU ? 'прокси, gb' : 'proxy, gb',0,10) + '</details>';
    }
    function buyRow(kind, extraAttrs) {
      return '<div class="btn-row"><button class="tg-button blue" data-buy="platega" data-kind="' + kind + '" ' + (extraAttrs || "") + ">" + esc(T("buyCard")) + "</button>" +
        '<button class="tg-button quiet" data-buy="stars" data-kind="' + kind + '" ' + (extraAttrs || "") + ">" + esc(T("buyStars")) + '</button></div>';
    }
    function customCard() {
      return '<div class="cabin-card" data-qkind="custom"><p class="card-label" data-plan-name>deytt./start</p>' +
        sliderRow("custom", "devices", 1, maxDeviceCount(), T("customD")) +
        sliderRow("custom", "months", 1, 36, T("customM")) +
        addonRows('custom') +
        '<div class="calc-total"><span>' + esc(T("total")) + '</span><b id="t-custom">—</b></div>' +
        buyRow("custom") + "</div>";
    }
    function maxDeviceCount() {
      return state.tariffs && state.tariffs.custom ? state.tariffs.custom.max_devices : 30;
    }
    function extendCard(s) {
      var html = "";
      if (s.expires_at && s.device_limit) {
        html += '<div class="cabin-card" id="ext-block" data-qkind="add_time"><p class="card-label">' + esc(T("extend")) + "</p>" +
          '<p class="note">' + esc(s.tariff_name || "") + " · " + fmtDate(s.expires_at) + "</p>" +
          sliderRow("add_time", "months", 1, 36, T("monthsWord")) +
          '<div class="calc-total"><span>' + esc(T("total")) + '</span><b id="t-add_time">—</b></div>' +
          buyRow("add_time") + "</div>";
        if (s.device_limit < maxDeviceCount()) {
          html += '<div class="cabin-card" data-qkind="add_devices"><p class="card-label">' + esc(T("addDevices")) + "</p>" +
            '<p class="note">' + esc(RU ? "докупка устройств до конца текущего срока" : "extra devices until the current expiry") + "</p>" +
            sliderRow("add_devices", "extra", 1, maxDeviceCount() - s.device_limit, T("devices")) +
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
      return isNaN(v) ? (fallback == null ? 1 : fallback) : v;
    }
    function popValue(el) { if (!el) return; el.classList.remove("value-pop"); void el.offsetWidth; el.classList.add("value-pop"); }
    function refreshQuote(card) {
      var key = card.dataset.qkind, kind = card.dataset.kind || key;
      var out = card.querySelector("#t-" + key); if (!out) return;
      var params = ["kind=" + kind];
      if (kind === 'preset') params.push('plan=' + encodeURIComponent(card.dataset.plan));
      if (kind === "custom") params.push("devices=" + vnum("q-custom-devices", 1), "months=" + vnum("q-custom-months", 1));
      if (kind === "add_time") params.push("months=" + vnum("q-add_time-months", 1));
      if (kind === "add_devices") params.push("extra=" + vnum("q-add_devices-extra", 1));
      if (kind === 'proxy') params.push('months=' + vnum('q-proxy-months',1), 'proxy_gb=' + vnum('q-proxy-proxy_gb',10));
      if (kind === 'upgrade') params.push('months=' + vnum('q-upgrade-months',1), 'extra=' + vnum('q-upgrade-extra',0));
      if (kind === 'preset' || kind === 'custom') params.push('proxy_gb=' + vnum('q-'+key+'-proxy_gb',0), 'awg_extra_gb=' + vnum('q-'+key+'-awg_extra_gb',0));
      var revision = (card._quoteRevision || 0) + 1; card._quoteRevision = revision;
      var buttons = card.querySelectorAll("[data-buy]");
      buttons.forEach(function (btn) { btn.disabled = true; }); out.textContent = T("loading");
      clearTimeout(state.quoteTimers[key]);
      state.quoteTimers[key] = setTimeout(function () {
        api("/quote?" + params.join("&")).then(function (res) {
          if (!card.isConnected || card._quoteRevision !== revision) return;
          if (res.status === 200) {
            out.textContent = res.data.rubles + " ₽ / " + res.data.stars + " ⋆";
            var planName = card.querySelector('[data-plan-name]');
            if (planName && res.data.name) planName.textContent = res.data.name;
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
        var card = e.target.closest("[data-qkind]");
        if (card) refreshQuote(card);
      };
      panel.querySelectorAll("[data-qkind]").forEach(refreshQuote);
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
      if (kind === 'proxy') { body.months=vnum('q-proxy-months',1);body.proxy_gb=vnum('q-proxy-proxy_gb',10); }
      if (kind === 'upgrade') { body.months=vnum('q-upgrade-months',1);body.extra=vnum('q-upgrade-extra',0); }
      if (kind === 'preset' || kind === 'custom') {
        var key=btn.closest('[data-qkind]').dataset.qkind;
        body.proxy_gb=vnum('q-'+key+'-proxy_gb',0);body.awg_extra_gb=vnum('q-'+key+'-awg_extra_gb',0);
      }
      state.busy = true; btnBusy(btn, true);
      var beforeProxy=null;
      var prepare=kind==='proxy' ? api('/traffic',{noRetry:true}).then(function(res){if(res.status!==200)throw new Error('Proxy entitlement unavailable');beforeProxy=proxyEntitlement(res.data.proxy);}) : Promise.resolve();
      prepare.then(function(){return api("/checkout", { method: "POST", body: body });}).then(function (res) {
        btnBusy(btn, false); state.busy = false;
        if (res.status !== 200) { toast(apiError(res)); haptic("err"); return; }
        if (res.data.method === "stars") payStars(res.data.invoice_url,beforeProxy);
        else payPlatega(res.data.pay_url, res.data.external_id);
      }).catch(function () { btnBusy(btn, false); state.busy = false; toast(T("netErr")); });
    }
    function payStars(url,beforeProxy) {
      if (!tg || !tg.openInvoice) { toast(RU ? "открой кабинет внутри telegram" : "open the cabinet inside telegram"); return; }
      var before = entitlementSnapshot(state.me.profile.subscription);
      tg.openInvoice(url, function (status) {
        if (status === "paid") {
          paymentNotice(T("payPending"));
          pollChange(before,null,beforeProxy);
        } else if (status === "pending") {
          paymentNotice(T("payPending")); toast(T("payPending")); pollChange(before, 12,beforeProxy);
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
    function proxyEntitlement(proxy) { return JSON.stringify(proxy ? {id:proxy.plan_id,quota:proxy.quota_bytes,expires:proxy.expires_at} : null); }
    function pollChange(beforeJson, maxTries,beforeProxy) {
      startPaymentPoll(function () {
        return refreshMe().then(function (ok) {
          if (beforeProxy!=null && ok) return api('/traffic',{noRetry:true}).then(function(res){
            if(res.status===200 && proxyEntitlement(res.data.proxy)!==beforeProxy){state.traffic=res.data;paymentNotice(T('payOk'));toast(T('payOk'));haptic('ok');return true;}return false;
          });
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
        '</div><div class="cabin-card"><p class="card-label">' + esc(RU ? 'оформление кабинета' : 'cabinet appearance') + '</p><div class="chip-row">' + ['light','dark'].map(function(theme){return '<button class="chip" data-appearance="' + theme + '" aria-pressed="' + ((document.documentElement.dataset.theme==='dark'?'dark':'light')===theme) + '">' + esc(theme==='light' ? (RU ? 'светлое' : 'light') : (RU ? 'тёмное' : 'dark')) + '</button>';}).join('') + '</div></div><button class="account-delete" id="forget-open">' + esc(RU ? 'удалить аккаунт' : 'delete account') + '</button></div>';
      panel.querySelectorAll('[data-appearance]').forEach(function(btn){btn.addEventListener('click',function(){setAppearance(btn.dataset.appearance);});});
      bind('forget-open',function(){switchView('forget');});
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

    /* ── splash startup coordinator ───────────────────────────────────────── */
    function initSplashCoordinator() {
      if (window.__splash && typeof window.__splash.ready === "function") {
        return {
          dismiss: function (cb) {
            window.__splash.ready(cb);
          }
        };
      }
      var splashEl = document.getElementById("splash");
      if (splashEl && splashEl.parentNode) splashEl.parentNode.removeChild(splashEl);
      return { dismiss: function (cb) { if (cb) cb(); } };
    }
    var splash = initSplashCoordinator();

    /* ── boot ─────────────────────────────────────────────────────────────── */
    function boot() {
      if (state.booting) return;
      if (!IN_TG) {
        splash.dismiss();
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
          splash.dismiss();
          gateScreen({ title: T("blockedTitle"), text: T("blockedText"), button: T("support"), href: "https://t.me/deytt_support" }); return;
        }
        if (res.status === 404 && res.data && res.data.error === "not_registered") {
          splash.dismiss();
          gateScreen({ title: T("regTitle"), text: T("regText"), button: T("openBot"), href: "https://t.me/deyttbot" });
          return;
        }
        if (res.status !== 200) {
          splash.dismiss();
          gateScreen({ title: T("netErr"), text: apiError(res), retry: true });
          return;
        }
        var launchUser = tg.initDataUnsafe && tg.initDataUnsafe.user;
        if (launchUser && String(res.data.profile.tg_id) !== String(launchUser.id)) {
          state.token = ""; splash.dismiss(); gateScreen({ title: T("netErr"), text: T("netErr"), retry: true }); return;
        }
        state.me = res.data;
        if (state.me.profile.blocked) {
          splash.dismiss();
          gateScreen({ title: T("blockedTitle"), text: T("blockedText"), button: T("support"), href: "https://t.me/deytt_support" });
          return;
        }
        RU = state.me.profile.lang !== "en";
        shell();
        splash.dismiss();
      }).catch(function () {
        splash.dismiss();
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
