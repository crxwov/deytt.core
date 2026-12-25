/* Decoration is optional: mobile/data-saving/reduced-motion use static CSS. */
(() => {
  const base = new URL('.', document.currentScript.src);
  const compact = matchMedia('(max-width: 760px)');
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const reduced = () => compact.matches || motion.matches || navigator.connection?.saveData || (navigator.hardwareConcurrency && navigator.hardwareConcurrency <= 4);
  const libraries = new Map();
  const load = name => {
    if (!libraries.has(name)) libraries.set(name, new Promise((resolve, reject) => {
      const script = document.createElement('script');script.src = new URL(name, base);
      script.onload = resolve;script.onerror = reject;document.head.append(script);
    }));
    return libraries.get(name);
  };
  const entries = [...document.querySelectorAll('[data-dither],[data-ferrofluid]')].map(host => ({host,visible:false,handle:null,pending:false}));
  function sync(entry) {
    if (reduced()) {
      entry.handle?.destroy();entry.handle = null;
      entry.host.classList.add('static-effects');
      return;
    }
    if (!entry.visible || entry.handle || entry.pending || document.hidden) return;
    entry.pending = true;
    const dither = entry.host.hasAttribute('data-dither');
    load(dither ? 'dither-performance-20261012.js' : 'ferrofluid-performance-20261012.js').then(() => {
      if (!entry.visible || reduced() || document.hidden) return;
      entry.host.classList.remove('static-effects');
      entry.handle = dither ? DeyttDither.attach(entry.host, entry.host.classList.contains('hero') ? 'hero' : 'page') : DeyttFerrofluid.attach(entry.host, {flowDirection:entry.host.id === 'apps' ? 'up' : 'down', colors:['#8fd0ff','#5365f6','#a06ff2'],opacity:.7,scale:2.1,speed:.32,mixBlendMode:'screen',mouseInteraction:matchMedia('(pointer: fine)').matches});
      if (!entry.handle) entry.host.classList.add('static-effects');
    }).catch(() => entry.host.classList.add('static-effects')).finally(() => {entry.pending = false;});
  }
  window.DeyttReveal?.init();
  if (typeof IntersectionObserver !== 'function') {
    entries.forEach(entry => entry.host.classList.add('static-effects'));
    return;
  }
  const observer = new IntersectionObserver(records => records.forEach(record => {
    const entry = entries.find(item => item.host === record.target);entry.visible = record.isIntersecting;sync(entry);
  }), {rootMargin:'0px'});
  entries.forEach(entry => {entry.host.classList.add('static-effects');observer.observe(entry.host);sync(entry);});
  compact.addEventListener('change', () => entries.forEach(sync));
  motion.addEventListener('change', () => entries.forEach(sync));
  navigator.connection?.addEventListener('change', () => entries.forEach(sync));
  document.addEventListener('visibilitychange', () => {if (!document.hidden) entries.forEach(sync);});
})();
