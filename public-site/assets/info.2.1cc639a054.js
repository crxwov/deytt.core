
    window.addEventListener("DOMContentLoaded", function () {
      DeyttReveal.init();
      function initEffects() {
        var hero = document.querySelector(".page-hero");
        if (hero) DeyttDither.attach(hero, "page");
        var cta = document.querySelector(".cta-panel");
        if (cta) DeyttFerrofluid.attach(cta, { flowDirection: "down", colors: ["#a06ff2", "#4f5de3", "#75d8ff"], opacity: 0.75, scale: 1.9, speed: 0.38, mixBlendMode: "screen" });
      }
      if ("requestIdleCallback" in window) requestIdleCallback(initEffects, { timeout: 900 });
      else window.setTimeout(initEffects, 120);
    });
