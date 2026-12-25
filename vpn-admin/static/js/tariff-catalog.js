(function () {
  const form = document.getElementById("tariffForm");
  if (!form) return;

  const status = document.getElementById("tariffStatus");
  const revisionLabel = document.getElementById("tariffRevision");
  const saveButton = document.getElementById("saveTariffs");
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || "";
  const draftKey = "admin-tariff-catalog-v2-draft";
  const presetCodes = ["start", "plus", "pro", "family", "max", "ultra"];
  const anchors = { 1: "start", 3: "plus", 5: "pro", 10: "family", 20: "max", 30: "ultra" };
  let revision = 0;
  let savedPrices = null;
  let bypassLeaveWarning = false;

  function setStatus(message, error) {
    status.textContent = message;
    status.dataset.state = error ? "error" : "";
  }

  function pricePath(path) {
    const input = document.querySelector(`[data-price="${path}"]`);
    return input ? Number(input.value) : 0;
  }

  function showAnchors() {
    for (const [devices, code] of Object.entries(anchors)) {
      for (const currency of ["rubles", "stars"]) {
        document.getElementById(`custom-${devices}-${currency}`).textContent =
          pricePath(`presets.${code}.${currency}`).toLocaleString("ru-RU");
      }
    }
  }

  function restoreDraft(catalog) {
    try {
      const draft = JSON.parse(sessionStorage.getItem(draftKey) || "null");
      if (!draft) return;
      sessionStorage.removeItem(draftKey);
      if (draft.revision !== catalog.revision || !draft.prices) {
        setStatus("каталог изменился; загружена актуальная версия", true);
        return;
      }
      for (const input of form.querySelectorAll("[data-price]")) {
        const [group, key, currency] = input.dataset.price.split(".");
        input.value = draft.prices[group][key][currency];
      }
      showAnchors();
      setStatus("черновик восстановлен; сохраните изменения", false);
    } catch (error) {}
  }

  function readPrices() {
    const prices = { presets: {}, custom: {} };
    for (const code of presetCodes) {
      prices.presets[code] = {
        rubles: pricePath(`presets.${code}.rubles`),
        stars: pricePath(`presets.${code}.stars`),
      };
    }
    for (let devices = 1; devices <= 30; devices += 1) {
      const anchor = anchors[devices];
      prices.custom[String(devices)] = anchor
        ? { ...prices.presets[anchor] }
        : {
            rubles: pricePath(`custom.${devices}.rubles`),
            stars: pricePath(`custom.${devices}.stars`),
          };
    }
    return prices;
  }

  window.addEventListener("beforeunload", function (event) {
    if (bypassLeaveWarning || !savedPrices || JSON.stringify(readPrices()) === JSON.stringify(savedPrices)) return;
    event.preventDefault();
    event.returnValue = "";
  });

  async function load() {
    const response = await fetch("/admin/api/tariffs", { credentials: "same-origin" });
    const data = await response.json();
    if (response.status === 428 && data.step_up_url) {
      window.location.assign(data.step_up_url);
      return false;
    }
    if (!response.ok) throw new Error(data.error || "не удалось загрузить каталог");
    revision = data.revision;
    for (const input of form.querySelectorAll("[data-price]")) {
      const [group, key, currency] = input.dataset.price.split(".");
      input.value = data.prices[group][key][currency];
    }
    showAnchors();
    revisionLabel.textContent = `версия ${revision}`;
    savedPrices = readPrices();
    form.hidden = false;
    setStatus("каталог загружен", false);
    restoreDraft(data);
    return true;
  }

  form.addEventListener("input", showAnchors);
  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (!form.reportValidity()) return;
    const prices = readPrices();
    saveButton.disabled = true;
    setStatus("сохраняю…", false);
    try {
      const response = await fetch("/admin/api/tariffs", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ revision, prices }),
      });
      const data = await response.json();
      if (response.status === 428 && data.step_up_url) {
        try {
          sessionStorage.setItem(draftKey, JSON.stringify({ revision, prices }));
        } catch (error) {}
        bypassLeaveWarning = true;
        window.location.assign(data.step_up_url);
        return;
      }
      if (!response.ok) throw new Error(data.detail || data.error || "не удалось сохранить цены");
      revision = data.revision;
      savedPrices = prices;
      revisionLabel.textContent = `версия ${revision}`;
      setStatus("цены сохранены", false);
    } catch (error) {
      setStatus(error.message || "не удалось сохранить цены", true);
    } finally {
      saveButton.disabled = false;
    }
  });

  load().catch((error) => setStatus(error.message || "не удалось загрузить каталог", true));
}());
