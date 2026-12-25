(function () {
  const toggle = document.getElementById("theme-toggle");
  const themeColor = document.querySelector('meta[name="theme-color"]');
  if (!toggle || !themeColor) return;

  function syncTheme() {
    const dark = document.documentElement.dataset.theme === "dark";
    toggle.setAttribute("aria-pressed", String(dark));
    toggle.setAttribute("aria-label", dark ? "включить светлую тему" : "включить тёмную тему");
    themeColor.setAttribute("content", dark ? "#070c16" : "#f5f8ff");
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
  const devices = document.getElementById("devices-range");
  const months = document.getElementById("months-range");
  if (!devices || !months) return;

  let prices = [0, 59, 83, 107, 143, 179, 203, 227, 251, 275, 299];
  const devicesValue = document.getElementById("devices-value");
  const monthsValue = document.getElementById("months-value");
  const monthlyPrice = document.getElementById("monthly-price");
  const totalPrice = document.getElementById("total-price");

  function fill(input) {
    const value = Number(input.value);
    const percentage = (value - Number(input.min)) / (Number(input.max) - Number(input.min)) * 100;
    input.style.setProperty("--fill", percentage + "%");
  }

  function updatePrice() {
    const deviceCount = Number(devices.value);
    const monthCount = Number(months.value);
    const monthly = prices[deviceCount];
    devicesValue.textContent = String(deviceCount);
    monthsValue.textContent = monthCount + " мес.";
    monthlyPrice.textContent = monthly + " ₽";
    totalPrice.textContent = monthly * monthCount + " ₽";
    fill(devices);
    fill(months);
  }

  devices.addEventListener("input", updatePrice);
  months.addEventListener("input", updatePrice);
  updatePrice();

  fetch("/api/tg/tariffs")
    .then((response) => response.ok ? response.json() : null)
    .then((catalog) => {
      if (!catalog || !Array.isArray(catalog.tariffs) || !catalog.custom || !catalog.custom.prices) return;
      prices = [0, ...Array.from({ length: 10 }, (_, index) =>
        Number(catalog.custom.prices[String(index + 1)].rubles))];
      document.querySelectorAll("[data-plan]").forEach((item) => {
        const tariff = catalog.tariffs.find((row) => row.code === item.dataset.plan);
        if (tariff) item.querySelector("em").textContent = `${tariff.rubles} ₽`;
      });
      updatePrice();

      const lowest = Math.min(...catalog.tariffs.map((row) => row.rubles));
      const highest = Math.max(...catalog.tariffs.map((row) => row.rubles));
      document.querySelector('meta[name="description"]')?.setAttribute(
        "content", `тарифы deytt.: готовые варианты от ${lowest} ₽ и custom-расчёт для 1–10 устройств на срок от 1 до 36 месяцев.`
      );
      document.querySelector('meta[name="twitter:description"]')?.setAttribute(
        "content", `готовые варианты и custom-расчёт от ${lowest} ₽.`
      );
      const structuredData = document.querySelector('script[type="application/ld+json"]');
      if (structuredData) {
        try {
          const data = JSON.parse(structuredData.textContent);
          data.offers.lowPrice = String(lowest);
          data.offers.highPrice = String(highest);
          structuredData.textContent = JSON.stringify(data);
        } catch (error) {}
      }
    })
    .catch(() => {});
}());
