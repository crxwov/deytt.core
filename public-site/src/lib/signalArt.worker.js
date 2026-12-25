import { getCachedAtlasGeometry, loadAtlasGeometry, paintScene } from './signalArtEngine';

const instances = new Map();
let rafId = 0;
let lastNow = 0;

const rAF =
  typeof self !== 'undefined' && typeof self.requestAnimationFrame === 'function'
    ? self.requestAnimationFrame.bind(self)
    : (cb) => setTimeout(() => cb(performance.now()), 16);

const cAF =
  typeof self !== 'undefined' && typeof self.cancelAnimationFrame === 'function'
    ? self.cancelAnimationFrame.bind(self)
    : clearTimeout;

function paintInstance(inst) {
  if (!inst.width || !inst.height) return;
  paintScene(
    inst.ctx,
    inst.width,
    inst.height,
    inst.scene,
    inst.time,
    inst.tilt,
    getCachedAtlasGeometry(),
    inst.small,
  );
}

function tick(now) {
  rafId = 0;
  const elapsed = lastNow ? Math.min(now - lastNow, 50) / 1000 : 0;
  lastNow = now;

  let anyActive = false;
  for (const inst of instances.values()) {
    if (!inst.visible || inst.reduced) continue;
    anyActive = true;
    if (elapsed > 0) {
      inst.time += elapsed;
      inst.tilt += (inst.target - inst.tilt) * (1 - Math.exp(-elapsed * 5));
      paintInstance(inst);
    }
  }

  if (anyActive) {
    rafId = rAF(tick);
  }
}

function syncLoop() {
  let anyActive = false;
  for (const inst of instances.values()) {
    if (inst.visible && !inst.reduced) {
      anyActive = true;
      break;
    }
  }
  if (anyActive && !rafId) {
    lastNow = performance.now();
    rafId = rAF(tick);
  } else if (!anyActive && rafId) {
    cAF(rafId);
    rafId = 0;
  }
}

self.onmessage = (event) => {
  const msg = event.data;
  if (!msg || !msg.type) return;

  if (msg.type === 'init') {
    const ctx = msg.canvas.getContext('2d');
    const inst = {
      id: msg.id,
      canvas: msg.canvas,
      ctx,
      scene: msg.scene,
      small: msg.small,
      width: 0,
      height: 0,
      time: 0,
      tilt: 0,
      target: 0,
      visible: false,
      reduced: false,
    };
    instances.set(msg.id, inst);
    if (msg.scene === 'atlas' && !getCachedAtlasGeometry()) {
      loadAtlasGeometry().then((geom) => {
        if (!geom) return;
        for (const item of instances.values()) {
          if (item.scene === 'atlas' && item.visible) paintInstance(item);
        }
      });
    }
    return;
  }

  const inst = instances.get(msg.id);
  if (!inst) return;

  if (msg.type === 'resize') {
    inst.width = msg.width;
    inst.height = msg.height;
    inst.canvas.width = msg.width;
    inst.canvas.height = msg.height;
    inst.ctx.setTransform(msg.scale, 0, 0, msg.scale, msg.left, msg.top);
    if (inst.visible) paintInstance(inst);
  } else if (msg.type === 'state') {
    inst.visible = msg.visible;
    inst.reduced = msg.reduced;
    if (inst.visible) paintInstance(inst);
    syncLoop();
  } else if (msg.type === 'tilt') {
    inst.target = msg.target;
  } else if (msg.type === 'dispose') {
    instances.delete(msg.id);
    syncLoop();
  }
};
