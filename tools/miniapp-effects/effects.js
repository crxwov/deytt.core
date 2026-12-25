import { Renderer, Program, Mesh, Triangle } from 'ogl';
import { moltenVertex, moltenFragment, wavesVertex, wavesFragment, plasmaVertex, plasmaFragment } from './shaders.js';

// One introduction per effect kind per launch; revisiting/rerendering cannot restart it.
const INTRO_SECONDS = 6;
const FRAME_MS = 1000 / 30;
const MAX_DPR = 1.25;
const phases = new Map();
const active = new Map();
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const app = document.getElementById('app');
const uniform = value => ({ value });
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255);

function createEffect(host) {
  const kind = host.dataset.cabinetEffect;
  const molten = kind === 'molten';
  const plasma = kind === 'plasma';
  const canvas = document.createElement('canvas');
  canvas.setAttribute('aria-hidden', 'true');
  const options = { alpha: true, depth: false, antialias: false, powerPreference: 'low-power', premultipliedAlpha: molten };
  let gl, program, geometry, renderer, frame = 0, last = 0, visible = false, disposed = false, cleaned = false;
  let resizeObserver, intersectionObserver, onContextLost;
  let phase = phases.get(kind) || 0;
  const stop = () => { cancelAnimationFrame(frame); frame = 0; last = 0; host.dataset.effectRunning = 'false'; };
  const release = () => { geometry?.remove(); program?.remove(); gl?.getExtension('WEBGL_lose_context')?.loseContext(); };
  function cleanup() {
    if (cleaned) return;
    cleaned = disposed = true; stop();
    resizeObserver?.disconnect(); intersectionObserver?.disconnect();
    if (onContextLost) canvas.removeEventListener('webglcontextlost', onContextLost);
    canvas.remove(); release();
  }
  const fail = () => { cleanup(); host.dataset.effectState = 'fallback'; };
  try {
    gl = canvas.getContext(molten ? 'webgl2' : 'webgl', options);
    if (!gl) { host.dataset.effectState = 'fallback'; return { destroy() {}, refresh() {} }; }
    renderer = new Renderer({ ...options, canvas, webgl: molten ? 2 : 1, dpr: Math.min(devicePixelRatio || 1, MAX_DPR) });
    gl.clearColor(0, 0, 0, 0);
    geometry = new Triangle(gl);
    const uniforms = molten ? {
      iTime: uniform(0), iResolution: uniform([1, 1]), uSpeed: uniform(.15), uScale: uniform(3), uDetail: uniform(3),
      uGlow: uniform(2.4), uCoreSize: uniform(.18), uSwirl: uniform(.8), uFold: uniform(-.2), uBlackPoint: uniform(.03),
      uBrightness: uniform(1.3), uColorMode: uniform(2), uGrain: uniform(0), uGrainIntensity: uniform(0), uOpacity: uniform(.8),
      uMouse: uniform([.5, .5]), uMouseStrength: uniform(0), uEnableMouse: uniform(false),
      uColor1: uniform(rgb('#263896')), uColor2: uniform(rgb('#7c8cff')), uColor3: uniform(rgb('#b1c0ff')),
      uBackgroundColor: uniform(rgb('#3d48c8')), uLightMode: uniform(false)
    } : plasma ? {
      u_res: uniform([1,1]), u_time: uniform(0), u_mouse: uniform([.5,.5]), u_isDark: uniform(document.documentElement.dataset.theme === 'dark' ? 1 : 0),
      u_speed: uniform(.55), u_turbulence: uniform(.8), u_mouseInfluence: uniform(0), u_grain: uniform(.2),
      u_sparkle: uniform(.35), u_vignette: uniform(.7), u_opacity: uniform(1),
      u_darkA: uniform(rgb('#101827')), u_darkB: uniform(rgb('#202d4a')), u_darkC: uniform(rgb('#354360')),
      u_lightA: uniform(rgb('#f2f4fb')), u_lightB: uniform(rgb('#e1e7f6')), u_lightC: uniform(rgb('#c3cff0'))
    } : {
      uTime: uniform(0), uResolution: uniform([1, 1, 1]), uSpeed: uniform(.18), uInnerLines: uniform(20), uOuterLines: uniform(26),
      uWarpIntensity: uniform(.65), uRotation: uniform(-Math.PI / 4), uEdgeFadeWidth: uniform(.08), uColorCycleSpeed: uniform(.35),
      uBrightness: uniform(.12), uColor1: uniform(rgb('#6075ff')), uColor2: uniform(rgb('#94aaff')), uColor3: uniform(rgb('#dce7ff')),
      uMouse: uniform([.5, .5]), uMouseInfluence: uniform(0), uEnableMouse: uniform(false), uLightMode: uniform(0)
    };
    program = new Program(gl, { vertex: molten ? moltenVertex : plasma ? plasmaVertex : wavesVertex, fragment: molten ? moltenFragment : plasma ? plasmaFragment : wavesFragment,
      uniforms, depthTest: false, depthWrite: false, transparent: true });
    if (!gl.getProgramParameter(program.program, gl.LINK_STATUS)) throw new Error('Shader linking failed');
    const mesh = new Mesh(gl, { geometry, program });
    function draw() {
      if (disposed || gl.isContextLost()) return;
      (molten ? uniforms.iTime : plasma ? uniforms.u_time : uniforms.uTime).value = 3.5 + phase;
      renderer.render({ scene: mesh });
      host.dataset.effectState = 'ready';
    }
    function eligible() { return !disposed && visible && !document.hidden && !reduced.matches && phase < INTRO_SECONDS; }
    function tick(time) {
      frame = 0;
      if (!eligible()) { stop(); return; }
      if (!last) last = time;
      const delta = time - last;
      if (delta >= FRAME_MS) {
        phase = Math.min(INTRO_SECONDS, phase + Math.min(delta, 100) / 1000);
        phases.set(kind, phase); last = time;
        try { draw(); } catch { fail(); return; }
      }
      if (eligible()) frame = requestAnimationFrame(tick); else stop();
    }
    function refresh() {
      if (eligible() && !frame) { host.dataset.effectRunning = 'true'; frame = requestAnimationFrame(tick); }
      else if (!eligible()) stop();
    }
    function resize() {
      if (disposed) return;
      const rect = host.getBoundingClientRect();
      renderer.setSize(Math.max(1, Math.round(rect.width)), Math.max(1, Math.round(rect.height)));
      (molten ? uniforms.iResolution : plasma ? uniforms.u_res : uniforms.uResolution).value = molten || plasma ? [gl.drawingBufferWidth, gl.drawingBufferHeight] :
        [gl.drawingBufferWidth, gl.drawingBufferHeight, gl.drawingBufferWidth / gl.drawingBufferHeight];
      try { draw(); } catch { fail(); }
    }
    onContextLost = event => { event.preventDefault(); fail(); };
    canvas.addEventListener('webglcontextlost', onContextLost);
    host.appendChild(canvas);
    resizeObserver = new ResizeObserver(resize); resizeObserver.observe(host); resize();
    intersectionObserver = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; refresh(); });
    intersectionObserver.observe(host);
    function theme() { if (!disposed && plasma) { uniforms.u_isDark.value = document.documentElement.dataset.theme === 'dark' ? 1 : 0; draw(); } }
    return { refresh, theme, destroy: cleanup };
  } catch {
    fail();
    return { destroy() {}, refresh() {} };
  }
}

// The cabinet rerenders its DOM; retain no removed canvases or GPU contexts.
let suspended = false;
function sync() {
  if (suspended) return;
  const hosts = [...app.querySelectorAll('[data-cabinet-effect]')].filter(host => !host.closest('[hidden]'));
  for (const [host, effect] of active) if (!hosts.includes(host)) { effect.destroy(); active.delete(host); }
  if (navigator.connection?.saveData) return;
  for (const host of hosts) if (!active.has(host)) active.set(host, createEffect(host));
}
if (app) {
  new MutationObserver(sync).observe(app, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden'] });
  const refresh = () => { if (!document.hidden) sync(); for (const effect of active.values()) effect.refresh(); };
  document.addEventListener('visibilitychange', refresh);
  reduced.addEventListener('change', refresh);
  new MutationObserver(() => { for (const effect of active.values()) effect.theme?.(); }).observe(document.documentElement, { attributes:true, attributeFilter:['data-theme'] });
  window.addEventListener('pagehide', () => { suspended = true; for (const effect of active.values()) effect.destroy(); active.clear(); });
  window.addEventListener('pageshow', () => { suspended = false; sync(); });
  sync();
}
