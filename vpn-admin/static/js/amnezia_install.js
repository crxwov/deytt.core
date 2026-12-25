document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-dialog-open]").forEach((trigger) => {
    const dialog = document.getElementById(trigger.dataset.dialogOpen);
    if (!dialog) return;

    let previousFocus;
    const closeDialog = () => {
      if (typeof dialog.close === "function" && dialog.open) dialog.close();
      else dialog.removeAttribute("open");
      previousFocus?.focus();
    };

    trigger.addEventListener("click", () => {
      previousFocus = document.activeElement;
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      dialog.querySelector("[data-dialog-close]")?.focus();
    });
    dialog.querySelectorAll("[data-dialog-close]").forEach((button) => {
      button.addEventListener("click", closeDialog);
    });
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) closeDialog();
    });
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      closeDialog();
    });
  });

  document.querySelectorAll("[data-copy-url]").forEach((copyButton) => {
    const card = copyButton.closest(".fallback");
    const importUrl = card?.querySelector(".url");
    const copyStatus = card?.querySelector("[data-copy-status]");
    if (!importUrl || !copyStatus) return;

    let resetTimer;
    const showCopied = (message) => {
      copyButton.classList.remove("is-copying");
      copyButton.classList.add("is-copied");
      copyButton.textContent = message === "ссылка скопирована" ? "скопировано ✓" : "повторить";
      copyStatus.textContent = message;
      clearTimeout(resetTimer);
      resetTimer = setTimeout(() => {
        copyButton.classList.remove("is-copied");
        copyButton.textContent = "копировать";
      }, 2200);
    };

    copyButton.addEventListener("click", async () => {
      copyButton.classList.add("is-copying");
      try {
        await navigator.clipboard.writeText(importUrl.value);
        showCopied("ссылка скопирована");
      } catch {
        importUrl.focus();
        importUrl.select();
        const copied = document.execCommand("copy");
        showCopied(copied
          ? "ссылка скопирована"
          : "ссылка выделена — скопируйте её вручную");
      }
    });
  });
});
