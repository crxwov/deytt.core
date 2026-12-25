const copy = {
  ru: {
    devices: "устройства happ",
    loading: "загружаем…",
    emptyDevices: "устройств happ пока нет",
    device: "устройство",
    blocked: "отключено",
    active: "активно",
    revoke: "отключить",
    restore: "восстановить",
    revokeDeviceConfirm: "Отключить это устройство happ? Уже работающий туннель сразу не прервётся; ограничение вступит в силу при обновлении подписки.",
    restoreDeviceConfirm: "Восстановить доступ этому устройству happ?",
    deviceLimit: "Не удалось восстановить устройство: лимит устройств достигнут. Отключи другое устройство и повтори попытку.",
    error: "Не удалось выполнить действие. Попробуй ещё раз.",
    loadError: "Не удалось загрузить устройства. Обнови экран и попробуй ещё раз.",
    date: "ru-RU",
  },
  en: {
    devices: "happ devices",
    loading: "loading…",
    emptyDevices: "no happ devices yet",
    device: "device",
    blocked: "revoked",
    active: "active",
    revoke: "revoke",
    restore: "restore",
    revokeDeviceConfirm: "Revoke this happ device? An active tunnel will not stop immediately; access changes take effect when the subscription refreshes.",
    restoreDeviceConfirm: "Restore access for this happ device?",
    deviceLimit: "Could not restore this device: the device limit has been reached. Revoke another device and try again.",
    error: "Could not complete this action. Try again.",
    loadError: "Could not load devices. Refresh and try again.",
    date: "en-GB",
  },
};

export function renderDevicesView({ panel, api, esc, ru, toast, confirm }) {
  const t = copy[ru ? "ru" : "en"];
  const escape = typeof esc === "function" ? esc : (value) => String(value ?? "");
  panel.innerHTML = `<div class="device-manager"><div class="notice" role="status">${escape(t.loading)}</div></div>`;

  const root = () => panel.querySelector(".device-manager");
  const notice = (message) => `<div class="notice bad" role="alert">${escape(message)}</div>`;
  const errorMessage = (result, restoringDevice) => {
    if (restoringDevice && result?.status === 409 && result?.data?.error === "device_limit_reached") return t.deviceLimit;
    return t.error;
  };
  const dateLabel = (value) => {
    if (!value) return "";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? "" : new Intl.DateTimeFormat(t.date, { dateStyle: "medium", timeStyle: "short" }).format(date);
  };

  api("/keys").then((keysResult) => {
    if (!panel.isConnected) return;
    const view = root();
    if (!view) return;
    const keysOk = keysResult?.status === 200;
    const devices = keysOk ? keysResult.data?.happ?.devices || [] : [];

    view.innerHTML = `<section aria-labelledby="device-title"><h2 id="device-title">${escape(t.devices)}</h2><div class="device-list">${
      devices.length ? devices.map((device) => {
        const label = [device.model, device.os, device.os_version].filter(Boolean).join(" · ") || t.device;
        const state = device.blocked ? t.blocked : t.active;
        return `<article class="device-row cabin-card"><div class="device-row-info"><strong>${escape(label)}</strong><span class="device-row-meta">${escape(state)}${device.last_seen ? ` · ${escape(dateLabel(device.last_seen))}` : ""}</span></div><button class="tg-button ${device.blocked ? "quiet" : "danger-q"}" type="button" data-device-action>${escape(device.blocked ? t.restore : t.revoke)}</button></article>`;
      }).join("") : `<div class="cabin-card"><p class="note">${escape(t.emptyDevices)}</p></div>`
    }${keysOk ? "" : notice(t.loadError)}</div></section>`;

    view.querySelectorAll("[data-device-action]").forEach((button, index) => {
      const device = devices[index];
      button.addEventListener("click", async () => {
        if (button.disabled || !panel.isConnected) return;
        const restoring = !!device.blocked;
        if (!confirm(restoring ? t.restoreDeviceConfirm : t.revokeDeviceConfirm)) return;
        button.disabled = true;
        button.setAttribute("aria-busy", "true");
        try {
          const result = await api(restoring ? "/happ/devices/restore" : "/happ/devices/revoke", {
            method: "POST",
            body: { device_id: device.id },
          });
          if (!panel.isConnected) return;
          if (result?.status !== 200 || !result?.data?.ok) {
            const message = errorMessage(result, restoring);
            const section = button.closest("section");
            if (section) section.insertAdjacentHTML("beforeend", notice(message));
            toast(message);
            return;
          }
          await renderDevicesView({ panel, api, esc, ru, toast, confirm });
        } catch {
          if (!panel.isConnected) return;
          const message = t.error;
          button.closest("section")?.insertAdjacentHTML("beforeend", notice(message));
          toast(message);
        } finally {
          if (panel.isConnected && button.isConnected) {
            button.disabled = false;
            button.removeAttribute("aria-busy");
          }
        }
      });
    });

  }).catch(() => {
    if (panel.isConnected) {
      const view = root();
      if (view) view.innerHTML = notice(t.loadError);
    }
  });
}
