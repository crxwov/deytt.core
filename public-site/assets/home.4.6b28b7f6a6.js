
    (function () {
      const toggle = document.getElementById("theme-toggle");
      const themeColor = document.querySelector('meta[name="theme-color"]');

      function syncTheme() {
        const dark = document.documentElement.dataset.theme === "dark";
        toggle.setAttribute("aria-pressed", String(dark));
        toggle.setAttribute("aria-label", dark ? "включить светлую тему" : "включить тёмную тему");
        themeColor.setAttribute("content", dark ? "#070b14" : "#f4f7fb");
      }

      toggle.addEventListener("click", function () {
        const dark = document.documentElement.dataset.theme !== "dark";
        if (dark) document.documentElement.dataset.theme = "dark";
        else delete document.documentElement.dataset.theme;
        try { localStorage.setItem("deytt-theme", dark ? "dark" : "light"); } catch (error) {}
        syncTheme();
      });

      syncTheme();
    }());

    (function () {
      const screen = document.getElementById("bot-screen");
      const modeButtons = Array.from(document.querySelectorAll("[data-mode]"));
      const routeItems = Array.from(document.querySelectorAll("[data-route]"));
      let mode = "inactive";
      let view = "menu";

      function botButton(label, screenName, primary) {
        const className = primary ? "bot-button bot-button-primary" : "bot-button";
        return '<button class="' + className + '" type="button" data-screen="' + screenName + '">' + label + '</button>';
      }

      function renderMenu() {
        if (mode === "active") {
          return '<div class="screen-view">' +
            '<div class="bot-message"><strong>привет! @username</strong>ваша подписка: deytt./pro<br>активна до: дд.мм.гггг</div>' +
            '<div class="bot-buttons">' +
              botButton("🔑 мои настройки", "keys", true) +
              '<div class="bot-button-row">' +
                botButton("💳 купить подписку", "plans", false) +
                botButton("👥 пригласить друга", "referral", false) +
              '</div>' +
              botButton("🎟 промокод", "promo", false) +
            '</div>' +
          '</div>';
        }
        return '<div class="screen-view">' +
          '<div class="bot-message"><strong>привет! @username</strong>подписка: не активна</div>' +
          '<div class="bot-buttons">' +
            botButton("💳 купить подписку", "plans", true) +
            botButton("👥 пригласить друга", "referral", false) +
            botButton("🎟 промокод", "promo", false) +
          '</div>' +
        '</div>';
      }

      function renderPlans() {
        return '<div class="screen-view">' +
          '<div class="bot-message"><strong>💳 выберите тариф</strong>доступ для устройств на один месяц.</div>' +
          '<div class="plan-list">' +
            '<div class="plan-option"><span>🌱 deytt./start · 1 устр.</span><span>59 ₽</span></div>' +
            '<div class="plan-option"><span>⚡ deytt./plus · 3 устр.</span><span>107 ₽</span></div>' +
            '<div class="plan-option"><span>💎 deytt./pro · 5 устр.</span><span>179 ₽</span></div>' +
            '<div class="plan-option"><span>🚀 deytt./ultra · 10 устр.</span><span>299 ₽</span></div>' +
          '</div>' +
          '<div class="bot-buttons">' +
            botButton("⚙️ deytt./custom — настроить", "custom", false) +
            botButton("← назад", "menu", false) +
          '</div>' +
        '</div>';
      }

      function renderKeys() {
        return '<div class="screen-view">' +
            '<div class="bot-message"><strong>🔑 мои настройки</strong>🚀 основной вариант — активен ✅<br>🛡️ дополнительный вариант — активен ✅</div>' +
            '<div class="bot-buttons">' +
              botButton("🚀 основной вариант", "primary", true) +
              botButton("🛡️ дополнительный вариант", "secondary", false) +
            botButton("← назад", "menu", false) +
          '</div>' +
        '</div>';
      }

      function renderInfo(title, text) {
        return '<div class="screen-view">' +
          '<div class="bot-message"><strong>' + title + '</strong>' + text + '</div>' +
          '<div class="bot-buttons">' + botButton("← назад", "menu", false) + '</div>' +
        '</div>';
      }

      function render() {
        if (view === "plans") screen.innerHTML = renderPlans();
        else if (view === "keys") screen.innerHTML = renderKeys();
        else if (view === "referral") screen.innerHTML = renderInfo("🎁 реферальная программа", "после регистрации друга вы оба получите 3 дня подписки.");
        else if (view === "promo") screen.innerHTML = renderInfo("🎟 промокод", "отправьте код одним сообщением.");
        else if (view === "custom") screen.innerHTML = renderInfo("⚙️ deytt./custom", "устройства: 1–10<br>срок: 1–36 мес.<br>трафик: безлимитный");
        else if (view === "primary") screen.innerHTML = renderInfo("основной вариант", "инструкция, добавление, активные устройства и обновление доступа.");
        else if (view === "secondary") screen.innerHTML = renderInfo("дополнительный вариант", "инструкция, добавление настройки и обновление доступа.");
        else screen.innerHTML = renderMenu();

        const activeRoute = ["plans", "custom"].includes(view)
          ? "plans"
          : (["keys", "primary", "secondary"].includes(view) ? "keys" : "menu");
        routeItems.forEach(function (item) {
          item.classList.toggle("is-current", item.dataset.route === activeRoute);
        });
      }

      modeButtons.forEach(function (button) {
        button.addEventListener("click", function () {
          mode = button.dataset.mode;
          view = "menu";
          modeButtons.forEach(function (item) {
            item.setAttribute("aria-pressed", String(item === button));
          });
          render();
        });
      });

      screen.addEventListener("click", function (event) {
        const button = event.target.closest("[data-screen]");
        if (!button) return;
        view = button.dataset.screen;
        render();
      });

      render();
    }());

    (function () {
      const prices = [0, 59, 83, 107, 143, 179, 203, 227, 251, 275, 299];
      const devices = document.getElementById("devices-range");
      const months = document.getElementById("months-range");
      const devicesValue = document.getElementById("devices-value");
      const monthsValue = document.getElementById("months-value");
      const monthlyPrice = document.getElementById("monthly-price");
      const totalPrice = document.getElementById("total-price");
      if (!devices || !months) return;

      function monthLabel(value) {
        const last = value % 10;
        const lastTwo = value % 100;
        if (last === 1 && lastTwo !== 11) return value + " мес.";
        return value + " мес.";
      }

      function fill(input) {
        const percentage = (Number(input.value) - Number(input.min)) / (Number(input.max) - Number(input.min)) * 100;
        input.style.setProperty("--fill", percentage + "%");
      }

      function updatePrice() {
        const deviceCount = Number(devices.value);
        const monthCount = Number(months.value);
        const monthly = prices[deviceCount];
        devicesValue.textContent = String(deviceCount);
        monthsValue.textContent = monthLabel(monthCount);
        monthlyPrice.textContent = monthly + " ₽";
        totalPrice.textContent = monthly * monthCount + " ₽";
        fill(devices);
        fill(months);
      }

      devices.addEventListener("input", updatePrice);
      months.addEventListener("input", updatePrice);
      updatePrice();
    }());
