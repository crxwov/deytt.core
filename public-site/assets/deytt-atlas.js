/**
 * deytt.space — Interactive Route Atlas & Application UI Engine
 * (deytt-atlas.js)
 */

(function () {
  "use strict";

  // Server nodes database
  const ROUTE_NODES = {
    de: {
      id: "de",
      flag: "🇩🇪",
      city: "Франкфурт",
      country: "Германия",
      code: "de",
      lat: 50.1109,
      lon: 8.6821,
      ping: 74,
      speed: "85",
      protocol: "hysteria 2 · udp-quic",
      status: "active",
      role: "Основной европейский хаб"
    },
    nl: {
      id: "nl",
      flag: "🇳🇱",
      city: "Амстердам",
      country: "Нидерланды",
      code: "nl",
      lat: 52.3676,
      lon: 4.9041,
      ping: 68,
      speed: "92",
      protocol: "vless reality · tls",
      status: "active",
      role: "Высокоскоростной шлюз"
    },
    fi: {
      id: "fi",
      flag: "🇫🇮",
      city: "Хельсинки",
      country: "Финляндия",
      code: "fi",
      lat: 60.1699,
      lon: 24.9384,
      ping: 32,
      speed: "94",
      protocol: "amneziawg · dpi-bypass",
      status: "active",
      role: "Минимальный пинг для РФ"
    },
    it: {
      id: "it",
      flag: "🇮🇹",
      city: "Милан / Рим",
      country: "Италия",
      code: "it",
      lat: 45.4642,
      lon: 9.1900,
      ping: 82,
      speed: "78",
      protocol: "hysteria 2 · quic",
      status: "active",
      role: "Новая локация на всех тарифах"
    },
    ru: {
      id: "ru",
      flag: "🇷🇺",
      city: "Санкт-Петербург",
      country: "Россия",
      code: "ru",
      lat: 59.9343,
      lon: 30.3351,
      ping: 14,
      speed: "120",
      protocol: "openflux · reverse proxy",
      status: "active",
      role: "Локальный доступ и обратный шлюз"
    }
  };

  const USER_NODE = {
    id: "user",
    city: "Москва / СПб",
    country: "Россия",
    lat: 55.7558,
    lon: 37.6173
  };

  let activeRouteId = "de";
  let canvas, ctx;
  let animFrameId;
  let particles = [];
  let width = 0, height = 0;

  // Projection: converts lon/lat into canvas X/Y centered on Europe
  function project(lon, lat) {
    // Map bounds focused on Europe / Western Eurasia
    const minLon = -12;
    const maxLon = 48;
    const minLat = 36;
    const maxLat = 68;

    const x = ((lon - minLon) / (maxLon - minLon)) * (width * 0.82) + (width * 0.09);
    // Invert Y for latitude
    const y = ((maxLat - lat) / (maxLat - minLat)) * (height * 0.78) + (height * 0.11);
    return { x, y };
  }

  function initCanvas() {
    canvas = document.getElementById("routeCanvas");
    if (!canvas) return;

    ctx = canvas.getContext("2d");
    resizeCanvas();
    window.addEventListener("resize", resizeCanvas);

    // Seed data particles
    particles = [];
    for (let i = 0; i < 24; i++) {
      particles.push({
        progress: Math.random(),
        speed: 0.006 + Math.random() * 0.008,
        size: 2 + Math.random() * 2
      });
    }

    render();
  }

  function resizeCanvas() {
    if (!canvas) return;
    const rect = canvas.parentElement.getBoundingClientRect();
    width = rect.width;
    height = rect.height;
    
    const dpr = window.devicePixelRatio || 1;
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    ctx.scale(dpr, dpr);
  }

  function drawGrid() {
    ctx.save();
    ctx.strokeStyle = "rgba(255, 255, 255, 0.035)";
    ctx.lineWidth = 1;

    // Concentric coordinate rings
    const center = project(20, 52);
    for (let r = 80; r < Math.max(width, height) * 0.9; r += 90) {
      ctx.beginPath();
      ctx.arc(center.x, center.y, r, 0, Math.PI * 2);
      ctx.stroke();
    }

    // Coordinate grid lines
    for (let x = 0; x < width; x += 60) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, height);
      ctx.stroke();
    }
    for (let y = 0; y < height; y += 60) {
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(width, y);
      ctx.stroke();
    }
    ctx.restore();
  }

  function drawArc(from, to, isActive) {
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(from.x, from.y);

    // Curvature midpoint
    const midX = (from.x + to.x) / 2;
    const midY = (from.y + to.y) / 2 - 35;

    ctx.quadraticCurveTo(midX, midY, to.x, to.y);

    if (isActive) {
      ctx.strokeStyle = "rgba(0, 210, 255, 0.75)";
      ctx.lineWidth = 2.5;
      ctx.shadowColor = "#00d2ff";
      ctx.shadowBlur = 14;
      ctx.stroke();

      // Inner intense core
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1;
      ctx.stroke();
    } else {
      ctx.strokeStyle = "rgba(255, 255, 255, 0.12)";
      ctx.lineWidth = 1;
      ctx.stroke();
    }
    ctx.restore();

    return { from, to, midX, midY };
  }

  function drawParticles(curve) {
    ctx.save();
    particles.forEach(p => {
      p.progress += p.speed;
      if (p.progress > 1) p.progress = 0;

      // Quadratic bezier formula
      const t = p.progress;
      const x = (1 - t) * (1 - t) * curve.from.x + 2 * (1 - t) * t * curve.midX + t * t * curve.to.x;
      const y = (1 - t) * (1 - t) * curve.from.y + 2 * (1 - t) * t * curve.midY + t * t * curve.to.y;

      ctx.beginPath();
      ctx.arc(x, y, p.size, 0, Math.PI * 2);
      ctx.fillStyle = "#ffffff";
      ctx.shadowColor = "#00d2ff";
      ctx.shadowBlur = 10;
      ctx.fill();
    });
    ctx.restore();
  }

  function drawNode(node, isUser, isActive) {
    const pos = project(node.lon, node.lat);
    ctx.save();

    // Ambient radar pulse for active node
    if (isActive || isUser) {
      const time = Date.now() / 1000;
      const pulseR = 8 + (Math.sin(time * 3) + 1) * 6;
      ctx.beginPath();
      ctx.arc(pos.x, pos.y, pulseR, 0, Math.PI * 2);
      ctx.strokeStyle = isUser ? "rgba(16, 185, 129, 0.4)" : "rgba(0, 210, 255, 0.4)";
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }

    // Outer node circle
    ctx.beginPath();
    ctx.arc(pos.x, pos.y, isUser ? 7 : (isActive ? 7 : 4), 0, Math.PI * 2);
    ctx.fillStyle = isUser ? "#10b981" : (isActive ? "#00d2ff" : "rgba(255, 255, 255, 0.5)");
    ctx.shadowColor = isUser ? "#10b981" : (isActive ? "#00d2ff" : "transparent");
    ctx.shadowBlur = isActive || isUser ? 12 : 0;
    ctx.fill();

    // Center white dot
    ctx.beginPath();
    ctx.arc(pos.x, pos.y, 2, 0, Math.PI * 2);
    ctx.fillStyle = "#ffffff";
    ctx.fill();

    // Node text label
    ctx.font = isActive || isUser ? "600 12px 'Inter Tight', sans-serif" : "500 10px 'Inter Tight', sans-serif";
    ctx.fillStyle = isActive || isUser ? "#ffffff" : "rgba(255, 255, 255, 0.55)";
    ctx.fillText(node.city || node.id, pos.x + 10, pos.y + 4);

    ctx.restore();
  }

  function render() {
    ctx.clearRect(0, 0, width, height);
    drawGrid();

    const userPos = project(USER_NODE.lon, USER_NODE.lat);

    // Draw arcs to all nodes
    let activeCurve = null;
    Object.values(ROUTE_NODES).forEach(node => {
      const nodePos = project(node.lon, node.lat);
      const isActive = node.id === activeRouteId;
      const curve = drawArc(userPos, nodePos, isActive);
      if (isActive) activeCurve = curve;
    });

    // Draw animated data flow on active arc
    if (activeCurve) {
      drawParticles(activeCurve);
    }

    // Draw nodes
    drawNode(USER_NODE, true, false);
    Object.values(ROUTE_NODES).forEach(node => {
      drawNode(node, false, node.id === activeRouteId);
    });

    animFrameId = requestAnimationFrame(render);
  }

  // Update HUD values when route changes
  function setActiveRoute(id) {
    if (!ROUTE_NODES[id]) return;
    activeRouteId = id;
    const node = ROUTE_NODES[id];

    // Update Pills
    document.querySelectorAll(".route-node-pill").forEach(p => {
      p.classList.toggle("active", p.dataset.route === id);
    });

    // Update HUD elements
    const hudRouteName = document.getElementById("hudRouteName");
    const hudRouteDetails = document.getElementById("hudRouteDetails");
    const hudPing = document.getElementById("hudPing");
    const hudSpeed = document.getElementById("hudSpeed");
    const hudProtocol = document.getElementById("hudProtocol");

    if (hudRouteName) hudRouteName.textContent = `${node.city} (${node.code})`;
    if (hudRouteDetails) hudRouteDetails.textContent = `${node.flag} ${node.country} · ${node.role}`;
    if (hudPing) hudPing.textContent = node.ping;
    if (hudSpeed) hudSpeed.textContent = node.speed;
    if (hudProtocol) hudProtocol.textContent = node.protocol;
  }

  // Bind route selection pills
  function initRoutePills() {
    document.querySelectorAll(".route-node-pill").forEach(pill => {
      pill.addEventListener("click", () => {
        const routeId = pill.dataset.route;
        if (routeId) setActiveRoute(routeId);
      });
    });
  }

  // Bind App Showcase Tabs (Windows vs Android)
  function initAppTabs() {
    const tabs = document.querySelectorAll(".tab-btn");
    const contents = document.querySelectorAll(".tab-content");

    tabs.forEach(tab => {
      tab.addEventListener("click", () => {
        const target = tab.dataset.tab;
        tabs.forEach(t => t.classList.toggle("active", t === tab));
        contents.forEach(c => c.classList.toggle("active", c.id === `tab-${target}`));
      });
    });
  }

  // Bind Pricing Period Switcher (1 mo / 3 mo / 12 mo)
  function initPricingSwitcher() {
    const periodBtns = document.querySelectorAll(".billing-opt-btn");
    const priceElements = document.querySelectorAll(".plan-price-amount");

    // Base 1-month rates
    const rates = {
      start: { 1: 59, 3: 53, 12: 44 },
      plus: { 1: 107, 3: 96, 12: 80 },
      pro: { 1: 179, 3: 161, 12: 134 },
      custom: { 1: 299, 3: 269, 12: 224 }
    };

    periodBtns.forEach(btn => {
      btn.addEventListener("click", () => {
        const period = btn.dataset.period;
        periodBtns.forEach(b => b.classList.toggle("active", b === btn));

        priceElements.forEach(el => {
          const plan = el.dataset.plan;
          if (rates[plan] && rates[plan][period]) {
            el.textContent = rates[plan][period];
          }
        });
      });
    });
  }

  // Bind FAQ Accordion
  function initFaq() {
    const items = document.querySelectorAll(".faq-item");
    items.forEach(item => {
      const q = item.querySelector(".faq-question");
      if (!q) return;
      q.addEventListener("click", () => {
        const isOpen = item.classList.contains("open");
        // Optional: close other items or allow multi-open
        items.forEach(i => i.classList.remove("open"));
        if (!isOpen) item.classList.add("open");
      });
    });
  }

  // Initialize all components on DOM ready
  document.addEventListener("DOMContentLoaded", () => {
    initCanvas();
    initRoutePills();
    initAppTabs();
    initPricingSwitcher();
    initFaq();
  });

})();
