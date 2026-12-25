import React, { useEffect, useRef, useState } from 'react';
import { getCachedAtlasGeometry, loadAtlasGeometry, paintScene } from '../lib/signalArtEngine';
import prism from '../../assets/hero-relay.webp';
import waveguide from '../../assets/visual-network.webp';
import ring from '../../assets/visual-tariffs.webp';
import display from '../../assets/visual-client.webp';

const art = {
  prism: [prism, 760, 615, 346],
  waveguide: [waveguide, 890, 520, 346],
  diagnostics: [display, 760, 615, 346],
  atlas: [display, 870, 630, 333],
  ring: [ring, 707, 555, 384],
};

let sharedWorker = null;
let workerUnavailable = false;
let nextCanvasId = 1;

function getSharedWorker() {
  if (workerUnavailable) return null;
  if (sharedWorker) return sharedWorker;
  if (
    typeof window === 'undefined' ||
    typeof Worker === 'undefined' ||
    typeof OffscreenCanvas === 'undefined' ||
    typeof HTMLCanvasElement === 'undefined' ||
    !('transferControlToOffscreen' in HTMLCanvasElement.prototype)
  ) {
    return null;
  }
  try {
    sharedWorker = new Worker(new URL('../lib/signalArt.worker.js', import.meta.url), { type: 'module' });
    sharedWorker.addEventListener('error', () => {
      workerUnavailable = true;
      sharedWorker = null;
    });
    return sharedWorker;
  } catch {
    workerUnavailable = true;
    return null;
  }
}

export default function SignalArt({ scene, small = false }) {
  const hostRef = useRef(null);
  const [reduced, setReduced] = useState(() => (typeof matchMedia === 'function' ? matchMedia('(prefers-reduced-motion: reduce)').matches : false));
  const [near, setNear] = useState(!small);
  const time = useRef(0);
  const tilt = useRef(0);

  useEffect(() => {
    if (!small || near || !hostRef.current) return undefined;
    const nearObserver = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setNear(true);
        nearObserver.disconnect();
      }
    }, { rootMargin: '250px' });
    nearObserver.observe(hostRef.current);
    return () => nearObserver.disconnect();
  }, [small, near]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return undefined;

    const canvas = document.createElement('canvas');
    canvas.className = 'w-full h-full';
    canvas.style.mixBlendMode = scene === 'atlas' ? 'normal' : 'screen';
    host.replaceChildren(canvas);

    const media = matchMedia('(prefers-reduced-motion: reduce)');
    const onChange = () => setReduced(media.matches);
    const [, viewWidth, viewHeight, centerY] = art[scene];

    let visible = false;
    let disposed = false;
    let worker = getSharedWorker();
    const id = nextCanvasId++;
    let offscreenActive = false;

    if (worker) {
      try {
        const offscreen = canvas.transferControlToOffscreen();
        worker.postMessage({ type: 'init', id, canvas: offscreen, scene, small }, [offscreen]);
        offscreenActive = true;
      } catch {
        worker = null;
      }
    }

    let ctx = null;
    let frame = 0;
    let last = 0;
    let target = 0;
    let width = 0;
    let height = 0;
    let currentGeom = scene === 'atlas' ? getCachedAtlasGeometry() : null;

    if (!offscreenActive) {
      ctx = canvas.getContext('2d');
      if (scene === 'atlas' && !currentGeom) {
        loadAtlasGeometry().then((geom) => {
          if (disposed || !geom) return;
          currentGeom = geom;
          if (visible) paintFallback();
        });
      }
    }

    function paintFallback() {
      if (!ctx || !width || !height) return;
      paintScene(ctx, width, height, scene, time.current, tilt.current, currentGeom, small);
    }

    function tickFallback(now) {
      const elapsed = Math.min(now - last, 50) / 1000;
      if (elapsed > 0) {
        time.current += elapsed;
        tilt.current += (target - tilt.current) * (1 - Math.exp(-elapsed * 5));
        paintFallback();
        last = now;
      }
      frame = requestAnimationFrame(tickFallback);
    }

    function syncVisibility() {
      const isActive = visible && !document.hidden;
      if (offscreenActive) {
        worker.postMessage({ type: 'state', id, visible: isActive, reduced });
        return;
      }
      cancelAnimationFrame(frame);
      frame = 0;
      if (isActive) paintFallback();
      if (isActive && !reduced) {
        last = performance.now();
        frame = requestAnimationFrame(tickFallback);
      }
    }

    function move(event) {
      const nextTarget = (event.clientX / window.innerWidth - 0.5) * 0.48;
      if (offscreenActive) {
        worker.postMessage({ type: 'tilt', id, target: nextTarget });
      } else {
        target = nextTarget;
      }
    }

    const resize = new ResizeObserver(() => {
      const cw = host.clientWidth;
      const ch = host.clientHeight;
      if (!cw || !ch) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2.5);
      const ratio = small
        ? Math.min(Math.max(dpr, 2), 2.5)
        : Math.min(Math.max(dpr, cw >= 640 ? 2048 / cw : 2), 2560 / cw, 2.5);
      width = Math.max(1, Math.round(cw * ratio));
      height = Math.max(1, Math.round(ch * ratio));
      host.dataset.backingSize = `${width}x${height}`;

      // Register the moving layer and the static photograph in the same 1376×768 frame.
      const scale = Math.min(width / viewWidth, height / viewHeight);
      const centerX = scene === 'waveguide' ? 951 : scene === 'ring' ? 1037 : 1030;
      const left = small ? width / 2 - centerX * scale : width - 1376 * scale;
      const top = height / 2 - centerY * scale;

      host.style.backgroundSize = `${(1376 * scale) / ratio}px ${(768 * scale) / ratio}px`;
      host.style.backgroundPosition = `${left / ratio}px ${top / ratio}px`;
      const start = Math.max(0, (top / height) * 100);
      const end = Math.min(100, ((top + 768 * scale) / height) * 100);
      const fadeStart = Math.max(0, (left / width) * 100);
      const edge = Math.min(width / 2, (1376 - centerX) * scale) / ratio;
      host.style.maskImage = small
        ? `radial-gradient(ellipse ${edge}px 50%, black 57%, transparent)`
        : `linear-gradient(90deg, transparent ${fadeStart}%, black ${fadeStart + (100 - fadeStart) * 0.32}%), linear-gradient(180deg, transparent ${start}%, black ${start + 18}%, black ${end - 24}%, transparent ${end}%)`;

      if (offscreenActive) {
        worker.postMessage({ type: 'resize', id, width, height, scale, left, top });
      } else {
        canvas.width = width;
        canvas.height = height;
        ctx.setTransform(scale, 0, 0, scale, left, top);
        if (visible) paintFallback();
      }
    });

    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      syncVisibility();
    });

    resize.observe(host);
    observer.observe(host);
    media.addEventListener('change', onChange);
    document.addEventListener('visibilitychange', syncVisibility);
    if (!small && !reduced) window.addEventListener('pointermove', move, { passive: true });

    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      resize.disconnect();
      observer.disconnect();
      media.removeEventListener('change', onChange);
      document.removeEventListener('visibilitychange', syncVisibility);
      window.removeEventListener('pointermove', move);
      if (offscreenActive) {
        worker.postMessage({ type: 'dispose', id });
      }
      host.replaceChildren();
    };
  }, [scene, small, reduced]);

  return (
    <div
      style={{ contain: 'layout style paint' }}
      className={small ? 'relative h-32' : 'pointer-events-none relative w-full h-[clamp(240px,min(80vw,40svh),400px)] -mb-[min(16vw,72px)] sm:h-[clamp(270px,46vw,390px)] lg:mb-0 lg:absolute lg:inset-y-0 lg:right-0 lg:w-[min(58%,1050px)] lg:h-full'}
    >
      <div
        ref={hostRef}
        className="w-full h-full bg-no-repeat isolate"
        aria-hidden="true"
        style={{ backgroundImage: near ? `url(${art[scene][0]})` : undefined, maskComposite: 'intersect' }}
      />
    </div>
  );
}
