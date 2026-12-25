/* Screenshot viewer: native app captures; no account data or live connections. */
(() => {
  const images = [...document.querySelectorAll('[data-connect-shot]')];
  const promos = [...document.querySelectorAll('[data-connect-promo]')];
  if (!images.length && !promos.length) return;
  const prefix = new URL('.', (images[0] || promos[0]).src);
  const controls = [...document.querySelectorAll('[data-connect-screen]')];
  const captions = {home: 'главный экран / windows', routes: 'экран маршрутов / windows'};
  const descriptions = {
    home: 'Настоящий интерфейс deytt./connect для Windows: глобус, демонстрационный маршрут Москва — Амстердам и кнопка подключения.',
    routes: 'Настоящий интерфейс маршрутов Windows: выбор страны и протокола, включая VLESS, Trojan и Hysteria 2.'
  };
  function refresh() {
    const theme = document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
    for (const img of promos) {
      const url = new URL('connect-promo-minimal-20261012.webp', prefix).href;
      if (img.src !== url) img.src = url;
    }
    for (const img of images) {
      const screen = img.dataset.screen || 'home';
      const url = new URL(`connect-windows-${screen}-${theme}-20261012.webp`, prefix).href;
      if (img.src !== url) img.src = url;
      img.alt = descriptions[screen];
      const figure = img.closest('.windows-showcase');
      if (figure) {
        figure.querySelectorAll('[data-full-shot]').forEach(a => {a.href = url;});
        figure.querySelector('figcaption span').textContent = captions[screen];
      }
    }
  }
  for (const button of controls) button.addEventListener('click', () => {
    images.filter(img => img.closest('.windows-showcase')).forEach(img => {img.dataset.screen = button.dataset.connectScreen;});
    controls.forEach(control => control.setAttribute('aria-pressed', String(control === button)));
    refresh();
  });
  new MutationObserver(refresh).observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});
  refresh();
})();
