import React, { Suspense, lazy, useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { MotionConfig, motion, AnimatePresence } from 'framer-motion';
import { ArrowRight, CheckCircle, ExternalLink, Menu, User } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Separator } from '@/components/ui/separator';

const AuthModal = lazy(() => import('./components/AuthModal'));
const CheckoutModal = lazy(() => import('./components/CheckoutModal'));
const CabinetConsole = lazy(() => import('./components/CabinetConsole'));

const HomePage = lazy(() => import('./pages/HomePage'));
const ConnectPage = lazy(() => import('./pages/ConnectPage'));
const NetworkPage = lazy(() => import('./pages/NetworkPage'));
const TariffsPage = lazy(() => import('./pages/TariffsPage'));
const FaqPage = lazy(() => import('./pages/FaqPage'));

import { CANONICAL_TARIFFS, EASE_OUT, NAV_PAGES } from './data/siteData';
import { FALLBACK_TARIFF_CATALOG, normalizeTariffCatalog, resolveSubscriptionTariff, tariffPlans } from './lib/tariffs';
import { CONNECT_RELEASES_URL, downloadConnect } from './lib/connectDownloads';
import logoDWhite from './assets/logo-d-white.png';

const PAGE_META = {
  '/': {
    title: 'deytt — vpn-сервис deytt./vpn и клиент deytt./connect (deytt.space)',
    description: 'deytt (deytt.space) — vpn-сервис deytt./vpn и открытый клиент deytt./connect для windows и android с умным разделением трафика: российские банки идут напрямую, медиа и ai-сервисы — через шифрованный шлюз.',
    canonical: 'https://deytt.space/',
    robots: 'index, follow, max-image-preview:large, max-snippet:-1',
  },
  '/connect': {
    title: 'скачать deytt./connect — vpn-клиент deytt для windows и android',
    description: 'официальный открытый vpn-клиент deytt./connect для windows (msi) и android (apk): выбор маршрута, split-tunneling, vless reality, hysteria 2, trojan и amneziawg.',
    canonical: 'https://deytt.space/connect',
    robots: 'index, follow, max-image-preview:large, max-snippet:-1',
  },
  '/network': {
    title: 'сеть и протоколы deytt — vless reality, hysteria 2, trojan, amneziawg',
    description: 'архитектура сети deytt./vpn: протоколы vless reality, hysteria 2, trojan и amneziawg, умное разделение трафика и встроенный mtproto-прокси для telegram.',
    canonical: 'https://deytt.space/network',
    robots: 'index, follow, max-image-preview:large, max-snippet:-1',
  },
  '/tariffs': {
    title: 'тарифы deytt — подписка deytt./vpn от 59 ₽/мес',
    description: 'подписка deytt./vpn от 59 ₽/мес: клиент deytt./connect, безлимитный трафик, гибкий выбор устройств и оплата через сбп, карту или telegram stars.',
    canonical: 'https://deytt.space/tariffs/',
    robots: 'index, follow, max-image-preview:large, max-snippet:-1',
  },
  '/faq': {
    title: 'вопросы и инструкции deytt — настройка deytt./connect и политика без логов',
    description: 'ответы о запуске deytt./connect, раздельной маршрутизации банков, политике без логов подключений, удалении данных и оплате подписки deytt./vpn.',
    canonical: 'https://deytt.space/faq',
    robots: 'index, follow, max-image-preview:large, max-snippet:-1',
  },
  '/cabinet': {
    title: 'кабинет · deytt.',
    description: 'личный кабинет подписки deytt./vpn.',
    canonical: 'https://deytt.space/cabinet',
    robots: 'noindex, nofollow',
  },
};

function parseGoogleJwt(token) {
  try {
    const base64Url = token.split('.')[1];
    const base64 = base64Url.replace(/-/g, '+').replace(/_/g, '/');
    const jsonPayload = decodeURIComponent(
      atob(base64)
        .split('')
        .map((c) => '%' + ('00' + c.charCodeAt(0).toString(16)).slice(-2))
        .join('')
    );
    return JSON.parse(jsonPayload);
  } catch {
    return null;
  }
}

function resolveRoute(pathname, hash) {
  const cleanHash = (hash || '').replace(/^#\/?/, '').toLowerCase();
  const cleanPath = (pathname || '/').replace(/\/+$/, '').toLowerCase() || '/';

  if (cleanHash === 'cabinet' || cleanPath === '/cabinet') return '/cabinet';
  if (cleanHash === 'client' || cleanHash === 'connect' || cleanPath === '/connect' || cleanPath === '/download') return '/connect';
  if (['network', 'protocols', 'routing', 'architecture'].includes(cleanHash) || ['/network', '/protocols', '/architecture'].includes(cleanPath)) return '/network';
  if (cleanHash === 'tariffs' || cleanPath === '/tariffs') return '/tariffs';
  if (cleanHash === 'faq' || cleanHash === 'info' || cleanPath === '/faq' || cleanPath === '/info') return '/faq';
  return '/';
}

export default function App({ telegramMiniApp = false }) {
  const [authAttempt, setAuthAttempt] = useState(0);
  const [telegramError, setTelegramError] = useState('');
  const telegramAuth = useRef(null);
  const retryTelegram = () => {
    setUser(null);
    setTelegramError('');
    setAuthAttempt((attempt) => attempt + 1);
  };
  const [route, setRoute] = useState(() => telegramMiniApp ? '/cabinet' : resolveRoute(window.location.pathname, window.location.hash));
  const [heroPlatform, setHeroPlatform] = useState(() => {
    if (/Android/i.test(navigator.userAgent)) return 'android';
    if (/iPad|iPhone|iPod/i.test(navigator.userAgent)) return 'ios';
    return 'windows';
  });
  const [tariffCatalog, setTariffCatalog] = useState(FALLBACK_TARIFF_CATALOG);
  const plans = useMemo(() => tariffPlans(tariffCatalog), [tariffCatalog]);

  useEffect(() => {
    let active = true;
    fetch('/api/tg/tariffs', { credentials: 'same-origin' })
      .then((response) => response.ok ? response.json() : null)
      .then((catalog) => {
        if (active && catalog) setTariffCatalog(normalizeTariffCatalog(catalog));
      })
      .catch(() => {});
    return () => { active = false; };
  }, []);

  const [user, setUser] = useState(() => {
    if (telegramMiniApp) return null;
    try {
      const saved = localStorage.getItem('deytt_user');
      if (saved) {
        const parsed = JSON.parse(saved);
        if (parsed.avatar?.startsWith('blob:') || parsed.avatar?.startsWith('/api/tg/me/avatar')) {
          parsed.avatar = '';
          localStorage.setItem('deytt_user', JSON.stringify(parsed));
        }
        if (parsed.email === 'guest@deytt.space' || parsed.email?.includes('guest@')) {
          parsed.email = '';
          localStorage.setItem('deytt_user', JSON.stringify(parsed));
        }
        if (parsed.username === '@deytt_demo' || parsed.id === 'usr_demo_77' || parsed.provider === 'demo') {
          localStorage.removeItem('deytt_user');
          return null;
        }
        // Remove obsolete Google demo entitlements from cached sessions.
        if (parsed.provider === 'google' && parsed.daysLeft === 60) {
          parsed.isSubscribed = false;
          parsed.isPaidSubscribed = false;
          parsed.plan = null;
          parsed.planCode = null;
          parsed.daysLeft = 0;
          parsed.expireDate = null;
          parsed.subToken = null;
          parsed.devices = [];
          parsed.trafficUsed = '0 ГБ';
          localStorage.setItem('deytt_user', JSON.stringify(parsed));
        }
        return parsed;
      }
      return null;
    } catch {
      return null;
    }
  });

  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [checkoutModalOpen, setCheckoutModalOpen] = useState(false);
  const [selectedPlanForCheckout, setSelectedPlanForCheckout] = useState(CANONICAL_TARIFFS[1]);
  const [toastMessage, setToastMessage] = useState(null);

  const showToast = (msg) => {
    setToastMessage(msg);
    setTimeout(() => setToastMessage(null), 3200);
  };

  const navigate = useCallback((nextPath) => {
    const target = resolveRoute(nextPath, '');
    if (telegramMiniApp) {
      if (target !== '/cabinet') {
        const url = new URL(target, window.location.origin).href;
        if (window.Telegram?.WebApp?.openLink) window.Telegram.WebApp.openLink(url);
        else window.open(url, '_blank', 'noopener');
      }
      return;
    }
    if (window.location.pathname !== target || window.location.hash) {
      window.history.pushState({}, '', target);
    }
    setRoute(target);
    window.scrollTo({ top: 0, behavior: 'auto' });
  }, [telegramMiniApp]);

  useEffect(() => {
    const meta = PAGE_META[route] || PAGE_META['/'];
    document.title = meta.title;

    const setMetaTag = (name, content) => {
      let el = document.querySelector(`meta[name="${name}"]`);
      if (!el) {
        el = document.createElement('meta');
        el.setAttribute('name', name);
        document.head.appendChild(el);
      }
      el.setAttribute('content', content);
    };

    setMetaTag('description', meta.description);
    setMetaTag('robots', telegramMiniApp ? 'noindex, nofollow' : meta.robots);

    let canonical = document.querySelector('link[rel="canonical"]');
    if (!canonical) {
      canonical = document.createElement('link');
      canonical.setAttribute('rel', 'canonical');
      document.head.appendChild(canonical);
    }
    canonical.setAttribute('href', meta.canonical);
  }, [route, telegramMiniApp]);

  useEffect(() => {
    if (telegramMiniApp) return;
    const onPopOrHash = () => {
      setRoute(resolveRoute(window.location.pathname, window.location.hash));
    };
    window.addEventListener('popstate', onPopOrHash);
    window.addEventListener('hashchange', onPopOrHash);

    const params = new URLSearchParams(window.location.search);
    if (params.get('auth') === '1') {
      setAuthModalOpen(true);
    }

    return () => {
      window.removeEventListener('popstate', onPopOrHash);
      window.removeEventListener('hashchange', onPopOrHash);
    };
  }, [telegramMiniApp]);

  const syncWebUser = useCallback(async (baseUser, telegramProfile) => {
    if (!baseUser) return baseUser;

    if (baseUser.provider === 'telegram' || (baseUser.tgId && Number(baseUser.tgId) <= 0xFFFFFFFFFF)) {
      const token = baseUser.token || localStorage.getItem('tg_session_token');
      if (!token) return null;

      try {
        const authHeaders = {
          'X-TG-App-Token': token,
          'X-Session-Token': token,
        };
        let data = telegramProfile;
        if (!data) {
          const res = await fetch('/api/tg/me', { headers: authHeaders });
          if (!res.ok) return res.status === 401 ? null : baseUser;
          data = await res.json();
        }
        const p = data.profile || data;
        const sub = p.subscription || {};
        const isActive = Boolean(sub.active || sub.paid_active);
        const isPaidActive = Boolean(sub.paid_active);
        const isUnlimited = Boolean(isActive && (sub.unlimited_time || !sub.expires_at));
        const channelRequired = Boolean(p.channel_required);
        const channelUrl = p.channel_url || '';
        const tgId = p.tg_id || baseUser.tgId;
        const rawUsername = p.username || (baseUser.username ? baseUser.username.replace('@', '') : '');
        const rawFirstName = p.first_name || baseUser.name || '';
        const displayUsername = rawUsername
          ? (rawUsername.startsWith('@') ? rawUsername : `@${rawUsername}`)
          : (rawFirstName ? `@${rawFirstName}` : (tgId ? `@user_${tgId}` : '@telegram'));

        let devices = baseUser.devices || [];
        if (isActive && !channelRequired) {
          try {
            const keysRes = await fetch('/api/tg/keys', {
              headers: authHeaders,
              ...(telegramMiniApp ? { signal: AbortSignal.timeout(8000) } : {}),
            });
            if (keysRes.ok) {
              const keysData = await keysRes.json();
              devices = (keysData?.happ?.devices || []).map((d) => {
                const osLower = (d.os || '').toLowerCase();
                return {
                  id: d.id,
                  name: (d.model ? `${d.os} (${d.model})` : d.os) || 'Устройство',
                  platform: osLower.includes('win') ? 'windows' : (osLower.includes('android') ? 'android' : 'phone'),
                  clientVersion: d.os_version ? `OS ${d.os_version}` : 'клиент',
                  node: d.blocked ? 'заблокировано' : 'активно',
                  lastActive: d.last_seen
                    ? new Date(d.last_seen).toLocaleString('ru-RU', {
                        day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
                      })
                    : 'недавно',
                  traffic: 'трафик активен',
                  isBlocked: Boolean(d.blocked),
                };
              });
            }
          } catch (keysErr) {
            console.warn('Failed to load tg keys/devices in sync:', keysErr);
          }
        }

        const daysLeft = isActive && sub.expires_at
          ? Math.max(0, Math.ceil((new Date(sub.expires_at) - new Date()) / 86400000))
          : (isUnlimited ? 9999 : 0);
        const expireDate = isActive && sub.expires_at
          ? new Date(sub.expires_at).toLocaleDateString('ru-RU')
          : (isUnlimited ? 'бессрочно' : null);

        const subscriptionTariff = resolveSubscriptionTariff(sub, tariffCatalog);

        return {
          ...baseUser,
          id: tgId ? `usr_tg_${tgId}` : baseUser.id,
          tgId,
          token,
          email: p.email || (baseUser.email && baseUser.email !== 'guest@deytt.space' ? baseUser.email : ''),
          username: displayUsername,
          name: rawFirstName || rawUsername || baseUser.name || 'Telegram User',
          avatar: '',
          isSubscribed: isActive,
          isPaidSubscribed: isPaidActive,
          unlimitedTime: isUnlimited,
          unlimitedDevices: subscriptionTariff.unlimitedDevices,
          plan: isActive ? subscriptionTariff.name : null,
          planCode: isActive ? subscriptionTariff.code : null,
          daysLeft,
          expireDate,
          expireDateRaw: sub.expires_at || null,
          devicesLimit: subscriptionTariff.devicesLimit,
          devicesUsed: sub.devices_used !== undefined ? sub.devices_used : (devices.length || data.devices?.happ_devices || 0),
          trafficUsed: sub.traffic_total_bytes ? `${(sub.traffic_total_bytes / (1024 * 1024 * 1024)).toFixed(1)} ГБ` : '0 ГБ',
          trafficLimit: isActive ? 'безлимит' : '—',
          channelRequired,
          channelUrl,
          subToken: channelRequired ? null : (p.sub_token || baseUser.subToken),
          devices,
        };
      } catch (e) {
        console.warn('Sync /api/tg/me error:', e);
        if (telegramProfile) throw e;
        return baseUser;
      }
    }

    if (baseUser.provider !== 'google') return null;
    const { googleIdToken, ...safeUser } = baseUser;
    try {
      const res = googleIdToken
        ? await fetch('/api/tg/web-auth', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              provider: 'google',
              email: baseUser.email,
              id_token: googleIdToken,
            }),
          })
        : baseUser.token
          ? await fetch('/api/tg/me', {
              headers: {
                'X-TG-App-Token': baseUser.token,
                'X-Session-Token': baseUser.token,
              },
            })
          : null;
      if (!res?.ok) return null;

      const data = await res.json();
      const token = data.token || baseUser.token;
      if (!token) return null;
      localStorage.setItem('tg_session_token', token);

      const profile = data.profile || data;
      const sub = profile.subscription || {};
      const isActive = Boolean(sub.active || sub.paid_active);
      const isPaidActive = Boolean(sub.paid_active);
      const isUnlimited = Boolean(isActive && (sub.unlimited_time || !sub.expires_at));
      const subscriptionTariff = resolveSubscriptionTariff(sub, tariffCatalog);
      const tgId = profile.tg_id || baseUser.tgId;
      const username = profile.username || baseUser.username || `@${baseUser.email.split('@')[0]}`;
      const name = profile.first_name || baseUser.name || username.replace(/^@/, '');

      return {
        ...safeUser,
        id: tgId ? `usr_${tgId}` : safeUser.id,
        tgId,
        token,
        username: username.startsWith('@') ? username : `@${username}`,
        name,
        isSubscribed: isActive,
        isPaidSubscribed: isPaidActive,
        unlimitedTime: isUnlimited,
        unlimitedDevices: subscriptionTariff.unlimitedDevices,
        plan: isActive ? subscriptionTariff.name : null,
        planCode: isActive ? subscriptionTariff.code : null,
        daysLeft: isActive && sub.expires_at
          ? Math.max(0, Math.ceil((new Date(sub.expires_at) - new Date()) / 86400000))
          : (isUnlimited ? 9999 : 0),
        expireDate: isActive && sub.expires_at
          ? new Date(sub.expires_at).toLocaleDateString('ru-RU')
          : (isUnlimited ? 'бессрочно' : null),
        expireDateRaw: isActive ? sub.expires_at || null : null,
        devicesLimit: subscriptionTariff.devicesLimit,
        devicesUsed: sub.devices_used || 0,
        subToken: profile.sub_token || null,
      };
    } catch (e) {
      console.warn('Backend Google session sync error:', e);
      return googleIdToken ? null : baseUser;
    }
  }, [telegramMiniApp, tariffCatalog]);

  useEffect(() => {
    if (!telegramMiniApp) return;
    const telegram = window.Telegram?.WebApp;
    if (!telegramAuth.current) {
      telegram?.ready?.();
      telegram?.expand?.();
      if (telegram?.initData && telegram.isVersionAtLeast?.('8.0') && !telegram.isFullscreen) {
        telegram.setHeaderColor?.('#050505');
        telegram.setBackgroundColor?.('#050505');
        telegram.setBottomBarColor?.('#050505');
        telegram.requestFullscreen?.();
      }
    }

    if (telegramAuth.current?.attempt !== authAttempt) {
      const authenticate = async () => {
        const initData = telegram?.initData ||
          new URLSearchParams(window.location.hash.slice(1)).get('tgWebAppData');
        if (!initData) throw new Error('open_in_telegram');

        const response = await fetch('/api/tg/auth', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ init_data: initData }),
          signal: AbortSignal.timeout(15000),
        });
        const data = await response.json();
        if (!response.ok || !data.token || !data.profile?.tg_id) {
          throw new Error(data.error || 'telegram_auth_failed');
        }
        return syncWebUser({ provider: 'telegram', token: data.token }, data);
      };
      telegramAuth.current = { attempt: authAttempt, request: authenticate() };
    }

    let active = true;
    telegramAuth.current.request.then((profile) => {
      if (active) setUser(profile);
    }).catch((error) => {
      if (active) setTelegramError(error.message);
    });
    return () => { active = false; };
  }, [authAttempt, syncWebUser, telegramMiniApp]);

  const refreshCurrentUser = useCallback(async () => {
    if (!user) return null;
    const synced = await syncWebUser(user);
    if (synced) {
      setUser(synced);
      localStorage.setItem('deytt_user', JSON.stringify(synced));
    }
    return synced;
  }, [syncWebUser, user]);

  const handleAuthSuccess = useCallback(async (userData) => {
    const synced = await syncWebUser(userData);
    if (!synced) {
      showToast('не удалось подтвердить вход');
      return;
    }
    setUser(synced);
    localStorage.setItem('deytt_user', JSON.stringify(synced));
    setAuthModalOpen(false);
    showToast(`добро пожаловать, ${synced.username || 'пользователь'}`);
    navigate('/cabinet');
  }, [navigate, syncWebUser]);

  useEffect(() => {
    // If user is loaded from localStorage, auto-sync session
    if (user) {
      syncWebUser(user).then((synced) => {
        if (synced) {
          setUser(synced);
          localStorage.setItem('deytt_user', JSON.stringify(synced));
        } else {
          setUser(null);
          localStorage.removeItem('deytt_user');
          localStorage.removeItem('tg_session_token');
        }
      });
    }
  }, []);


  useEffect(() => {
    if (telegramMiniApp) return;
    // Check URL fragment for Google OAuth response (implicit / token flow)
    const hash = window.location.hash;
    if (hash && (hash.includes('id_token=') || hash.includes('access_token='))) {
      const params = new URLSearchParams(hash.replace(/^#/, ''));
      const idToken = params.get('id_token');
      const returnedState = params.get('state');
      const expectedState = sessionStorage.getItem('deytt_google_oauth_state');
      const expectedNonce = sessionStorage.getItem('deytt_google_oauth_nonce');
      sessionStorage.removeItem('deytt_google_oauth_state');
      sessionStorage.removeItem('deytt_google_oauth_nonce');
      window.history.replaceState({}, '', window.location.pathname + window.location.search);
      if (idToken && expectedState && returnedState === expectedState) {
        const payload = parseGoogleJwt(idToken);
        if (payload && payload.email && expectedNonce && payload.nonce === expectedNonce) {
          const googleUser = {
            id: 'usr_g_' + (payload.sub ? payload.sub.slice(0, 8) : Math.random().toString(36).substring(2, 9)),
            email: payload.email,
            googleIdToken: idToken,
            username: `@${payload.email.split('@')[0]}`,
            name: payload.name || payload.email.split('@')[0],
            avatar: payload.picture || (payload.name ? payload.name.slice(0, 2).toUpperCase() : 'G'),
            provider: 'google',
            isSubscribed: false,
            isPaidSubscribed: false,
            plan: null,
            planCode: null,
            devicesLimit: 0,
            devicesUsed: 0,
            daysLeft: 0,
            expireDate: null,
            trafficUsed: '0 ГБ',
            trafficLimit: '—',
            subToken: null,
            devices: [],
          };
          if (window.opener && window.opener !== window) {
            try {
              window.opener.postMessage({ type: 'DEYTT_AUTH_SUCCESS', user: googleUser }, window.location.origin);
              window.close();
              return;
            } catch (err) {
              console.warn('postMessage to opener failed:', err);
            }
          }

          handleAuthSuccess(googleUser);
          window.history.replaceState({}, '', '/cabinet');
        }
      }
    }
  }, [handleAuthSuccess, telegramMiniApp]);

  const handleLogout = () => {
    if (telegramMiniApp) {
      window.Telegram?.WebApp?.close?.();
      setUser(null);
      setTelegramError('open_in_telegram');
      return;
    }
    setUser(null);
    localStorage.removeItem('deytt_user');
    localStorage.removeItem('tg_session_token');
    showToast('вы вышли из аккаунта');
  };

  const handleOpenCheckout = (plan) => {
    setSelectedPlanForCheckout(plan);
    setCheckoutModalOpen(true);
  };

  const handlePrimaryDownload = () => {
    if (heroPlatform === 'windows') {
      downloadConnect('msi');
    } else if (heroPlatform === 'android') {
      downloadConnect('apk');
    } else if (heroPlatform === 'ios') {
      window.open('https://t.me/deyttbot', '_blank', 'noopener,noreferrer');
    } else {
      navigate('/connect');
    }
  };

  return (
    <MotionConfig reducedMotion="user">
      <div className={`min-h-[100dvh] flex flex-col bg-[#111418] text-[#f2f4f7] font-sans selection:bg-[#38bdf8]/20 selection:text-[#f2f4f7] ${telegramMiniApp ? 'telegram-cabinet' : ''} ${route === '/cabinet' ? 'deytt-cabinet-theme cabinet-app' : ''}`}>
        {/* Soft Toast */}
        <AnimatePresence>
          {toastMessage && (
            <motion.div
              initial={{ opacity: 0, transform: 'translateY(12px)' }}
              animate={{ opacity: 1, transform: 'translateY(0px)' }}
              exit={{ opacity: 0, transform: 'translateY(8px)' }}
              transition={{ duration: 0.2, ease: EASE_OUT }}
              role="status"
              className="cabinet-toast fixed bottom-6 right-6 z-50 flex items-center gap-2.5 rounded-xl border border-[#252b33] bg-[#1a1e24] px-4 py-3 text-sm text-[#f2f4f7] shadow-[0_12px_32px_rgba(0,0,0,0.4)]"
            >
              <CheckCircle className="h-4 w-4 text-[#3fcf82] shrink-0" />
              <span>{toastMessage}</span>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Soft Top Navigation Bar */}
        {!telegramMiniApp && <header className="sticky top-0 z-40 w-full border-b border-[#252b33] bg-[#111418]/95">
          <div className="relative max-w-[1240px] mx-auto px-4 lg:px-6 h-[60px] lg:h-16 flex items-center justify-between gap-2 lg:gap-4">
            {/* Left: Brand Logo */}
            <div className="flex items-center shrink-0">
              <a
                href="/"
                onClick={(e) => {
                  e.preventDefault();
                  navigate('/');
                }}
                className="flex items-center text-[#f2f4f7] focus-visible:outline-none group"
                title="главная · deytt."
              >
                <div className="w-8 h-8 rounded-xl bg-[#1a1e24] border border-[#252b33] flex items-center justify-center p-1 group-hover:border-[#38bdf8]/40 transition-colors shadow-sm overflow-hidden">
                  <img src={logoDWhite} alt="./d" className="w-full h-full object-contain select-none" />
                </div>
                {!user && <span className="ml-2.5 text-[15px] font-medium tracking-tight lg:hidden">deytt./vpn</span>}
              </a>
            </div>

            {/* Center: Navigation aligned in the center */}
            <nav
              className="hidden lg:flex items-center gap-6 absolute left-1/2 -translate-x-1/2"
              aria-label="навигация по страницам"
            >
              {NAV_PAGES.map((item) => {
                const active = route === item.path;
                return (
                  <a
                    key={item.id}
                    href={item.path}
                    onClick={(e) => {
                      e.preventDefault();
                      navigate(item.path);
                    }}
                    className={`text-sm transition-colors duration-150 ${
                      active
                        ? 'text-[#38bdf8] font-medium'
                        : 'text-[#8b94a3] hover:text-[#f2f4f7]'
                    }`}
                  >
                    {item.label}
                  </a>
                );
              })}
            </nav>

            {/* Account and mobile navigation */}
            <div className="flex items-center gap-2 lg:gap-3 shrink-0">
              {user ? (
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => navigate('/cabinet')}
                    className={`px-4 py-2 rounded-xl text-xs font-mono flex items-center gap-2 transition-all shadow-sm active:scale-95 ${
                      route === '/cabinet'
                        ? 'bg-[#232830] text-[#38bdf8] border border-[#38bdf8]/40'
                        : 'bg-[#1a1e24] hover:bg-[#232830] text-[#f2f4f7] border border-[#252b33]'
                    }`}
                  >
                    <span className="w-1.5 h-1.5 rounded-full bg-[#3fcf82]" />
                    <span className="max-w-[24vw] lg:max-w-[120px] truncate">{user.username || 'личный кабинет'}</span>
                  </button>
                  <button
                    onClick={handleLogout}
                    className="text-xs text-[#8b94a3] hover:text-red-400 px-2 py-1 transition-colors"
                    title="выйти"
                  >
                    выйти
                  </button>
                </div>
              ) : !telegramMiniApp && (
                <button
                  onClick={() => setAuthModalOpen(true)}
                  className="max-lg:min-h-10 px-5 py-2 rounded-xl bg-[#1a1e24] hover:bg-[#232830] text-[#f2f4f7] border border-[#252b33] text-sm font-medium transition-all shadow-sm active:scale-95"
                >
                  войти
                </button>
              )}
              <button type="button" popovertarget="site-menu" aria-label="меню"
                className="lg:hidden flex items-center justify-center size-11 rounded-xl bg-[#1a1e24] border border-[#303740] text-[#f2f4f7]">
                <Menu size={21} />
              </button>
            </div>
          </div>

          <nav
            id="site-menu" popover="auto"
            className="lg:hidden fixed inset-x-3 top-[64px] bottom-auto m-0 w-auto rounded-2xl bg-[#171c22] p-2 border border-[#303740] shadow-2xl max-h-[75dvh] overflow-y-auto"
            aria-label="мобильная навигация"
          >
            {NAV_PAGES.map((item) => {
              const active = route === item.path;
              return (
                <a
                  key={item.id}
                  href={item.path}
                  onClick={(e) => {
                    e.preventDefault();
                    e.currentTarget.closest('nav').hidePopover();
                    navigate(item.path);
                  }}
                  aria-current={active ? 'page' : undefined}
                  className={`flex items-center min-h-12 px-4 rounded-xl text-base font-medium transition-colors ${
                    active
                      ? 'text-[#38bdf8] bg-[#232830] border border-[#252b33]'
                      : 'text-[#d6dbe2] hover:text-[#f2f4f7]'
                  }`}
                >
                  {item.label}
                </a>
              );
            })}
          </nav>
        </header>}

        {/* Active Page Body */}
        <main className="flex-1">
          <Suspense fallback={<div className="min-h-[60vh]" />}>
            <AnimatePresence mode="wait">
              <motion.div
                key={route}
                initial={{ opacity: 0, transform: 'translateY(6px)' }}
                animate={{ opacity: 1, transform: 'translateY(0px)' }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.18, ease: EASE_OUT }}
              >
                {route === '/' && (
                  <HomePage
                    heroPlatform={heroPlatform}
                    setHeroPlatform={setHeroPlatform}
                    onPrimaryDownload={handlePrimaryDownload}
                    onNavigate={navigate}
                    user={user}
                    onOpenAuth={() => setAuthModalOpen(true)}
                    onOpenCheckout={handleOpenCheckout}
                    plans={plans}
                  />
                )}
                {route === '/connect' && <ConnectPage onNavigate={navigate} />}
                {route === '/network' && <NetworkPage onNavigate={navigate} />}
                {route === '/tariffs' && (
                  <TariffsPage onOpenCheckout={handleOpenCheckout} onNavigate={navigate} plans={plans} />
                )}
                {route === '/faq' && <FaqPage onNavigate={navigate} />}
                {route === '/cabinet' && telegramMiniApp && !user && (
                  <section className="mx-auto max-w-md space-y-4 px-6 py-12">
                    <p role="status">
                      {!telegramError ? 'открываем кабинет…' :
                        telegramError === 'open_in_telegram' ? 'открой кабинет из бота в telegram' :
                        telegramError === 'not_registered' ? 'запусти бота, чтобы создать аккаунт' :
                        telegramError === 'blocked' ? 'доступ к аккаунту ограничен' :
                        'не удалось открыть кабинет'}
                    </p>
                    {['open_in_telegram', 'not_registered'].includes(telegramError) ? (
                      <Button asChild><a href="https://t.me/deyttbot">открыть бота</a></Button>
                    ) : telegramError === 'blocked' ? (
                      <Button asChild><a href="https://t.me/deytt_support">поддержка</a></Button>
                    ) : telegramError && (
                      <Button onClick={retryTelegram}>повторить</Button>
                    )}
                  </section>
                )}
                {route === '/cabinet' && (!telegramMiniApp || user) && (
                  <CabinetConsole
                    user={user}
                    onLogout={handleLogout}
                    onOpenCheckout={() => setCheckoutModalOpen(true)}
                    onOpenAuth={telegramMiniApp ? retryTelegram : () => setAuthModalOpen(true)}
                    onNavigate={navigate}
                    onRefreshUser={refreshCurrentUser}
                  />
                )}
              </motion.div>
            </AnimatePresence>
          </Suspense>
        </main>

        {/* Soft Footer */}
        <footer className="border-t border-[#252b33] bg-[#111418] py-10">
          <div className="max-w-[1200px] mx-auto px-4 sm:px-6 flex flex-col md:flex-row items-start md:items-center justify-between gap-6">
            <div className="space-y-1">
              <span className="font-sans font-medium text-sm text-[#f2f4f7]">deytt.space</span>
              <p className="text-xs text-[#8b94a3]">открытый исходный код · без логов подключений и ip</p>
            </div>

            <div className="grid grid-cols-2 gap-x-4 gap-y-1 max-sm:[&>a]:py-3 sm:flex sm:flex-wrap items-center sm:gap-6 text-sm sm:text-xs text-[#a2adbd] sm:text-[#8b94a3]">
              {NAV_PAGES.map((item) => (
                <a
                  key={item.id}
                  href={item.path}
                  onClick={(e) => {
                    e.preventDefault();
                    navigate(item.path);
                  }}
                  className={`hover:text-[#f2f4f7] transition-colors ${route === item.path ? 'text-[#f2f4f7] font-medium' : ''}`}
                >
                  {item.label}
                </a>
              ))}
              <a
                href="https://t.me/deyttbot"
                target="_blank"
                rel="noreferrer"
                className="hover:text-[#f2f4f7] transition-colors inline-flex items-center gap-1"
              >
                бот <ExternalLink className="w-3 h-3" strokeWidth={1.5} />
              </a>
              <a
                href="https://t.me/deytt_u"
                target="_blank"
                rel="noreferrer"
                className="hover:text-[#f2f4f7] transition-colors inline-flex items-center gap-1"
              >
                канал <ExternalLink className="w-3 h-3" strokeWidth={1.5} />
              </a>
              <a
                href="https://t.me/deytt_support"
                target="_blank"
                rel="noreferrer"
                className="hover:text-[#f2f4f7] transition-colors inline-flex items-center gap-1"
              >
                поддержка <ExternalLink className="w-3 h-3" strokeWidth={1.5} />
              </a>
            </div>

            <a href={CONNECT_RELEASES_URL} className="text-xs font-mono text-[#8b94a3] hover:text-[#f2f4f7]">
              релизы ./connect
            </a>
          </div>
        </footer>

        {!telegramMiniApp && authModalOpen && (
          <Suspense fallback={null}>
            <AuthModal isOpen={authModalOpen} onClose={() => setAuthModalOpen(false)} onSuccess={handleAuthSuccess} />
          </Suspense>
        )}
        {checkoutModalOpen && (!telegramMiniApp || Boolean(user)) && (
          <Suspense fallback={null}>
            <CheckoutModal
              isOpen={checkoutModalOpen}
              onClose={() => setCheckoutModalOpen(false)}
              plan={selectedPlanForCheckout}
              tariffCatalog={tariffCatalog}
              user={user}
              telegramMiniApp={telegramMiniApp}
              onOpenAuth={telegramMiniApp ? retryTelegram : () => setAuthModalOpen(true)}
              onPaymentSuccess={async (subDetails) => {
                if (telegramMiniApp) {
                  setCheckoutModalOpen(false);
                  const synced = await syncWebUser(user);
                  if (synced) setUser(synced);
                  else retryTelegram();
                  return;
                }
                const updated = {
                  ...(user || {}),
                  isSubscribed: true,
                  isPaidSubscribed: true,
                  plan: subDetails.planName || 'deytt./plus',
                  planCode: subDetails.planCode || 'plus',
                  daysLeft: subDetails.days || 30,
                  expireDate: subDetails.expireDate,
                  expireDateRaw: subDetails.expireDateRaw || null,
                  devicesLimit: subDetails.devices ?? 3,
                  unlimitedDevices: false,
                  devicesUsed: 0,
                  trafficLimit: 'безлимит',
                };
                setUser(updated);
                localStorage.setItem('deytt_user', JSON.stringify(updated));
                showToast(`подписка ${subDetails.planName} успешно оплачена!`);
                setCheckoutModalOpen(false);
                navigate('/cabinet');
              }}
            />
          </Suspense>
        )}
      </div>
    </MotionConfig>
  );
}
