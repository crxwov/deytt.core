/* Ferrofluid accent — vanilla WebGL port of the React Bits <Ferrofluid />.
 * Public API: DeyttFerrofluid.attach(host, options) -> handle | null
 * Options: flowDirection ("up"|"down"|"left"|"right"), speed, scale, colors,
 * opacity, mixBlendMode, mouseInteraction. Renders luminous rim lines only
 * (transparent elsewhere), so it composites over dark panels cleanly.
 * Pauses offscreen; honors prefers-reduced-motion (static frame).
 */
(function () {
  "use strict";

  var VERT = [
    "precision highp float;",
    "attribute vec2 position;",
    "void main() { gl_Position = vec4(position, 0.0, 1.0); }"
  ].join("\n");

  var FRAG = [
    "precision highp float;",
    "uniform vec2  iResolution;",
    "uniform vec2  iMouse;",
    "uniform float iTime;",
    "uniform vec3  uColor0; uniform vec3 uColor1; uniform vec3 uColor2; uniform vec3 uColor3;",
    "uniform int   uColorCount;",
    "uniform vec2  uFlow;",
    "uniform float uSpeed;",
    "uniform float uScale;",
    "uniform float uTurbulence;",
    "uniform float uFluidity;",
    "uniform float uRimWidth;",
    "uniform float uSharpness;",
    "uniform float uShimmer;",
    "uniform float uGlow;",
    "uniform float uOpacity;",
    "uniform float uMouseEnabled;",
    "uniform float uMouseStrength;",
    "uniform float uMouseRadius;",
    "uniform float uEdgeFade;",
    "",
    "",
    "#define PI 3.14159265",
    "",
    "vec3 palette(float h) {",
    "  int count = uColorCount; if (count < 1) count = 1;",
    "  int idx = int(floor(clamp(h, 0.0, 0.999999) * float(count)));",
    "  if (idx <= 0) return uColor0;",
    "  if (idx == 1) return uColor1;",
    "  if (idx == 2) return uColor2;",
    "  return uColor3;",
    "}",
    "",
    "float hash(vec3 p3) {",
    "  p3 = fract(p3 * 0.1031);",
    "  p3 += dot(p3, p3.zyx + 33.33);",
    "  return fract((p3.x + p3.y) * p3.z);",
    "}",
    "",
    "float smin(float a, float b, float k) {",
    "  float r = exp2(-a / k) + exp2(-b / k);",
    "  return -k * log2(r);",
    "}",
    "",
    "float sinlerp(float a, float b, float w) {",
    "  return mix(a, b, (sin(w * PI - PI / 2.0) + 1.0) / 2.0);",
    "}",
    "",
    "float vn(vec2 p, float s, float seed) {",
    "  vec2 cellp = floor(p / s);",
    "  vec2 relp = mod(p, s);",
    "  float g1 = hash(vec3(cellp, seed));",
    "  float g2 = hash(vec3(cellp.x + 1.0, cellp.y, seed));",
    "  float g3 = hash(vec3(cellp.x + 1.0, cellp.y + 1.0, seed));",
    "  float g4 = hash(vec3(cellp.x, cellp.y + 1.0, seed));",
    "  float bx = sinlerp(g1, g2, relp.x / s);",
    "  float tx = sinlerp(g4, g3, relp.x / s);",
    "  return sinlerp(bx, tx, relp.y / s);",
    "}",
    "",
    "float dbn(vec2 p, float s, float seed) {",
    "  float o = s / 2.0;",
    "  float n0 = vn(p, s, seed);",
    "  float n1 = vn(p + vec2(o, o), s, seed + 0.1);",
    "  float n2 = vn(p + vec2(-o, o), s, seed + 0.2);",
    "  float n3 = vn(p + vec2(o, -o), s, seed + 0.3);",
    "  float n4 = vn(p + vec2(-o, -o), s, seed + 0.4);",
    "  return (2.0 * n0 + 1.5 * n1 + 1.25 * n2 + 1.125 * n3 + n4) / 7.0;",
    "}",
    "",
    "void main() {",
    "  float ref = 700.0 / max(uScale, 0.05);",
    "  vec2 p = gl_FragCoord.xy / iResolution.y * ref;",
    "  float spd = 200.0 * uSpeed;",
    "  float t = iTime;",
    "  vec2 dir = uFlow;",
    "  vec2 perp = vec2(-dir.y, dir.x);",
    "  float distort1 = vn(p + perp * (t * spd), 60.0, 10.0) * 50.0 * uTurbulence;",
    "  float distort2 = vn(p - perp * (t * spd), 120.0, 15.0) * 100.0 * uTurbulence;",
    "  float peaks = dbn(p + distort1 + dir * (t * spd * 0.5), 40.0, 1.0);",
    "  float peaks2 = dbn(p + distort2 - dir * (t * spd * 0.5), 40.0, 0.0);",
    "  float mapeaks = smin(peaks, peaks2, max(uFluidity, 0.001));",
    "  float mGlow = 0.0;",
    "  if (uMouseEnabled > 0.5) {",
    "    vec2 mp = iMouse / iResolution.y * ref;",
    "    float md = length(p - mp) / ref;",
    "    float rr = max(uMouseRadius, 0.02);",
    "    mGlow = exp(-md * md / (rr * rr)) * uMouseStrength;",
    "  }",
    "  float band = (uRimWidth - abs((mapeaks - 0.4) * 2.0)) * 5.0;",
    "  float ltn = clamp(band - vn(p + dir * (t * spd * 0.5), 60.0, 12.0) * uShimmer, 0.0, 1.0);",
    "  ltn = pow(ltn, uSharpness) * uGlow;",
    "  ltn *= clamp(1.0 - mGlow, 0.0, 1.0);",
    "  float h = clamp(0.5 + (peaks - peaks2) * 0.8, 0.0, 1.0);",
    "  vec3 col = palette(h);",
    "  vec3 outc = col * ltn;",
    /* Vignette: rims melt to nothing near the panel borders, so the flow
     * reads as contained in the panel rather than sliced by its edges. */
    "  vec2 q = gl_FragCoord.xy / iResolution.xy;",
    "  float fadeX = smoothstep(0.0, uEdgeFade, q.x) * (1.0 - smoothstep(1.0 - uEdgeFade, 1.0, q.x));",
    "  float fadeY = smoothstep(0.0, uEdgeFade * 1.4, q.y) * (1.0 - smoothstep(1.0 - uEdgeFade * 1.4, 1.0, q.y));",
    "  outc *= fadeX * fadeY;",
    "  float a = clamp(max(outc.r, max(outc.g, outc.b)), 0.0, 1.0);",
    "  gl_FragColor = vec4(outc, a * uOpacity);",
    "}"
  ].join("\n");

  var MAX_COLORS = 4;

  function hexToRGB(hex) {
    var c = String(hex || "").replace("#", "").padEnd(6, "0");
    return [
      parseInt(c.slice(0, 2), 16) / 255,
      parseInt(c.slice(2, 4), 16) / 255,
      parseInt(c.slice(4, 6), 16) / 255
    ];
  }

  function flowVec(d) {
    if (d === "up") return [0, 1];
    if (d === "left") return [-1, 0];
    if (d === "right") return [1, 0];
    return [0, -1];
  }

  function attach(host, options) {
    options = options || {};
    var colors = (options.colors && options.colors.length ? options.colors : ["#8fd0ff", "#5365f6", "#a06ff2"]).slice(0, MAX_COLORS);
    var speed = options.speed != null ? options.speed : 0.5;
    var scale = options.scale != null ? options.scale : 1.6;
    var turbulence = options.turbulence != null ? options.turbulence : 1;
    var fluidity = options.fluidity != null ? options.fluidity : 0.1;
    var rimWidth = options.rimWidth != null ? options.rimWidth : 0.2;
    var sharpness = options.sharpness != null ? options.sharpness : 2.5;
    var shimmer = options.shimmer != null ? options.shimmer : 1.5;
    var glow = options.glow != null ? options.glow : 2;
    var opacity = options.opacity != null ? options.opacity : 0.8;
    var flow = flowVec(options.flowDirection || "up");
    var mixBlendMode = options.mixBlendMode;
    var mouseInteraction = options.mouseInteraction !== false;
    var mouseStrength = options.mouseStrength != null ? options.mouseStrength : 1;
    var mouseRadius = options.mouseRadius != null ? options.mouseRadius : 0.35;
    var mouseDampening = options.mouseDampening != null ? options.mouseDampening : 0.15;
    /* Fraction of the panel size kept clear of rims on every side. */
    var edgeFade = options.edgeFade != null ? options.edgeFade : 0.18;

    var canvas = document.createElement("canvas");
    canvas.className = "ferrofluid-canvas";
    canvas.setAttribute("aria-hidden", "true");
    host.appendChild(canvas);
    if (mixBlendMode) canvas.style.mixBlendMode = mixBlendMode;

    var gl = canvas.getContext("webgl", { alpha: true, antialias: false, premultipliedAlpha: false });
    if (!gl) { canvas.remove(); return null; }

    var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    var program = null;
    try {
      program = gl.createProgram();
      function compile(type, src) {
        var shader = gl.createShader(type);
        gl.shaderSource(shader, src);
        gl.compileShader(shader);
        if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
        return shader;
      }
      gl.attachShader(program, compile(gl.VERTEX_SHADER, VERT));
      gl.attachShader(program, compile(gl.FRAGMENT_SHADER, FRAG));
      gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
    } catch (error) { canvas.remove(); return null; }
    gl.useProgram(program);

    var buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    var posLoc = gl.getAttribLocation(program, "position");
    gl.enableVertexAttribArray(posLoc);
    gl.vertexAttribPointer(posLoc, 2, gl.FLOAT, false, 0, 0);

    function u(name) { return gl.getUniformLocation(program, name); }
    var uniforms = {
      iResolution: u("iResolution"), iMouse: u("iMouse"), iTime: u("iTime"),
      uColor0: u("uColor0"), uColor1: u("uColor1"), uColor2: u("uColor2"), uColor3: u("uColor3"),
      uColorCount: u("uColorCount"), uFlow: u("uFlow"), uSpeed: u("uSpeed"),
      uScale: u("uScale"), uTurbulence: u("uTurbulence"), uFluidity: u("uFluidity"),
      uRimWidth: u("uRimWidth"), uSharpness: u("uSharpness"), uShimmer: u("uShimmer"),
      uGlow: u("uGlow"), uOpacity: u("uOpacity"), uMouseEnabled: u("uMouseEnabled"),
      uMouseStrength: u("uMouseStrength"), uMouseRadius: u("uMouseRadius"), uEdgeFade: u("uEdgeFade")
    };

    var rgb = colors.map(hexToRGB);
    while (rgb.length < MAX_COLORS) rgb.push(rgb[rgb.length - 1]);
    gl.uniform3f(uniforms.uColor0, rgb[0][0], rgb[0][1], rgb[0][2]);
    gl.uniform3f(uniforms.uColor1, rgb[1][0], rgb[1][1], rgb[1][2]);
    gl.uniform3f(uniforms.uColor2, rgb[2][0], rgb[2][1], rgb[2][2]);
    gl.uniform3f(uniforms.uColor3, rgb[3][0], rgb[3][1], rgb[3][2]);
    gl.uniform1i(uniforms.uColorCount, colors.length);
    gl.uniform2f(uniforms.uFlow, flow[0], flow[1]);
    gl.uniform1f(uniforms.uSpeed, speed);
    gl.uniform1f(uniforms.uScale, scale);
    gl.uniform1f(uniforms.uTurbulence, turbulence);
    gl.uniform1f(uniforms.uFluidity, fluidity);
    gl.uniform1f(uniforms.uRimWidth, rimWidth);
    gl.uniform1f(uniforms.uSharpness, sharpness);
    gl.uniform1f(uniforms.uShimmer, shimmer);
    gl.uniform1f(uniforms.uGlow, glow);
    gl.uniform1f(uniforms.uOpacity, opacity);
    gl.uniform1f(uniforms.uMouseStrength, mouseStrength);
    gl.uniform1f(uniforms.uMouseRadius, mouseRadius);
    gl.uniform1f(uniforms.uMouseEnabled, 0);
    gl.uniform1f(uniforms.uEdgeFade, edgeFade);

    var width = 1, height = 1, dpr = 1;
    var mouse = [0, 0], mouseTarget = [0, 0];
    var visible = true, frame = 0, disposed = false, last = 0;

    var observers = [];
    function resize(observedBox) {
      if (disposed) return;
      var rect = observedBox && typeof observedBox.width === "number"
        ? observedBox
        : host.getBoundingClientRect();
      width = Math.max(1, Math.round(rect.width));
      height = Math.max(1, Math.round(rect.height));
      dpr = Math.min(window.devicePixelRatio || 1, 1.25);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      gl.viewport(0, 0, canvas.width, canvas.height);
      drawFrame(last);
    }

    function drawFrame(time) {
      if (disposed) return;
      gl.uniform2f(uniforms.iResolution, canvas.width, canvas.height);
      gl.uniform2f(uniforms.iMouse, mouse[0], mouse[1]);
      gl.uniform1f(uniforms.iTime, time * 0.001);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }

    var lastPaint = 0;
    function loop(t) {
      if (disposed) return;
      frame = 0;
      if (!visible || document.hidden) return;
      if (t - lastPaint < 1000 / 24) { frame = requestAnimationFrame(loop); return; }
      lastPaint = t;
      if (mouseDampening > 0) {
        var dt = last ? Math.min(64, t - last) : 16;
        var factor = 1 - Math.exp(-(dt / 1000) / Math.max(1e-4, mouseDampening));
        mouse[0] += (mouseTarget[0] - mouse[0]) * factor;
        mouse[1] += (mouseTarget[1] - mouse[1]) * factor;
      }
      last = t;
      drawFrame(t);
      frame = requestAnimationFrame(loop);
    }

    function start() {
      if (disposed || frame) return;
      if (reduceMotion.matches) { drawFrame(4000); return; }
      frame = requestAnimationFrame(loop);
    }
    function stop() { if (frame) { cancelAnimationFrame(frame); frame = 0; } }

    if (mouseInteraction) {
      canvas.addEventListener("pointermove", function (event) {
        var rect = canvas.getBoundingClientRect();
        var x = (event.clientX - rect.left) * dpr;
        var y = (rect.height - (event.clientY - rect.top)) * dpr;
        mouseTarget = [x, y];
        if (mouseDampening <= 0) mouse = [x, y];
      });
    }

    if (typeof ResizeObserver === "function") {
      var sizeObserver = new ResizeObserver(function (entries) { resize(entries[0].contentRect); });
      observers.push(sizeObserver);
      sizeObserver.observe(host);
    }
    else window.addEventListener("resize", resize);

    if (typeof IntersectionObserver === "function") {
      var visibilityObserver = new IntersectionObserver(function (entries) {
        visible = entries[0].isIntersecting;
        if (visible) start(); else stop();
      }, { rootMargin: "120px" });
      observers.push(visibilityObserver);
      visibilityObserver.observe(host);
    }

    function syncMotion() {
      if (disposed) return;
      if (reduceMotion.matches) { stop(); drawFrame(4000); } else start();
    }
    reduceMotion.addEventListener("change", syncMotion);

    function syncVisibility() {
      if (document.hidden) stop();
      else start();
    }
    document.addEventListener("visibilitychange", syncVisibility);

    resize();
    start();

    return {
      destroy: function () {
        disposed = true;
        stop();
        observers.forEach(observer => observer.disconnect());
        reduceMotion.removeEventListener("change", syncMotion);
        window.removeEventListener("resize", resize);
        document.removeEventListener("visibilitychange", syncVisibility);
        if (canvas.parentElement === host) canvas.remove();
      }
    };
  }

  window.DeyttFerrofluid = { attach: attach };
}());
