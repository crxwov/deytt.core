(function () {
  "use strict";

  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  var canvases = Array.prototype.slice.call(document.querySelectorAll("[data-starry-sky]"));
  if (!canvases.length) return;

  function createField(surface) {
    var canvas = document.createElement("canvas");
    canvas.className = "starry-sky";
    canvas.setAttribute("aria-hidden", "true");
    surface.insertBefore(canvas, surface.firstChild);
    var context = canvas.getContext("2d");
    var stars = [];
    var width = 0;
    var height = 0;
    var ratio = 1;
    var frame = 0;
    var last = 0;
    var visible = true;

    function resize(observedBox) {
      var box = observedBox && typeof observedBox.width === "number"
        ? observedBox
        : surface.getBoundingClientRect();
      width = Math.max(1, Math.round(box.width));
      height = Math.max(1, Math.round(box.height));
      ratio = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      canvas.style.width = width + "px";
      canvas.style.height = height + "px";
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      var count = Math.min(180, Math.max(34, Math.round(width * height / 11500)));
      stars = Array.from({ length: count }, function (_, index) {
        var seed = (index * 9301 + 49297) % 233280 / 233280;
        return {
          x: ((index * 47) % 101) / 100,
          y: ((index * 83 + 17) % 101) / 100,
          radius: .35 + seed * 1.25,
          alpha: .22 + seed * .58,
          phase: seed * Math.PI * 2,
          drift: .0007 + seed * .0015
        };
      });
      draw(0);
    }

    function draw(time) {
      if (!visible || document.hidden) return;
      var delta = last ? Math.min(48, time - last) : 16;
      last = time;
      context.clearRect(0, 0, width, height);
      stars.forEach(function (star) {
        var twinkle = reduceMotion.matches ? 1 : .72 + Math.sin(time * star.drift + star.phase) * .28;
        var x = star.x * width;
        var y = star.y * height;
        context.beginPath();
        context.arc(x, y, star.radius, 0, Math.PI * 2);
        context.fillStyle = "rgba(190,226,255," + (star.alpha * twinkle) + ")";
        context.fill();
        if (star.radius > 1.1) {
          context.fillStyle = "rgba(117,216,255," + (star.alpha * twinkle * .18) + ")";
          context.fillRect(x - 3, y - .35, 6, .7);
          context.fillRect(x - .35, y - 3, .7, 6);
        }
      });
      if (!reduceMotion.matches) frame = requestAnimationFrame(draw);
      else frame = 0;
      return delta;
    }

    function start() {
      if (!frame && visible && !document.hidden && !reduceMotion.matches) frame = requestAnimationFrame(draw);
      else if (reduceMotion.matches) draw(0);
    }

    new ResizeObserver(function (entries) { resize(entries[0].contentRect); }).observe(surface);
    new IntersectionObserver(function (entries) {
      visible = entries[0].isIntersecting;
      if (visible) start();
      else if (frame) cancelAnimationFrame(frame);
      frame = 0;
    }, { rootMargin: "160px" }).observe(surface);
    reduceMotion.addEventListener("change", function () { last = 0; start(); });
    document.addEventListener("visibilitychange", function () {
      if (document.hidden && frame) {
        cancelAnimationFrame(frame);
        frame = 0;
      } else if (!document.hidden) {
        last = 0;
        start();
      }
    });
    resize();
    start();
  }

  canvases.forEach(createField);
}());
