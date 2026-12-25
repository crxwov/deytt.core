/* Dither waves background — vanilla WebGL port of the React Bits <Dither />.
 * Public API: DeyttDither.attach(host, presetName) -> handle | null
 * The canvas is inserted as the first child of the host; page CSS lifts the
 * real content above it. Pauses when offscreen or hidden, honors
 * prefers-reduced-motion (renders one static frame instead of animating).
 */
(function () {
  "use strict";

  /* Color presets match the site canvases exactly (see :root tokens), so the
   * animated area blends seamlessly with the surrounding page background. */
  var PRESETS = {
    /* index.html: --canvas #f4f7fb / dark #070b14. Wave color lands on the
     * page through the alpha channel, so it can stay saturated. */
    hero: {
      light: { bg: [0.957, 0.969, 0.984], wave: [0.5, 0.59, 0.96] },
      dark: { bg: [0.027, 0.043, 0.078], wave: [0.36, 0.44, 0.8] }
    },
    /* portal.css pages: --canvas #f5f8ff / dark #070c16. */
    page: {
      light: { bg: [0.961, 0.973, 1.0], wave: [0.44, 0.54, 0.95] },
      dark: { bg: [0.027, 0.047, 0.086], wave: [0.32, 0.4, 0.78] }
    }
  };

  var VERT = [
    "precision highp float;",
    "attribute vec2 aPos;",
    "void main() { gl_Position = vec4(aPos, 0.0, 1.0); }"
  ].join("\n");

  /* Perlin-ish waves (classic cnoise + fbm domain warp), colors resolved here
   * so no postprocessing pass is needed. */
  var FRAG = [
    "precision highp float;",
    "uniform vec2 uRes;",
    "uniform float uTime;",
    "uniform vec3 uWaveColor;",
    "uniform vec3 uBgColor;",
    "uniform vec2 uMouse;",
    "uniform float uMouseEnabled;",
    "uniform sampler2D uBayer;",
    "",
    "vec4 mod289(vec4 x) { return x - floor(x * (1.0/289.0)) * 289.0; }",
    "vec4 permute(vec4 x) { return mod289(((x * 34.0) + 1.0) * x); }",
    "vec4 taylorInvSqrt(vec4 r) { return 1.79284291400159 - 0.85373472095314 * r; }",
    "vec2 fade(vec2 t) { return t*t*t*(t*(t*6.0-15.0)+10.0); }",
    "",
    "float cnoise(vec2 P) {",
    "  vec4 Pi = floor(P.xyxy) + vec4(0.0,0.0,1.0,1.0);",
    "  vec4 Pf = fract(P.xyxy) - vec4(0.0,0.0,1.0,1.0);",
    "  Pi = mod289(Pi);",
    "  vec4 ix = Pi.xzxz; vec4 iy = Pi.yyww;",
    "  vec4 fx = Pf.xzxz; vec4 fy = Pf.yyww;",
    "  vec4 i = permute(permute(ix) + iy);",
    "  vec4 gx = fract(i * (1.0/41.0)) * 2.0 - 1.0;",
    "  vec4 gy = abs(gx) - 0.5;",
    "  vec4 tx = floor(gx + 0.5);",
    "  gx = gx - tx;",
    "  vec2 g00 = vec2(gx.x, gy.x); vec2 g10 = vec2(gx.y, gy.y);",
    "  vec2 g01 = vec2(gx.z, gy.z); vec2 g11 = vec2(gx.w, gy.w);",
    "  vec4 norm = taylorInvSqrt(vec4(dot(g00,g00), dot(g01,g01), dot(g10,g10), dot(g11,g11)));",
    "  g00 *= norm.x; g01 *= norm.y; g10 *= norm.z; g11 *= norm.w;",
    "  float n00 = dot(g00, vec2(fx.x, fy.x));",
    "  float n10 = dot(g10, vec2(fx.y, fy.y));",
    "  float n01 = dot(g01, vec2(fx.z, fy.z));",
    "  float n11 = dot(g11, vec2(fx.w, fy.w));",
    "  vec2 fade_xy = fade(Pf.xy);",
    "  vec2 n_x = mix(vec2(n00, n01), vec2(n10, n11), fade_xy.x);",
    "  return 2.3 * mix(n_x.x, n_x.y, fade_xy.y);",
    "}",
    "",
    "const int OCTAVES = 4;",
    "float fbm(vec2 p) {",
    "  float value = 0.0;",
    "  float amp = 1.0;",
    "  float freq = 3.0;",
    "  for (int i = 0; i < OCTAVES; i++) {",
    "    value += amp * abs(cnoise(p));",
    "    p *= freq;",
    "    amp *= 0.3;",
    "  }",
    "  return value;",
    "}",
    "",
    "float pattern(vec2 p) {",
    "  vec2 p2 = p - uTime * 0.032;",
    "  return fbm(p + fbm(p2));",
    "}",
    "",
    "void main() {",
    "  vec2 uv = gl_FragCoord.xy / uRes.xy;",
    "  vec2 p = uv - 0.5;",
    "  p.x *= uRes.x / uRes.y;",
    "  p *= 1.35;",
    "  float f = pattern(p);",
    "  if (uMouseEnabled > 0.5) {",
    "    vec2 m = uMouse / uRes - 0.5;",
    "    m.x *= uRes.x / uRes.y;",
    "    m *= 1.35;",
    "    m.y = -m.y;",
    "    float d = length(p - m);",
    "    f += 0.5 * (1.0 - smoothstep(0.0, 0.5, d));",
    "  }",
     /* Waves run from the top edge (soft under the topbar) and dissolve
      * toward the bottom seam: amplitude fades out fully, so the canvas
      * never meets the page background with a visible line. */
    "  float edge = smoothstep(0.0, 0.16, uv.y) * (1.0 - smoothstep(0.62, 0.96, uv.y));",
    "  float a = clamp(f * 0.88 - 0.04, 0.0, 1.0) * edge * 1.12;",
    /* 8x8 Bayer ordered dithering of the coverage (4 tones) - the signature
     * React Bits look, applied to alpha so the composite stays seamless.
     * The matrix arrives as an 8x8 luminance texture (WebGL1-safe). */
    "  float ps = 2.0;",
    "  vec2 sc = floor(gl_FragCoord.xy / ps);",
    "  float bayer = texture2D(uBayer, mod(sc, 8.0) / 8.0).r;",
    "  a = floor(a * 4.0 + bayer) / 4.0;",
    "  gl_FragColor = vec4(uWaveColor, a);",
    "}"
  ].join("\n");

  function compile(gl, type, src) {
    var shader = gl.createShader(type);
    gl.shaderSource(shader, src);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      throw new Error(gl.getShaderInfoLog(shader) || "shader compile failed");
    }
    return shader;
  }

  function attach(host, presetName) {
    var preset = PRESETS[presetName] || PRESETS.hero;
    var canvas = document.createElement("canvas");
    canvas.className = "dither-canvas";
    canvas.setAttribute("aria-hidden", "true");
    host.insertBefore(canvas, host.firstChild);

    var gl = canvas.getContext("webgl", { antialias: false, alpha: true, premultipliedAlpha: false, powerPreference: "low-power" });
    if (!gl) {
      canvas.remove();
      return null;
    }

    var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    var program = null;
    try {
      program = gl.createProgram();
      gl.attachShader(program, compile(gl, gl.VERTEX_SHADER, VERT));
      gl.attachShader(program, compile(gl, gl.FRAGMENT_SHADER, FRAG));
      gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
        throw new Error(gl.getProgramInfoLog(program) || "link failed");
      }
    } catch (error) {
      canvas.remove();
      return null;
    }
    gl.useProgram(program);

    var buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    var loc = gl.getAttribLocation(program, "aPos");
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);

    var uRes = gl.getUniformLocation(program, "uRes");
    var uTime = gl.getUniformLocation(program, "uTime");
    var uWave = gl.getUniformLocation(program, "uWaveColor");
    var uBg = gl.getUniformLocation(program, "uBgColor");
    var uMouse = gl.getUniformLocation(program, "uMouse");
    var uMouseEnabled = gl.getUniformLocation(program, "uMouseEnabled");

    /* 8x8 Bayer matrix packed into an LUMINANCE texture; NEAREST keeps the
     * cells crisp. WebGL1 has no dynamic array indexing, hence the texture. */
    var BAYER = [
      0, 48, 12, 60, 3, 51, 15, 63,
      32, 16, 44, 28, 35, 19, 47, 31,
      8, 56, 4, 52, 11, 59, 7, 55,
      40, 24, 36, 20, 43, 27, 39, 23,
      2, 50, 14, 62, 1, 49, 13, 61,
      34, 18, 46, 30, 33, 17, 45, 29,
      10, 58, 6, 54, 9, 57, 5, 53,
      42, 26, 38, 22, 41, 25, 37, 21
    ];
    var bayerTex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, bayerTex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.LUMINANCE, 8, 8, 0, gl.LUMINANCE, gl.UNSIGNED_BYTE,
      new Uint8Array(BAYER.map(function (v) { return Math.round(v / 64 * 255); })));
    gl.uniform1i(gl.getUniformLocation(program, "uBayer"), 0);

    /* The canvas stays transparent: the fragment writes the wave color with
     * dithered coverage in alpha (straight alpha, no GL blending), so the
     * browser composites it over the host background exactly and a hard
     * canvas edge is impossible by construction. */
    gl.clearColor(0, 0, 0, 0);

    var width = 1, height = 1, dpr = 1;
    var mouse = [0, 0], mouseActive = false;
    var visible = true, frame = 0, disposed = false;
    /* Own clock: advances only while frames are rendered, so returning to
     * the tab resumes smoothly instead of jumping by the away-time. */
    var clock = 12.0, lastFrame = 0;

    function palette() {
      var dark = document.documentElement.dataset.theme === "dark";
      return dark ? preset.dark : preset.light;
    }

    var observers = [];
    function resize(observedBox) {
      if (disposed) return;
      var box = observedBox && typeof observedBox.width === "number"
        ? observedBox
        : host.getBoundingClientRect();
      width = Math.max(1, Math.round(box.width));
      height = Math.max(1, Math.round(box.height));
      dpr = Math.min(window.devicePixelRatio || 1, 1.25);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      gl.viewport(0, 0, canvas.width, canvas.height);
      render(null);
    }

    function render(time) {
      if (disposed) return;
      var c = palette();
      gl.uniform2f(uRes, canvas.width, canvas.height);
      gl.uniform1f(uTime, time == null ? 12.0 : time);
      gl.uniform3f(uWave, c.wave[0], c.wave[1], c.wave[2]);
      gl.uniform3f(uBg, c.bg[0], c.bg[1], c.bg[2]);
      gl.uniform2f(uMouse, mouse[0], mouse[1]);
      gl.uniform1f(uMouseEnabled, mouseActive && !reduceMotion.matches ? 1 : 0);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }

    var lastPaint = 0;
    function loop(time) {
      if (disposed) return;
      frame = 0;
      if (!visible || document.hidden) return;
      if (time - lastPaint < 1000 / 24) { frame = requestAnimationFrame(loop); return; }
      lastPaint = time;
      if (lastFrame) clock += Math.min(time - lastFrame, 50) * 0.001;
      lastFrame = time;
      render(clock);
      frame = requestAnimationFrame(loop);
    }

    function start() {
      var saveData = navigator.connection && navigator.connection.saveData;
      var compactViewport = window.matchMedia("(max-width: 760px)").matches;
      if (disposed || frame || reduceMotion.matches || saveData || compactViewport) {
        if (reduceMotion.matches || saveData || compactViewport) render(clock);
        return;
      }
      lastFrame = 0;
      frame = requestAnimationFrame(loop);
    }

    function stop() {
      if (frame) { cancelAnimationFrame(frame); frame = 0; }
    }

    function onPointerMove(event) {
      var rect = canvas.getBoundingClientRect();
      var x = (event.clientX - rect.left) * dpr;
      var y = (event.clientY - rect.top) * dpr;
      /* Ignore 0,0 — some browsers fire a synthetic move before the real one. */
      if (!mouseActive && x < 1 && y < 1) return;
      mouse = [x, y];
      mouseActive = true;
      /* Repaint immediately even when the rAF loop is paused (offscreen/reduced
       * motion) so the cursor highlight is not delayed by a frame. */
      if (!frame) render(clock);
    }
    function onPointerLeave() { mouseActive = false; if (!frame) render(clock); }
    host.addEventListener("pointermove", onPointerMove);
    host.addEventListener("pointerleave", onPointerLeave);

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
      if (reduceMotion.matches) { stop(); render(clock); } else start();
    }
    reduceMotion.addEventListener("change", syncMotion);

    function syncVisibility() {
      if (document.hidden) stop();
      else start();
    }
    document.addEventListener("visibilitychange", syncVisibility);

    /* Theme flips change the palette; while animating the next frame repaints
     * anyway, so only paused canvases (reduced motion, offscreen) need a kick. */
    var themeObserver = new MutationObserver(function () { if (!frame) render(clock); });
    observers.push(themeObserver);
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

    resize();
    start();

    return {
      destroy: function () {
        disposed = true;
        host.removeEventListener("pointermove", onPointerMove);
        host.removeEventListener("pointerleave", onPointerLeave);
        stop();
        observers.forEach(observer => observer.disconnect());
        reduceMotion.removeEventListener("change", syncMotion);
        window.removeEventListener("resize", resize);
        document.removeEventListener("visibilitychange", syncVisibility);
        if (canvas.parentElement === host) canvas.remove();
      }
    };
  }

  window.DeyttDither = { attach: attach };
}());
