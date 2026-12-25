
    function initAtlas() {
      DeyttAtlas.create(document.querySelector(".network-atlas"), {
        topologyUrl: "./assets/world-land.json?v=20260912d",
        route: "auto",
        variant: "showcase",
        initialLat: 56,
        initialLon: 18,
        initialZoom: 1.18
      });
    }
    if ("requestIdleCallback" in window) requestIdleCallback(initAtlas, { timeout: 700 });
    else window.setTimeout(initAtlas, 100);
