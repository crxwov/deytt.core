document.addEventListener("DOMContentLoaded", () => {
  const happLink = document.querySelector("[data-happ-open='true']");
  if (happLink) window.location.assign(happLink.href);

  const copyButton = document.querySelector("[data-copy-url]");
  const subscriptionUrl = document.querySelector(".url");
  const copyStatus = document.querySelector("[data-copy-status]");
  if (!copyButton || !subscriptionUrl || !copyStatus) return;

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
      await navigator.clipboard.writeText(subscriptionUrl.value);
      showCopied("ссылка скопирована");
    } catch {
      subscriptionUrl.focus();
      subscriptionUrl.select();
      const copied = document.execCommand("copy");
      showCopied(copied
        ? "ссылка скопирована"
        : "ссылка выделена — скопируйте её вручную");
    }
  });
});
