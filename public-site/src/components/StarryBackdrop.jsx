import { useEffect, useRef, useState } from 'react';
import { Pause, Play } from 'lucide-react';
import galaxyDocument from '../assets/cabinet-galaxy.html?raw';

export default function StarryBackdrop() {
  const frame = useRef(null);
  const [loaded, setLoaded] = useState(false);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    if (!loaded) return;
    const element = frame.current;
    const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
    let visible = false;
    const updateMotion = () => {
      const enabled = visible && !paused && !reducedMotion.matches && !document.hidden;
      element.dataset.motion = enabled ? 'running' : 'paused';
      element.contentWindow?.postMessage({ type: 'deytt-galaxy-motion', enabled }, '*');
    };
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      updateMotion();
    });
    observer.observe(element);
    reducedMotion.addEventListener('change', updateMotion);
    document.addEventListener('visibilitychange', updateMotion);
    updateMotion();
    return () => {
      observer.disconnect();
      reducedMotion.removeEventListener('change', updateMotion);
      document.removeEventListener('visibilitychange', updateMotion);
      element.contentWindow?.postMessage({ type: 'deytt-galaxy-motion', enabled: false }, '*');
    };
  }, [loaded, paused]);

  return (
    <>
      <iframe
        ref={frame}
        className="cabinet-galaxy"
        srcDoc={galaxyDocument}
        title="звёздное небо"
        aria-hidden="true"
        tabIndex={-1}
        sandbox="allow-scripts"
        onLoad={() => setLoaded(true)}
      />
      <button
        type="button"
        className="cabinet-galaxy-toggle"
        aria-label={paused ? 'включить анимацию звёзд' : 'приостановить анимацию звёзд'}
        onClick={() => setPaused(!paused)}
      >
        {paused ? <Play size={16} /> : <Pause size={16} />}
      </button>
    </>
  );
}
