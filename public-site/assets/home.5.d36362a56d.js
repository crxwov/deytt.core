
    window.addEventListener("DOMContentLoaded", function () {
      DeyttReveal.init();
      function initEffects() {
        var hero = document.querySelector(".hero");
        if (hero) DeyttDither.attach(hero, "hero");
        var apps = document.getElementById("apps");
        if (apps) DeyttFerrofluid.attach(apps, { flowDirection: "up", colors: ["#8fd0ff", "#5365f6", "#a06ff2"], opacity: 0.7, scale: 2.1, speed: 0.32, mixBlendMode: "screen", mouseRadius: 0.5 });
        var cta = document.querySelector(".cta");
        if (cta) DeyttFerrofluid.attach(cta, { flowDirection: "down", colors: ["#a06ff2", "#5365f6", "#8fd0ff"], opacity: 0.75, scale: 1.9, speed: 0.38, mixBlendMode: "screen" });
      }
      if ("requestIdleCallback" in window) requestIdleCallback(initEffects, { timeout: 900 });
      else window.setTimeout(initEffects, 120);
    });
