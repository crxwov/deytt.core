import React, { useEffect, useRef } from 'react';
import { daytiPose, paintTraffic } from '../lib/connectMotion';
import './ConnectArt.css';

export default function ConnectArt() {
  const host = useRef(null);

  useEffect(() => {
    const root = host.current;
    const scene = root.firstElementChild;
    const canvases = Array.from(root.querySelectorAll('canvas'), node => node.getContext('2d'));
    const pets = root.querySelectorAll('.connect-dayti');
    const media = matchMedia('(prefers-reduced-motion: reduce)');
    let visible = false, frame, last = 0, time = 0;

    function paint(now) {
      if (last) time += Math.min(100, now - last);
      last = now;
      paintTraffic(canvases[0], time, media.matches);
      canvases[1].clearRect(0, 0, 332, 128);
      canvases[1].drawImage(canvases[0].canvas, 0, 0);
      pets.forEach((pet, i) => {
        const distance = i ? 410 : 1100;
        const pose = daytiPose(media.matches ? distance * 10 : time + (i ? 3300 : 6800), distance);
        pet.style.transform = `translateX(${pose.x}px) scale(${pose.direction * 1.18}, 1.18)`;
        pet.style.backgroundPositionX = `${pose.frame * 50}%`;
      });
      if (!media.matches) frame = requestAnimationFrame(paint);
    }

    function sync() {
      cancelAnimationFrame(frame);
      last = 0;
      if (visible && !document.hidden) paint(performance.now());
    }

    const size = new ResizeObserver(() => {
      const scale = Math.min(root.clientWidth / 1140, root.clientHeight / 1110);
      scene.style.transform = `translate(-50%, -50%) scale(${scale})`;
    });
    const view = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      sync();
    });
    size.observe(root);
    view.observe(root);
    media.addEventListener('change', sync);
    document.addEventListener('visibilitychange', sync);
    return () => {
      size.disconnect();
      view.disconnect();
      media.removeEventListener('change', sync);
      document.removeEventListener('visibilitychange', sync);
      cancelAnimationFrame(frame);
    };
  }, []);

  return (
    <div ref={host} aria-hidden="true" className="connect-art pointer-events-none relative w-full h-[min(100vw,51svh,490px)] lg:absolute lg:inset-y-0 lg:right-0 lg:w-[min(52%,1050px)] lg:h-full">
      <div className="connect-studio">
        <div className="connect-display connect-desktop">
          <canvas width="332" height="128" />
          <div className="connect-dayti" />
        </div>
        <div className="connect-display connect-mobile">
          <div className="connect-map"><canvas width="332" height="128" /></div>
          <div className="connect-dayti" />
        </div>
      </div>
    </div>
  );
}
