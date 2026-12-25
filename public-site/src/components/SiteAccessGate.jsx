import { useEffect, useRef, useState } from 'react';
import { Button } from './ui/button';

const SITE_KEY = '0x4AAAAAAGYHry0M2RpDHmPj';
let turnstileReady;

function loadTurnstile() {
  if (window.turnstile) return Promise.resolve(window.turnstile);
  if (!turnstileReady) {
    turnstileReady = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      const timeout = window.setTimeout(() => reject(new Error('timeout')), 15000);
      script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
      script.async = true;
      script.onload = () => {
        window.clearTimeout(timeout);
        window.turnstile ? resolve(window.turnstile) : reject(new Error('unavailable'));
      };
      script.onerror = () => {
        window.clearTimeout(timeout);
        reject(new Error('unavailable'));
      };
      document.head.appendChild(script);
    }).catch((error) => {
      turnstileReady = null;
      throw error;
    });
  }
  return turnstileReady;
}

export default function SiteAccessGate({ children }) {
  const widgetRef = useRef(null);
  const widgetIdRef = useRef(null);
  const [phase, setPhase] = useState('loading');
  const [message, setMessage] = useState('');

  useEffect(() => {
    let active = true;
    fetch('/api/tg/turnstile/status', { cache: 'no-store' })
      .then((response) => {
        if (!response.ok) throw new Error('unavailable');
        return response.json();
      })
      .then(({ verified }) => {
        if (active) setPhase(verified ? 'verified' : 'challenge');
      })
      .catch(() => {
        if (active) {
          setMessage('проверка временно недоступна. обновите страницу.');
          setPhase('error');
        }
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (phase !== 'challenge') return undefined;
    let active = true;
    let widgetId;
    loadTurnstile()
      .then((turnstile) => {
        if (!active || !widgetRef.current) return;
        widgetId = turnstile.render(widgetRef.current, {
          sitekey: SITE_KEY,
          action: 'site_entry',
          callback: async (token) => {
            setMessage('');
            try {
              const response = await fetch('/api/tg/turnstile/verify', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ response: token }),
              });
              if (!response.ok) throw new Error('verification_failed');
              setPhase('verified');
            } catch {
              setMessage('проверка не пройдена. попробуйте ещё раз.');
              if (widgetId) turnstile.reset(widgetId);
            }
          },
          'expired-callback': () => setMessage('проверка истекла. подтвердите её ещё раз.'),
          'error-callback': (errorCode) => {
            const code = String(errorCode ?? '');
            const suffix = /^[0-9]{3,6}$/.test(code) ? ` (код ${code})` : '';
            setMessage(`cloudflare не завершила проверку${suffix}. повторная попытка запустится автоматически. можно повторить проверку кнопкой ниже.`);
          },
          'timeout-callback': () => setMessage('время проверки истекло. повторите проверку.'),
        });
        widgetIdRef.current = widgetId;
      })
      .catch(() => {
        if (active) {
          setMessage('не удалось загрузить проверку. обновите страницу.');
          setPhase('error');
        }
      });
    return () => {
      active = false;
      widgetIdRef.current = null;
      if (widgetId && window.turnstile) window.turnstile.remove(widgetId);
    };
  }, [phase]);

  if (phase === 'verified') return children;

  return (
    <main className="min-h-screen flex items-center justify-center bg-[#111418] px-6 py-12 text-[#f2f4f7]">
      <section aria-labelledby="site-check-title" className="w-full max-w-lg rounded-2xl border border-[#252b33] bg-[#1a1e24] p-6 shadow-sm sm:p-8">
        <h1 id="site-check-title" className="text-xl font-medium tracking-tight">подтвердите, что вы человек</h1>
        <p className="mt-2 text-sm leading-6 text-[#a1a9b6]">проверка cloudflare защищает сайт и вход в личный кабинет.</p>
        {phase === 'loading' && <p role="status" className="mt-6 text-sm text-[#a1a9b6]">загрузка проверки…</p>}
        {phase === 'challenge' && <div ref={widgetRef} className="mt-6 min-h-[65px]" />}
        {message && <p role="alert" aria-live="polite" className="mt-4 text-sm text-[#ff8b91]">{message}</p>}
        {(phase === 'error' || (phase === 'challenge' && message)) && (
          <Button
            type="button"
            variant="outline"
            size="xl"
            onClick={() => {
              if (phase === 'error') {
                window.location.reload();
              } else if (widgetIdRef.current !== null) {
                setMessage('');
                window.turnstile.reset(widgetIdRef.current);
              }
            }}
            className="mt-5 motion-reduce:transition-none motion-reduce:transform-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#38bdf8]"
          >
            {phase === 'error' ? 'обновить страницу' : 'повторить проверку'}
          </Button>
        )}
      </section>
    </main>
  );
}
