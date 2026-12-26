import '../cabinet.css';
import StarryBackdrop from './StarryBackdrop';
import CountryFlag from './CountryFlag';
import AccountDialog from './AccountDialog';
import ConnectSignIn from './ConnectSignIn';
import LocalQrCode from './LocalQrCode';
import { openSafeExternal } from '../lib/safeUrl';
import { motion } from 'framer-motion';
import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  Shield,
  Zap,
  Key,
  Copy,
  Check,
  QrCode,
  Smartphone,
  Monitor,
  RefreshCw,
  LogOut,
  Send,
  ExternalLink,
  Sliders,
  CheckCircle,
  X,
  CreditCard,
  User,
  Radio,
  Sparkles,
  AlertTriangle,
  Lock,
  ArrowRight,
  Mail
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { downloadConnect } from '../lib/connectDownloads';

function UserAvatar({ avatar, name, username, token, className = "w-14 h-14 sm:w-16 sm:h-16 rounded-2xl" }) {
  const [failedAvatar, setFailedAvatar] = useState(null);
  const [sessionAvatar, setSessionAvatar] = useState(null);
  const avatarUrl = avatar && (avatar.startsWith('http') || avatar.includes('/')) ? avatar : null;
  const directAvatar = avatarUrl !== failedAvatar ? avatarUrl : null;
  const resolvedAvatar = directAvatar || (sessionAvatar?.token === token ? sessionAvatar?.url : null);
  const initials = (name || username || 'User').replace('@', '').trim().slice(0, 2).toUpperCase();

  useEffect(() => {
    if (!token || directAvatar) return;
    const request = new AbortController();
    fetch('/api/tg/me/avatar', {
      headers: { 'X-TG-App-Token': token },
      cache: 'no-store',
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(10000)]),
    }).then(async (response) => {
      if (!response.ok || response.status === 204 || !response.headers.get('Content-Type')?.startsWith('image/')) return;
      const reader = new FileReader();
      reader.onload = () => {
        if (!request.signal.aborted) setSessionAvatar({ token, url: reader.result });
      };
      reader.readAsDataURL(await response.blob());
    }).catch(() => {});
    return () => request.abort();
  }, [directAvatar, token]);

  return (
    <div className={`${className} bg-[var(--cab-raised)] border border-[var(--cab-line)] flex items-center justify-center text-[var(--cab-active)] font-mono text-xl font-bold  shrink-0 overflow-hidden relative`}>
      {resolvedAvatar ? (
        <img
          src={resolvedAvatar}
          alt={name || 'avatar'}
          referrerPolicy="no-referrer"
          className="w-full h-full object-cover"
          onError={() => directAvatar ? setFailedAvatar(directAvatar) : setSessionAvatar(null)}
        />
      ) : (
        <span>{avatarUrl ? initials : avatar || initials}</span>
      )}
    </div>
  );
}

function declOfNum(number, words) {
  number = Math.abs(number) % 100;
  const n1 = number % 10;
  if (number > 10 && number < 20) return words[2];
  if (n1 > 1 && n1 < 5) return words[1];
  if (n1 === 1) return words[0];
  return words[2];
}

const PROXY_GRANT_ERRORS = {
  channel_required: 'подпишитесь на канал, чтобы получить персональные прокси',
  proxy_grant_subscription_required: 'сначала активируйте подписку или получите прокси в @deyttbot',
  rate_limited: 'слишком много запросов, попробуйте через минуту',
  proxy_grant_unavailable: 'сервис выдачи прокси временно недоступен, попробуйте позже',
};

const PROXY_REGIONS = [
  [['nl', 'netherlands', 'neth', 'multi'], '🇳🇱', 'Нидерланды', 'Амстердам'],
  [['fi', 'finland', 'fin', 'fl'], '🇫🇮', 'Финляндия', 'Хельсинки'],
  [['de', 'germany', 'germ'], '🇩🇪', 'Германия', 'Франкфурт'],
  [['ru', 'russia', 'russ', 'moscow'], '🇷🇺', 'Россия', 'Москва'],
  [['it', 'italy', 'ital'], '🇮🇹', 'Италия', 'Милан'],
];

export function mapProxyKeys(keys = []) {
  return keys.map((k) => {
    const tokens = new Set(
      `${k.server_name || ''} ${(k.endpoint || '').split('.')[0]}`
        .toLowerCase()
        .split(/[^a-z0-9]+/)
        .filter(Boolean),
    );
    const match = PROXY_REGIONS.find(([aliases]) => aliases.some((alias) => tokens.has(alias)));
    const [flag, name, city] = match ? match.slice(1) : ['🌐', 'Прокси', k.endpoint || 'шлюз'];
    return {
      id: k.name || k.endpoint,
      flag,
      name,
      city,
      endpoint: `${k.endpoint}:${k.port || 2053}`,
      link: k.link,
    };
  });
}

export default function CabinetConsole({
  user,
  showPromo = true,
  onLogout,
  onOpenCheckout,
  onOpenAuth,
  onNavigate,
  onRefreshUser,
}) {
  const [activeTab, setActiveTab] = useState('overview'); // 'overview' | 'keys' | 'devices' | 'settings'
  const [copiedKey, setCopiedKey] = useState(null);
  const [qrModalKey, setQrModalKey] = useState(null);
  const [tokenReset, setTokenReset] = useState(false);
  const [keyAction, setKeyAction] = useState(null);
  const [keyActionError, setKeyActionError] = useState('');
  const [promoCodeInput, setPromoCodeInput] = useState('');
  const [promoLoading, setPromoLoading] = useState(false);
  const [promoSuccessMsg, setPromoSuccessMsg] = useState('');
  const [promoErrorMsg, setPromoErrorMsg] = useState('');
  const keysRequest = useRef(null);

  const AWG_SERVERS = [
    { id: 'NL', name: 'Нидерланды', city: 'Амстердам', flag: '🇳🇱' },
    { id: 'DE', name: 'Германия', city: 'Франкфурт', flag: '🇩🇪' },
    { id: 'FI', name: 'Финляндия', city: 'Хельсинки', flag: '🇫🇮' },
    { id: 'RU', name: 'Россия', city: 'Москва', flag: '🇷🇺' },
    { id: 'IT', name: 'Италия', city: 'Милан', flag: '🇮🇹' },
  ];


  // Dynamic sample data based on authenticated user
  const effectiveUser = user || {
    id: 'usr_guest',
    username: '@гость',
    email: '',
    plan: null,
    planCode: null,
    daysLeft: 0,
    devicesLimit: 0,
    devicesUsed: 0,
    provider: 'гость',
    isSubscribed: false,
    trafficUsed: '0 ГБ',
    subToken: null,
    devices: [],
  };

  const isSubscribed = Boolean(effectiveUser.isSubscribed && effectiveUser.plan);
  const isUnlimited = Boolean(
    isSubscribed && (
      effectiveUser.unlimitedTime ||
      effectiveUser.expireDate === 'бессрочно' ||
      !effectiveUser.expireDateRaw ||
      !effectiveUser.expireDate ||
      effectiveUser.daysLeft >= 999
    )
  );

  const [awgVersion, setAwgVersion] = useState('31'); // '31' | '15'
  const sessionToken = user && (user.token || localStorage.getItem('tg_session_token'));
  const [subscriptionToken, setSubscriptionToken] = useState(effectiveUser.channelRequired ? '' : (effectiveUser.subToken || ''));
  const [sessionExpired, setSessionExpired] = useState(false);
  const [keysChannelRequired, setKeysChannelRequired] = useState(Boolean(effectiveUser.channelRequired));
  const [keysChannelUrl, setKeysChannelUrl] = useState(effectiveUser.channelUrl || '');
  const [checkingChannel, setCheckingChannel] = useState(false);
  const [channelCheckNotice, setChannelCheckNotice] = useState('');
  const subAddUrl = subscriptionToken ? `https://getmy.deytt.space/sub/token/${subscriptionToken}/add` : '';
  const amneziaUrl = subscriptionToken ? `https://getmy.deytt.space/amnezia/token/${subscriptionToken}?version=${awgVersion}&name=deytt` : '';

  // Gmail / Google Account Linking state
  const rawEmail = (effectiveUser.email && effectiveUser.email !== 'guest@deytt.space') ? effectiveUser.email : '';
  const [userEmail, setUserEmail] = useState(rawEmail);

  useEffect(() => {
    setUserEmail(rawEmail);
  }, [rawEmail]);
  const [linkEmailInput, setLinkEmailInput] = useState('');
  const [linkEmailStep, setLinkEmailStep] = useState('idle'); // 'idle' | 'input' | 'code'
  const [linkEmailCode, setLinkEmailCode] = useState('');
  const [linkEmailLoading, setLinkEmailLoading] = useState(false);
  const [linkEmailError, setLinkEmailError] = useState('');
  const [linkEmailSuccess, setLinkEmailSuccess] = useState('');

  const handleStartLinkEmail = () => {
    setLinkEmailStep('input');
    setLinkEmailInput('');
    setLinkEmailCode('');
    setLinkEmailError('');
    setLinkEmailSuccess('');
  };

  const handleSendLinkEmailCode = async (e) => {
    if (e) e.preventDefault();
    const clean = linkEmailInput.trim().toLowerCase();
    if (!clean || !clean.includes('@') || !clean.includes('.')) {
      setLinkEmailError('укажите корректный email (например, user@gmail.com)');
      return;
    }
    setLinkEmailLoading(true);
    setLinkEmailError('');
    try {
      const res = await fetch('/api/tg/email/send-code', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-TG-App-Token': sessionToken,
          'X-Session-Token': sessionToken,
        },
        body: JSON.stringify({ email: clean, purpose: 'link' }),
      });
      if (res.ok) {
        setLinkEmailStep('code');
        setLinkEmailLoading(false);
        return;
      }
      const data = await res.json().catch(() => ({}));
      if (res.status === 409) {
        setLinkEmailError('эта почта уже привязана к другому аккаунту');
      } else {
        setLinkEmailError(data?.error || 'не удалось отправить проверочный код');
      }
    } catch {
      setLinkEmailError('ошибка соединения с сервером');
    }
    setLinkEmailLoading(false);
  };

  const handleVerifyLinkEmailCode = async (e) => {
    if (e) e.preventDefault();
    const cleanCode = linkEmailCode.trim();
    if (cleanCode.length !== 6) {
      setLinkEmailError('введите 6-значный код');
      return;
    }
    setLinkEmailLoading(true);
    setLinkEmailError('');
    try {
      const res = await fetch('/api/tg/email/verify-code', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-TG-App-Token': sessionToken,
          'X-Session-Token': sessionToken,
        },
        body: JSON.stringify({
          email: linkEmailInput.trim().toLowerCase(),
          code: cleanCode,
          purpose: 'link',
        }),
      });
      if (res.ok) {
        const savedEmail = linkEmailInput.trim().toLowerCase();
        setUserEmail(savedEmail);
        setLinkEmailStep('idle');
        setLinkEmailSuccess('почта успешно привязана к аккаунту!');
        const stored = localStorage.getItem('deytt_user');
        if (stored) {
          try {
            const parsed = JSON.parse(stored);
            parsed.email = savedEmail;
            localStorage.setItem('deytt_user', JSON.stringify(parsed));
          } catch {}
        }
        setLinkEmailLoading(false);
        return;
      }
      const data = await res.json().catch(() => ({}));
      setLinkEmailError(data?.error === 'invalid_code' ? 'неверный код подтверждения' : 'срок действия кода истёк');
    } catch {
      setLinkEmailError('ошибка подтверждения кода');
    }
    setLinkEmailLoading(false);
  };

  const handleUnlinkEmail = async () => {
    if (!window.confirm('Вы действительно хотите отвязать почту от аккаунта?')) return;
    setLinkEmailLoading(true);
    try {
      const res = await fetch('/api/tg/email/unlink', {
        method: 'POST',
        headers: {
          'X-TG-App-Token': sessionToken,
          'X-Session-Token': sessionToken,
        },
      });
      if (res.ok) {
        setUserEmail('');
        setLinkEmailSuccess('почта успешно отвязана');
        const stored = localStorage.getItem('deytt_user');
        if (stored) {
          try {
            const parsed = JSON.parse(stored);
            parsed.email = '';
            localStorage.setItem('deytt_user', JSON.stringify(parsed));
          } catch {}
        }
      }
    } catch {}
    setLinkEmailLoading(false);
  };

  const [devicesList, setDevicesList] = useState(effectiveUser.devices || []);
  const [loadingDevices, setLoadingDevices] = useState(Boolean(sessionToken));
  const linksDisabled = !subscriptionToken || Boolean(keyAction);

  const [proxyList, setProxyList] = useState([]);
  const [loadingProxies, setLoadingProxies] = useState(false);
  const [proxyError, setProxyError] = useState('');
  const [grantingProxy, setGrantingProxy] = useState(false);
  const [proxyGrantError, setProxyGrantError] = useState('');
  const [proxyChannelUrl, setProxyChannelUrl] = useState('');
  const [proxyStatusText, setProxyStatusText] = useState('');

  const fetchProxies = useCallback(async () => {
    if (!sessionToken) return;
    try {
      setLoadingProxies(true);
      setProxyError('');
      setProxyStatusText('загружаем персональные прокси');
      const res = await fetch('/api/tg/traffic', {
        headers: {
          'X-Session-Token': sessionToken,
          'X-TG-App-Token': sessionToken,
        },
      });
      if (!res.ok) {
        setProxyError('не удалось загрузить список прокси');
        setProxyList([]);
        return;
      }
      const data = await res.json();
      setProxyList(mapProxyKeys(data?.proxy?.keys || []));
      setProxyGrantError('');
    } catch (e) {
      console.warn('CabinetConsole fetchProxies error:', e);
      setProxyError('не удалось загрузить список прокси');
    } finally {
      setLoadingProxies(false);
      setProxyStatusText('');
    }
  }, [sessionToken]);

  const handleGrantProxy = useCallback(async () => {
    if (!sessionToken || grantingProxy) return;
    try {
      setGrantingProxy(true);
      setProxyGrantError('');
      setProxyChannelUrl('');
      setProxyStatusText('выпускаем персональные прокси');
      const res = await fetch('/api/tg/proxy/grant', {
        method: 'POST',
        headers: {
          'X-Session-Token': sessionToken,
          'X-TG-App-Token': sessionToken,
        },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const code = data?.detail || data?.error || 'proxy_grant_unavailable';
        if (code === 'channel_required' && data?.channel_url) {
          setProxyChannelUrl(data.channel_url);
        }
        setProxyGrantError(PROXY_GRANT_ERRORS[code] || PROXY_GRANT_ERRORS.proxy_grant_unavailable);
        return;
      }
      const mapped = mapProxyKeys(data?.proxy?.keys || []);
      if (mapped.length > 0) {
        setProxyList(mapped);
        setProxyError('');
      } else {
        await fetchProxies();
      }
    } catch (e) {
      console.warn('CabinetConsole handleGrantProxy error:', e);
      setProxyGrantError(PROXY_GRANT_ERRORS.proxy_grant_unavailable);
    } finally {
      setGrantingProxy(false);
      setProxyStatusText('');
    }
  }, [fetchProxies, grantingProxy, sessionToken]);

  useEffect(() => {
    fetchProxies();
  }, [fetchProxies]);

  const fetchDevices = useCallback(async () => {
    if (!sessionToken) {
      setLoadingDevices(false);
      return false;
    }
    keysRequest.current?.abort();
    const request = new AbortController();
    keysRequest.current = request;
    setLoadingDevices(true);
    try {
      const res = await fetch('/api/tg/keys', {
        signal: request.signal,
        cache: 'no-store',
        headers: {
          'X-Session-Token': sessionToken,
          'X-TG-App-Token': sessionToken,
        },
      });
      if (res.ok) {
        const data = await res.json();
        const happDevs = data?.happ?.devices || [];
        const mapped = happDevs.map((d) => {
          const osLower = (d.os || '').toLowerCase();
          const isWin = osLower.includes('win');
          const isAndroid = osLower.includes('android');
          const isApple = osLower.includes('ios') || osLower.includes('mac') || osLower.includes('apple');
          return {
            id: d.id,
            name: (d.model ? `${d.os} (${d.model})` : d.os) || 'Устройство Happ',
            platform: isWin ? 'windows' : (isAndroid ? 'android' : (isApple ? 'apple' : 'phone')),
            clientVersion: d.os_version ? `OS ${d.os_version}` : 'клиент Happ',
            node: d.blocked ? 'заблокировано' : 'активно',
            lastActive: d.last_seen
              ? new Date(d.last_seen).toLocaleString('ru-RU', {
                  day: 'numeric',
                  month: 'short',
                  hour: '2-digit',
                  minute: '2-digit',
                })
              : 'недавно',
            traffic: d.blocked ? 'отключено' : 'трафик активен',
            isBlocked: Boolean(d.blocked),
          };
        });

        if (request.signal.aborted) return false;
        const token = data.happ?.available
          ? data.happ.sub_url?.match(/\/sub\/token\/([\w-]+)(?:[/?#]|$)/)?.[1] || effectiveUser.subToken || ''
          : (effectiveUser.subToken || '');
        setDevicesList(mapped);
        setSubscriptionToken(token);
        setSessionExpired(false);
        setKeysChannelRequired(false);
        setChannelCheckNotice('');
        return Boolean(token);
      } else if (res.status === 403) {
        const data = await res.json().catch(() => ({}));
        if (!request.signal.aborted && data?.error === 'channel_required') {
          setKeysChannelRequired(true);
          setKeysChannelUrl(data.channel_url || effectiveUser.channelUrl || '');
          setSubscriptionToken('');
          return false;
        }
      } else if (res.status === 401) {
        if (!request.signal.aborted) {
          setSessionExpired(true);
        }
      }
    } catch (e) {
      if (!request.signal.aborted) console.warn('CabinetConsole fetchDevices error:', e);
    } finally {
      if (keysRequest.current === request) {
        keysRequest.current = null;
        setLoadingDevices(false);
      }
    }
    if (!request.signal.aborted && effectiveUser.subToken && !effectiveUser.channelRequired && !keysChannelRequired) {
      setSubscriptionToken((current) => current || effectiveUser.subToken);
    }
    return false;
  }, [sessionToken, effectiveUser.subToken, effectiveUser.channelRequired, effectiveUser.channelUrl, keysChannelRequired]);

  useEffect(() => {
    setKeysChannelRequired(Boolean(effectiveUser.channelRequired));
    setKeysChannelUrl(effectiveUser.channelUrl || '');
    if (effectiveUser.channelRequired) {
      setSubscriptionToken('');
    } else if (effectiveUser.subToken) {
      setSubscriptionToken(effectiveUser.subToken);
    }
  }, [effectiveUser.channelRequired, effectiveUser.channelUrl, effectiveUser.subToken]);

  const handleCheckChannel = useCallback(async () => {
    if (checkingChannel) return;
    setCheckingChannel(true);
    setChannelCheckNotice('');
    try {
      const refreshed = await onRefreshUser?.();
      if (refreshed?.channelRequired) {
        setKeysChannelRequired(true);
        setKeysChannelUrl(refreshed.channelUrl || keysChannelUrl || effectiveUser.channelUrl || '');
        setSubscriptionToken('');
        setChannelCheckNotice('подписка пока не найдена, подпишитесь на канал и попробуйте ещё раз');
        return;
      }
      const hasToken = await fetchDevices();
      if (!hasToken && !refreshed?.isSubscribed) {
        setChannelCheckNotice('подписка пока не найдена, подпишитесь на канал и попробуйте ещё раз');
      } else if (hasToken) {
        setKeysChannelRequired(false);
        setChannelCheckNotice('');
      }
    } finally {
      setCheckingChannel(false);
    }
  }, [checkingChannel, effectiveUser.channelUrl, fetchDevices, keysChannelUrl, onRefreshUser]);

  useEffect(() => {
    if (effectiveUser.subToken && !effectiveUser.channelRequired) {
      setSubscriptionToken(effectiveUser.subToken);
    }
    if (effectiveUser.devices?.length && devicesList.length === 0) {
      setDevicesList(effectiveUser.devices);
    }
    const refresh = () => {
      if (!keysRequest.current) void fetchDevices();
    };
    refresh();
    window.addEventListener('focus', refresh);
    return () => {
      window.removeEventListener('focus', refresh);
      keysRequest.current?.abort();
      keysRequest.current = null;
    };
  }, [fetchDevices, effectiveUser.subToken, effectiveUser.channelRequired, effectiveUser.devices]);

  const handleCopy = async (text, keyId) => {
    if (!text) return;
    try {
      if (navigator?.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        throw new Error('no clipboard API');
      }
    } catch {
      try {
        const textarea = document.createElement('textarea');
        textarea.value = text;
        textarea.style.position = 'fixed';
        textarea.style.opacity = '0';
        document.body.appendChild(textarea);
        textarea.select();
        document.execCommand('copy');
        document.body.removeChild(textarea);
      } catch (err) {
        console.warn('Copy failed:', err);
      }
    }
    setCopiedKey(keyId);
    setTimeout(() => setCopiedKey(null), 2000);
  };

  const updateHapp = async (action, deviceId) => {
    if (!sessionToken || keyAction) return;
    const reset = action === 'reset';
    const path = reset ? '/api/tg/keys/reset' : `/api/tg/happ/devices/${action}`;
    setKeyAction(action);
    setKeyActionError('');
    setTokenReset(false);
    let succeeded = false;
    try {
      const res = await fetch(path, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-TG-App-Token': sessionToken,
          'X-Session-Token': sessionToken,
        },
        body: JSON.stringify(reset ? { scope: 'happ' } : { device_id: deviceId }),
      });
      succeeded = res.ok && (await res.json()).ok === true;
    } catch {
      // The request may have reached the server even if the response was lost.
    }
    if (reset) {
      setQrModalKey(null);
      setCopiedKey(null);
    }
    const hasToken = await fetchDevices();
    setKeyAction(null);
    if (!succeeded || !hasToken) {
      setKeyActionError(reset ? 'не удалось перевыпустить или загрузить ссылку' : 'не удалось обновить доступ устройства');
    } else if (reset) {
      setTokenReset(true);
    }
  };

  const handleRedeemPromo = async (e) => {
    if (e) e.preventDefault();
    const raw = promoCodeInput.trim().toUpperCase();
    if (!raw) return;
    if (!sessionToken) {
      setPromoErrorMsg('Войдите в аккаунт для активации промокода');
      return;
    }
    setPromoLoading(true);
    setPromoErrorMsg('');
    setPromoSuccessMsg('');

    try {
      const res = await fetch('/api/tg/promo', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-TG-App-Token': sessionToken,
          'X-Session-Token': sessionToken,
        },
        body: JSON.stringify({ code: raw }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.ok) {
        let msg = 'Промокод успешно активирован!';
        if (data.result === 'promo_applied_discount') {
          msg = 'Скидка на покупки успешно активирована! Она автоматически применится при следующем оформлении подписки.';
        } else if (data.result === 'promo_applied_trial_discount') {
          msg = 'Пробный период и скидка успешно активированы!';
        } else if (data.result === 'promo_applied_tariff') {
          msg = 'Тариф успешно начислен на ваш аккаунт!';
        } else if (data.result === 'promo_applied_months' || data.result === 'promo_applied_days') {
          msg = 'Срок подписки успешно продлен!';
        } else if (data.result === 'promo_applied_unlimited') {
          msg = 'Безлимитная подписка успешно активирована!';
        }
        setPromoSuccessMsg(msg);
        setPromoCodeInput('');
        setTimeout(() => {
          window.location.reload();
        }, 1200);
      } else {
        const errKey = data.error || '';
        let errText = 'Не удалось активировать промокод';
        if (errKey === 'promo_already_used') {
          errText = 'Вы уже активировали этот промокод ранее';
        } else if (errKey === 'promo_exhausted') {
          errText = 'Лимит активаций этого промокода исчерпан';
        } else if (errKey === 'promo_rate_limited') {
          errText = 'Слишком много попыток ввода. Подождите 15 минут';
        } else if (errKey === 'promo_invalid') {
          errText = 'Промокод не существует, истёк или не активен';
        }
        setPromoErrorMsg(errText);
      }
    } catch {
      setPromoErrorMsg('Ошибка соединения с сервером');
    } finally {
      setPromoLoading(false);
    }
  };

  // If user is not logged in, show elegant login prompt
  if (!user) {
    return (
      <div className="max-w-xl mx-auto px-6 py-24 text-center space-y-6">
        <div className="w-14 h-14 rounded-2xl bg-[var(--cab-surface)] border border-[var(--cab-line)] flex items-center justify-center text-[var(--cab-active)] mx-auto ">
          <Lock className="w-6 h-6" />
        </div>
        <div className="space-y-2">
          <h2 className="text-2xl font-medium tracking-tight text-[var(--cab-text)] lowercase">
            личный кабинет deytt./console
          </h2>
          <p className="text-sm text-[var(--cab-muted)] leading-relaxed max-w-md mx-auto">
            войдите в свой аккаунт или зарегистрируйтесь, чтобы получить персональные ключи доступа, управлять подпиской и активными устройствами.
          </p>
        </div>
        <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
          <Button size="xl" onClick={onOpenAuth} className="gap-2">
            <User className="w-4 h-4" />
            <span>войти или создать аккаунт</span>
          </Button>
          <Button variant="outline" size="xl" onClick={() => onNavigate('/')}>
            на главную
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="cabinet-console">
      <aside className="cabinet-sidebar">
        <a className="cabinet-wordmark" href="/cabinet" onClick={(event) => { event.preventDefault(); onNavigate('/cabinet'); }}>deytt./vpn</a>
      {/* 3. Section Navigation Tabs */}
      <nav aria-label="разделы кабинета" className="cabinet-nav">
        {[
          { id: 'overview', Icon: Key, label: 'подключение и ключи' },
          { id: 'devices', Icon: Monitor, label: `устройства (${Math.max(devicesList.length, effectiveUser.devicesUsed || 0, effectiveUser.devices?.length || 0)})` },
          { id: 'downloads', Icon: Smartphone, label: 'приложения' },
          ...(showPromo ? [{ id: 'promos', Icon: Sparkles, label: 'промокод' }] : []),
          { id: 'settings', Icon: Sliders, label: 'безопасность и токен' },
        ].map((tab) => (
          <button
            key={tab.id}
            onClick={(event) => {
              setActiveTab(tab.id);
              event.currentTarget.scrollIntoView({ block: 'nearest', inline: 'nearest' });
            }}
            aria-pressed={activeTab === tab.id}
            className="cabinet-nav-item"
          >
            {activeTab === tab.id && (
              <motion.span className="cabinet-nav-selected" layoutId="cabinet-navigation" transition={{ duration: 0.18, ease: [0.23, 1, 0.32, 1] }} />
            )}
            <tab.Icon aria-hidden="true" size={18} strokeWidth={1.5} />
            <span>{tab.label}</span>
          </button>
        ))}
      </nav>


        <div className="cabinet-identity">
          <UserAvatar avatar={effectiveUser.provider === 'google' ? effectiveUser.avatar : ''} name={effectiveUser.name} username={effectiveUser.username} token={sessionToken} className="h-10 w-10 rounded-full" />
          <div className="min-w-0">
            <p className="truncate font-semibold">{effectiveUser.name || effectiveUser.username}</p>
            <p className="truncate text-sm text-[var(--cab-muted)]">{rawEmail || effectiveUser.username}</p>
          </div>
          {onLogout && <Button variant="ghost" size="icon" onClick={onLogout} aria-label="выйти"><LogOut size={18} /></Button>}
        </div>
      </aside>
      <div className="cabinet-content">
        <header className="cabinet-page-heading">
          <h1>{{
            overview: 'подключение',
            devices: 'устройства',
            downloads: 'приложения',
            promos: 'промокод',
            settings: 'аккаунт',
          }[activeTab]}</h1>
          <a href="https://t.me/deytt_support" target="_blank" rel="noreferrer" className="cabinet-support"><Send size={16} strokeWidth={1.5} /> поддержка</a>
        </header>
        {activeTab === 'overview' && (
          <>
            <section className={'cabinet-subscription' + (isSubscribed && effectiveUser.planCode === 'ultra' ? ' cabinet-ultra' : '')} aria-label="твоя подписка">
              {isSubscribed && effectiveUser.planCode === 'ultra' && <StarryBackdrop />}
              <div className="cabinet-subscription-info">
                <span className="cabinet-status"><span data-active={isSubscribed} />{isSubscribed ? 'подписка активна' : 'подписка не активна'}</span>
                <h2>{isSubscribed ? effectiveUser.plan : 'твой доступ к сети'}</h2>
                <p>{isSubscribed
                  ? (isUnlimited ? 'бессрочно' : 'до ' + (effectiveUser.expireDate || '—'))
                  : 'выбери тариф для подключения'}</p>
              </div>
              <div className="cabinet-subscription-action">
                {isSubscribed && !isUnlimited && <p className="cabinet-time"><strong>{effectiveUser.daysLeft}</strong> {declOfNum(effectiveUser.daysLeft, ['день', 'дня', 'дней'])}</p>}
                <Button size="lg" onClick={onOpenCheckout}><CreditCard size={18} strokeWidth={1.5} />{isUnlimited ? 'тарифы' : isSubscribed ? 'продлить подписку' : 'выбрать тариф'}</Button>
              </div>
            </section>
      <div className="cabinet-metrics">
        {/* Metric 3: Devices */}
        {(() => {
          const isUnlimitedDevices = Boolean(
            effectiveUser.unlimitedDevices === true || (isSubscribed && effectiveUser.devicesLimit === null)
          );
          const usedSlots = devicesList.filter((device) => !device.isBlocked).length;
          const limitSlots = isUnlimitedDevices
            ? null
            : Number.isInteger(effectiveUser.devicesLimit) ? effectiveUser.devicesLimit : (isSubscribed ? 1 : 0);
          const freeSlots = limitSlots === null ? null : Math.max(0, limitSlots - usedSlots);

          return (
            <div className="p-5 rounded-2xl bg-[var(--cab-surface)] border border-[var(--cab-line)] space-y-3">
              <div className="flex items-center justify-between text-xs">
                <span className="text-[var(--cab-muted)]">слоты устройств</span>
                <span className="text-[11px] font-mono text-[var(--cab-active)]">
                  {isSubscribed
                    ? (isUnlimitedDevices ? 'безлимит' : `лимит: ${limitSlots}`)
                    : 'лимит: 0'}
                </span>
              </div>
              <div>
                <div className="text-2xl font-semibold text-[var(--cab-text)] tracking-tight tabular-nums">
                  {isSubscribed
                    ? (isUnlimitedDevices
                        ? `${usedSlots} ${declOfNum(usedSlots, ['устройство', 'устройства', 'устройств'])}`
                        : `${usedSlots} / ${limitSlots}`)
                    : '0 устройств'}
                </div>
                <div className="text-xs text-[var(--cab-muted)] mt-1 font-mono">
                  {isSubscribed
                    ? (isUnlimitedDevices
                        ? 'без ограничений по слотам'
                        : (limitSlots === 0
                            ? 'тариф не включает vpn-устройства'
                            : freeSlots === 0
                            ? 'все слоты заняты'
                            : `свободно ${freeSlots} ${declOfNum(freeSlots, ['слот', 'слота', 'слотов'])}`))
                    : 'доступно после оплаты'}
                </div>
              </div>
            </div>
          );
        })()}

        {/* Metric 4: Traffic */}
        <div className="p-5 rounded-2xl bg-[var(--cab-surface)] border border-[var(--cab-line)] space-y-3">
          <div className="flex items-center justify-between text-xs">
            <span className="text-[var(--cab-muted)]">трафик за месяц</span>
            <span className="text-[11px] font-mono text-[var(--cab-muted)]">
              {isSubscribed ? (effectiveUser.trafficLimit || 'безлимит') : '—'}
            </span>
          </div>
          <div>
            <div className="text-2xl font-semibold text-[var(--cab-text)] tracking-tight tabular-nums">
              {isSubscribed ? (effectiveUser.trafficUsed || '0 ГБ') : '0 ГБ'}
            </div>
            <div className="text-xs text-[var(--cab-muted)] mt-1 font-mono">
              {isSubscribed ? 'канал 1 гбит/с uplink' : 'трафик не расходовался'}
            </div>
          </div>
        </div>
      </div>

          </>
        )}
      {/* Tab 1: Keys & Protocols */}
      {activeTab === 'overview' && (
        <div className="space-y-6">
          {(keysChannelRequired || effectiveUser.channelRequired) ? (
            <div className="p-8 sm:p-12 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] text-center space-y-4">
              <div className="w-14 h-14 mx-auto rounded-2xl bg-[var(--cab-raised)] border border-[var(--cab-line)] flex items-center justify-center text-[var(--cab-active)]">
                <Send className="w-6 h-6" />
              </div>
              <div className="space-y-1.5 max-w-md mx-auto">
                <h3 className="text-base sm:text-lg font-medium text-[var(--cab-text)]">
                  подпишитесь на канал
                </h3>
                <p className="text-xs sm:text-sm text-[var(--cab-muted)] leading-relaxed">
                  чтобы получить пробный доступ и ссылки подключения, подпишитесь на наш telegram-канал и нажмите проверить подписку.
                </p>
              </div>
              <div className="pt-2 flex flex-wrap items-center justify-center gap-3">
                {(keysChannelUrl || effectiveUser.channelUrl) && (
                  <Button
                    type="button"
                    onClick={() => openSafeExternal(keysChannelUrl || effectiveUser.channelUrl)}
                    className="px-6 py-2.5 rounded-2xl bg-[var(--cab-active)] hover:bg-[var(--cab-active)]/90 text-[var(--cab-base)] text-xs font-semibold transition-colors gap-1.5"
                  >
                    <span>подписаться на канал</span>
                    <ExternalLink className="w-3.5 h-3.5" />
                  </Button>
                )}
                <Button
                  type="button"
                  variant="outline"
                  disabled={checkingChannel}
                  onClick={handleCheckChannel}
                  className="px-5 py-2.5 rounded-2xl text-xs font-medium gap-1.5"
                >
                  {checkingChannel && <RefreshCw className="w-3.5 h-3.5 motion-safe:animate-spin" />}
                  <span>проверить подписку</span>
                </Button>
              </div>
              {channelCheckNotice && (
                <p role="status" className="text-xs text-[var(--cab-muted)]">
                  {channelCheckNotice}
                </p>
              )}
            </div>
          ) : !isSubscribed ? (
            <div className="p-8 sm:p-12 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] text-center space-y-4 ">
              <div className="w-14 h-14 mx-auto rounded-2xl bg-[var(--cab-raised)] border border-[var(--cab-line)] flex items-center justify-center text-[var(--cab-muted)]">
                <Lock className="w-6 h-6 text-[var(--cab-muted)]" />
              </div>
              <div className="space-y-1.5 max-w-md mx-auto">
                <h3 className="text-base sm:text-lg font-medium text-[var(--cab-text)]">
                  ключи и протоколы не активированы
                </h3>
                <p className="text-xs sm:text-sm text-[var(--cab-muted)] leading-relaxed">
                  на вашем аккаунте пока нет активной подписки. оформите тариф, чтобы получить персональную ссылку подписки (happ / sing-box / v2rayn), ключи vless reality, hysteria 2 и конфигурации amneziawg.
                </p>
              </div>
              <div className="pt-2 flex flex-wrap items-center justify-center gap-3">
                <Button
                  onClick={onOpenCheckout}
                  className="px-6 py-2.5 rounded-2xl bg-[var(--cab-active)] hover:bg-[var(--cab-active)]/90 text-[var(--cab-base)] text-xs font-semibold  transition-colors"
                >
                  <span>выбрать тариф</span>
                  <ArrowRight className="w-3.5 h-3.5 ml-1.5" />
                </Button>
                {showPromo && (
                  <button
                    type="button"
                    onClick={() => setActiveTab('promos')}
                    className="px-5 py-2.5 rounded-2xl bg-[var(--cab-raised)] hover:bg-[var(--cab-hover)] border border-[var(--cab-line)] text-[var(--cab-text)] text-xs font-medium transition-colors"
                  >
                    ввести промокод
                  </button>
                )}
              </div>
            </div>
          ) : (
            <>
              {/* Universal Subscription Box (Happ / Sing-box / v2rayN) */}
              <div className="p-6 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)]  flex flex-col md:flex-row md:items-center justify-between gap-4">
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-mono text-[var(--cab-active)]">главное подключение</span>

                  </div>
                  <h3 className="text-lg font-medium text-[var(--cab-text)]">
                    ссылка подключения
                  </h3>
                  <p className="text-xs text-[var(--cab-muted)]">
                    добавь подписку в happ, sing-box или v2rayn. список серверов обновляется автоматически.
                  </p>
                  {linksDisabled && (
                    <p role="status" className="text-xs text-[var(--cab-muted)] flex items-center gap-1.5 flex-wrap">
                      {sessionExpired ? (
                        <>
                          <span className="text-[var(--cab-error)]">сессия устарела.</span>
                          <button
                            type="button"
                            onClick={onOpenAuth}
                            className="text-[var(--cab-active)] underline hover:text-[var(--cab-active)]/80 cursor-pointer"
                          >
                            войти снова
                          </button>
                        </>
                      ) : (
                        <span>{loadingDevices || keyAction ? 'обновляем ссылку подписки…' : 'ссылка недоступна. обновите кабинет и попробуйте снова.'}</span>
                      )}
                    </p>
                  )}
                </div>

                <div className="flex max-w-full flex-wrap items-center gap-2.5 self-start md:self-auto">
                  <Button
                    size="sm"
                    disabled={linksDisabled}
                    onClick={() => openSafeExternal(subAddUrl)}
                    className="gap-2 text-xs bg-[var(--cab-active)] text-[var(--cab-base)] hover:bg-[var(--cab-active)]/90 font-semibold px-4 py-2"
                  >
                    <ExternalLink className="w-3.5 h-3.5" />
                    <span>добавить подписку</span>
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={linksDisabled}
                    onClick={() => handleCopy(subAddUrl, 'sub_add_url')}
                    className="gap-1.5 text-xs"
                    title="скопировать ссылку"
                  >
                    {copiedKey === 'sub_add_url' ? <Check className="w-3.5 h-3.5 text-[var(--cab-good)]" /> : <Copy className="w-3.5 h-3.5" />}
                    <span>{copiedKey === 'sub_add_url' ? 'скопировано' : 'скопировать'}</span>
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={linksDisabled}
                    onClick={() => setQrModalKey({ title: 'универсальная подписка', text: subAddUrl })}
                    className="gap-1.5 text-xs"
                    title="показать qr-код"
                  >
                    <QrCode className="w-3.5 h-3.5" />
                    <span>qr-код</span>
                  </Button>
                </div>
              </div>

              {/* Dedicated Row: AmneziaWG and Telegram MTProto */}
              <div className="cabinet-protocols grid grid-cols-1 lg:grid-cols-2 gap-6">
                {/* AmneziaWG */}
                <div className="p-6 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] space-y-5 ">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-mono text-[var(--cab-active)]">конфигурации</span>
                        <Badge variant="cyan" className="font-mono text-[11px] py-0 px-2">amneziawg</Badge>
                      </div>
                      <h4 className="text-base font-medium text-[var(--cab-text)] mt-1">
                        amneziawg
                      </h4>
                      <p className="text-xs text-[var(--cab-muted)] mt-0.5">
                        защита от блокировок по сигнатурам. импорт конфигураций в один клик.
                      </p>
                    </div>

                    {/* Version Selector Tabs (3.1 vs 1.5) */}
                    <div className="flex items-center bg-[var(--cab-base)] p-1 rounded-xl border border-[var(--cab-line)] shrink-0 self-start sm:self-auto">
                      <button
                        onClick={() => setAwgVersion('31')}
                        className={`px-3 py-1 text-xs font-mono rounded-lg transition-colors ${
                          awgVersion === '31'
                            ? 'bg-[var(--cab-raised)] text-[var(--cab-active)] font-semibold border border-[var(--cab-line)]'
                            : 'text-[var(--cab-muted)] hover:text-[var(--cab-text)]'
                        }`}
                      >
                        amnezia 3.1
                      </button>
                      <button
                        onClick={() => setAwgVersion('15')}
                        className={`px-3 py-1 text-xs font-mono rounded-lg transition-colors ${
                          awgVersion === '15'
                            ? 'bg-[var(--cab-raised)] text-[var(--cab-active)] font-semibold border border-[var(--cab-line)]'
                            : 'text-[var(--cab-muted)] hover:text-[var(--cab-text)]'
                        }`}
                      >
                        amnezia 1.5 (keenetic)
                      </button>
                    </div>
                  </div>

                  {/* Primary Launcher for Selected Generation */}
                  <div className="p-4 rounded-2xl bg-[var(--cab-base)] border border-[var(--cab-line)] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="space-y-0.5">
                      <div className="text-xs font-medium text-[var(--cab-text)]">
                        добавить конфигурацию {awgVersion === '31' ? 'amneziawg 3.1' : 'amneziawg 1.5'}
                      </div>
                      <div className="text-[11px] text-[var(--cab-muted)]">
                        {awgVersion === '31'
                          ? 'все серверы в одном профиле для amnezia v3.1+ и deytt./connect'
                          : 'универсальный профиль для роутеров keenetic, openwrt и amnezia v1.5'}
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0">
                      <Button
                        size="sm"
                        disabled={linksDisabled}
                        onClick={() => openSafeExternal(amneziaUrl)}
                        className="gap-2 text-xs bg-[var(--cab-raised)] hover:bg-[var(--cab-hover)] text-[var(--cab-active)] border border-[var(--cab-line)]"
                      >
                        <ExternalLink className="w-3.5 h-3.5" />
                        <span>добавить в amnezia</span>
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={linksDisabled}
                        onClick={() => handleCopy(amneziaUrl, `awg_all_${awgVersion}`)}
                        className="text-xs"
                      >
                        {copiedKey === `awg_all_${awgVersion}` ? <Check className="w-3.5 h-3.5 text-[var(--cab-good)]" /> : <Copy className="w-3.5 h-3.5" />}
                      </Button>
                    </div>
                  </div>

                  {/* Individual Server Links (NL, DE, FI, RU, IT) */}
                  <div className="space-y-2">
                    <div className="text-xs font-mono text-[var(--cab-muted)] lowercase">
                      серверы по отдельности ({awgVersion === '31' ? 'v3.1' : 'v1.5'})
                    </div>
                    <div className="cabinet-server-list grid grid-cols-1 gap-2.5">
                      {AWG_SERVERS.map((srv) => {
                        const serverOpenUrl = `https://getmy.deytt.space/amnezia/token/${subscriptionToken}/open?version=${awgVersion}&server_id=${srv.id}`;
                        return (
                          <div
                            key={srv.id}
                            className="p-3 rounded-xl bg-[var(--cab-base)] border border-[var(--cab-line)] flex items-center justify-between gap-2 hover:border-[var(--cab-active)]/30 transition-colors"
                          >
                            <div className="flex items-center gap-2 min-w-0">
                              <CountryFlag flag={srv.flag} />
                              <div className="min-w-0">
                                <div className="text-xs font-medium text-[var(--cab-text)] truncate">{srv.name}</div>
                                <div className="text-[11px] text-[var(--cab-muted)] font-mono truncate">{srv.city}</div>
                              </div>
                            </div>
                            <Button
                              variant="ghost"
                              size="sm"
                              disabled={linksDisabled}
                              onClick={() => openSafeExternal(serverOpenUrl)}
                              className="h-7 px-2 text-[11px] text-[var(--cab-active)] hover:text-[var(--cab-active)] hover:bg-[var(--cab-raised)] shrink-0"
                            >
                              <span>открыть</span>
                              <ExternalLink className="w-3 h-3 ml-1" />
                            </Button>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </div>

                {/* Telegram MTProto Proxy (Multi-server fleet) */}
                <div className="p-6 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] space-y-5  flex flex-col justify-between">
                  <div className="space-y-5">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-mono text-[var(--cab-active)]">встроенный mtproto</span>

                        </div>
                        <h4 className="text-base font-medium text-[var(--cab-text)] mt-1">
                          telegram прокси
                        </h4>
                        <p className="text-xs text-[var(--cab-muted)] mt-0.5">
                          мгновенная зашифрованная связь в telegram с секретом ee. выберите нужный сервер для подключения.
                        </p>
                      </div>
                    </div>

                    {/* Individual MTProto Servers List */}
                    <div className="space-y-2">
                      <p className="sr-only" role="status">{proxyStatusText}</p>
                      <div className="text-xs font-mono text-[var(--cab-muted)] lowercase">
                        доступные прокси-серверы ({proxyList.length})
                      </div>
                      <div
                        className="cabinet-server-list grid grid-cols-1 gap-2.5"
                        aria-busy={loadingProxies || grantingProxy ? 'true' : undefined}
                      >
                        {loadingProxies && proxyList.length === 0 ? (
                          <div className="space-y-2.5" inert="true" aria-hidden="true">
                            {[0, 1, 2].map((item) => (
                              <div
                                key={item}
                                className="p-3 rounded-xl bg-[var(--cab-base)] border border-[var(--cab-line)] flex items-center justify-between gap-2 motion-safe:animate-pulse"
                              >
                                <div className="space-y-1.5 min-w-0 flex-1">
                                  <div className="h-3.5 w-24 rounded bg-[var(--cab-line)]" />
                                  <div className="h-3 w-40 rounded bg-[var(--cab-line)]" />
                                </div>
                                <div className="h-7 w-16 rounded bg-[var(--cab-line)]" />
                              </div>
                            ))}
                          </div>
                        ) : proxyList.length > 0 ? (
                          proxyList.map((prx) => (
                            <div
                              key={prx.id}
                              className="p-3 rounded-xl bg-[var(--cab-base)] border border-[var(--cab-line)] flex items-center justify-between gap-2 hover:border-[var(--cab-active)]/30 transition-colors"
                            >
                              <div className="flex items-center gap-2 min-w-0">
                                <CountryFlag flag={prx.flag} />
                                <div className="min-w-0">
                                  <div className="text-xs font-medium text-[var(--cab-text)] truncate">{prx.name}</div>
                                  <div className="text-[11px] text-[var(--cab-muted)] font-mono truncate">{prx.city} · {prx.endpoint}</div>
                                </div>
                              </div>
                              <div className="flex items-center gap-1 shrink-0">
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => openSafeExternal(prx.link, ['https:', 'tg:'])}
                                  className="h-7 px-2 text-[11px] text-[var(--cab-active)] hover:text-[var(--cab-active)] hover:bg-[var(--cab-raised)]"
                                  title="подключить в telegram"
                                >
                                  <span>в tg</span>
                                  <Send className="w-3 h-3 ml-1" />
                                </Button>
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => handleCopy(prx.link, prx.id)}
                                  className="h-7 w-7 p-0 text-[var(--cab-muted)] hover:text-[var(--cab-text)] hover:bg-[var(--cab-raised)]"
                                  aria-label={`скопировать ссылку для ${prx.name}`}
                                  title="скопировать ссылку"
                                >
                                  {copiedKey === prx.id ? <Check className="w-3 h-3 text-[var(--cab-good)]" /> : <Copy className="w-3 h-3" />}
                                </Button>
                              </div>
                            </div>
                          ))
                        ) : proxyError ? (
                          <div role="alert" className="p-4 rounded-xl bg-[var(--cab-base)] border border-[var(--cab-line)] flex items-center justify-between gap-3">
                            <span className="text-xs text-[var(--cab-muted)]">{proxyError}</span>
                            <Button type="button" size="sm" variant="outline" onClick={fetchProxies}>
                              повторить
                            </Button>
                          </div>
                        ) : isSubscribed && sessionToken ? (
                          <div className="p-4 rounded-xl bg-[var(--cab-base)] border border-[var(--cab-line)] space-y-3">
                            <p className="text-xs text-[var(--cab-muted)] leading-relaxed">
                              персональные mtproto-ключи выпускаются отдельно для каждого аккаунта и включают до 32 параллельных подключений на узел.
                            </p>
                            <div className="flex flex-wrap items-center gap-2">
                              <Button
                                type="button"
                                size="sm"
                                onClick={handleGrantProxy}
                                disabled={grantingProxy}
                                className="gap-1.5"
                              >
                                {grantingProxy ? (
                                  <RefreshCw className="w-3.5 h-3.5 motion-safe:animate-spin" />
                                ) : (
                                  <Send className="w-3.5 h-3.5" />
                                )}
                                <span>{grantingProxy ? 'выпускаем прокси...' : 'получить персональные прокси'}</span>
                              </Button>
                              {proxyChannelUrl && (
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                  onClick={() => openSafeExternal(proxyChannelUrl)}
                                >
                                  <span>подписаться на канал</span>
                                  <ExternalLink className="w-3 h-3 ml-1" />
                                </Button>
                              )}
                            </div>
                            {proxyGrantError && (
                              <p role="alert" className="text-xs text-red-400">
                                {proxyGrantError}
                              </p>
                            )}
                          </div>
                        ) : (
                          <div className="p-4 rounded-xl bg-[var(--cab-base)] border border-[var(--cab-line)] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                            <span className="text-xs text-[var(--cab-muted)]">
                              персональные mtproto-ключи доступны при активной подписке или отдельном тарифе в @deyttbot.
                            </span>
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() => window.open('https://t.me/deyttbot', '_blank', 'noopener,noreferrer')}
                              className="shrink-0"
                            >
                              <span>открыть @deyttbot</span>
                              <ExternalLink className="w-3 h-3 ml-1" />
                            </Button>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* Tab 2: Devices Management */}
      {activeTab === 'devices' && (
        <div className="space-y-6">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <h3 className="text-lg font-medium text-[var(--cab-text)]">подключённые устройства</h3>
              <p className="text-xs text-[var(--cab-muted)]">
                устройства Happ. после восстановления доступа обновите подписку в приложении.
              </p>
            </div>
            {devicesList.length > 0 && (
              <Button
                variant="outline"
                size="sm"
                disabled={Boolean(keyAction)}
                onClick={() => updateHapp('reset')}
                className="text-xs text-red-400 border-red-500/20 hover:bg-red-500/10 self-start sm:self-auto"
              >
                {keyAction === 'reset' ? 'сбрасываем…' : 'сбросить устройства и ссылку'}
              </Button>
            )}
          </div>

          {keyActionError && <p role="alert" className="text-xs text-red-300">{keyActionError}</p>}
          {tokenReset && <p role="status" className="text-xs text-[var(--cab-good)]">ссылка перевыпущена. добавьте подписку заново.</p>}

          {loadingDevices && devicesList.length === 0 ? (
            <div className="p-8 sm:p-12 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] text-center space-y-3 ">
              <RefreshCw className="w-6 h-6 text-[var(--cab-active)] animate-spin mx-auto" />
              <p className="text-xs text-[var(--cab-muted)]">загрузка списка устройств...</p>
            </div>
          ) : devicesList.length === 0 ? (
            <div className="p-8 sm:p-12 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] text-center space-y-4 ">
              <div className="w-14 h-14 mx-auto rounded-2xl bg-[var(--cab-raised)] border border-[var(--cab-line)] flex items-center justify-center text-[var(--cab-muted)]">
                <Smartphone className="w-6 h-6 text-[var(--cab-muted)]" />
              </div>
              <div className="space-y-1 max-w-sm mx-auto">
                <h3 className="text-base font-medium text-[var(--cab-text)]">активных устройств нет</h3>
                <p className="text-xs text-[var(--cab-muted)] leading-relaxed">
                  {isSubscribed
                    ? 'устройства появятся здесь при первом подключении через клиент ./connect или сканировании qr-кода.'
                    : 'подключение устройств станет доступно после активации подписки.'}
                </p>
              </div>
              {!isSubscribed && (
                <div className="pt-2">
                  <Button onClick={onOpenCheckout} variant="outline" className="text-xs border-[var(--cab-line)] text-[var(--cab-active)]">
                    оформить доступ
                  </Button>
                </div>
              )}
            </div>
          ) : (
            <div className="divide-y divide-[var(--cab-line)] border border-[var(--cab-line)] rounded-3xl bg-[var(--cab-surface)] overflow-hidden">
              {devicesList.map((dev) => (
                <div key={dev.id} className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="flex items-center gap-4">
                    <div className="w-10 h-10 rounded-xl bg-[var(--cab-raised)] border border-[var(--cab-line)] flex items-center justify-center text-[var(--cab-muted)] shrink-0">
                      {dev.platform === 'windows' ? <Monitor className="w-5 h-5" /> : <Smartphone className="w-5 h-5" />}
                    </div>
                    <div className="space-y-0.5">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-medium text-[var(--cab-text)]">{dev.name}</span>
                        {dev.isCurrent && (
                          <span className="text-[11px] font-mono text-[var(--cab-good)] bg-[var(--cab-good)]/10 px-2 py-0.5 rounded-full border border-[var(--cab-good)]/20">
                            текущее
                          </span>
                        )}
                      </div>
                      <div className="text-xs text-[var(--cab-muted)] font-mono">
                        <span>{dev.clientVersion}</span> · <span>{dev.node}</span>
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center justify-between sm:justify-end gap-6 text-xs font-mono">
                    <div className="text-right">
                      <div className="text-[var(--cab-good)]">{dev.lastActive}</div>
                      <div className="text-[var(--cab-muted)]">{dev.traffic}</div>
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={Boolean(keyAction)}
                      onClick={() => updateHapp(dev.isBlocked ? 'restore' : 'revoke', dev.id)}
                      className={dev.isBlocked
                        ? 'text-xs text-[var(--cab-active)] hover:text-[var(--cab-active)] hover:bg-[var(--cab-raised)] h-8 px-2.5'
                        : 'text-xs text-red-400 hover:text-red-300 hover:bg-red-500/10 h-8 px-2.5'}
                    >
                      {dev.isBlocked ? 'восстановить доступ' : 'отключить'}
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Tab 3: Downloads */}
      {activeTab === 'downloads' && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {sessionToken && <ConnectSignIn key={sessionToken} token={sessionToken} />}
          <div className="p-6 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] space-y-4">
            <div className="flex items-center gap-3">
              <Monitor className="w-5 h-5 text-[var(--cab-active)]" />
              <h4 className="text-base font-medium text-[var(--cab-text)]">deytt./connect для windows</h4>
            </div>
            <p className="text-xs text-[var(--cab-muted)] leading-relaxed">
              установщик msi с webgl-атласом маршрутов, службой автоматического обновления и раздельным туннелированием.
            </p>
            <div className="flex flex-wrap gap-2.5 pt-2">
              <Button
                size="sm"
                onClick={() => downloadConnect('msi')}
              >
                скачать installer (.msi)
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => downloadConnect('zip')}
              >
                portable zip
              </Button>
            </div>
          </div>

          <div className="p-6 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] space-y-4">
            <div className="flex items-center gap-3">
              <Smartphone className="w-5 h-5 text-[var(--cab-good)]" />
              <h4 className="text-base font-medium text-[var(--cab-text)]">deytt./connect для android</h4>
            </div>
            <p className="text-xs text-[var(--cab-muted)] leading-relaxed">
              нативный universal apk с ядром openflux и поддержкой amneziawg. низкое потребление батареи и ram &lt; 45 мб.
            </p>
            <div className="flex flex-wrap gap-2.5 pt-2">
              <Button
                size="sm"
                onClick={() => downloadConnect('apk')}
              >
                скачать universal apk
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => onNavigate('/connect')}
              >
                страница загрузок
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Tab: Promo Codes */}
      {activeTab === 'promos' && (
        <div className="space-y-6 max-w-2xl">
          <div className="p-6 sm:p-8 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] space-y-6 ">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <span className="text-xs font-mono text-[var(--cab-active)]">бонусы и скидки</span>
                <Badge variant="cyan" className="font-mono text-[11px] py-0 px-2">промо</Badge>
              </div>
              <h3 className="text-lg font-medium text-[var(--cab-text)]">активация промокода</h3>
              <p className="text-xs text-[var(--cab-muted)] leading-relaxed">
                введите промокод на скидку, бесплатный период или продление тарифа. скидочные промокоды привязываются к вашему аккаунту и автоматически применяются при следующем оформлении подписки.
              </p>
            </div>

            <form onSubmit={handleRedeemPromo} className="space-y-4">
              <div className="space-y-2">
                <label className="text-[11px] font-mono text-[var(--cab-muted)]  block">
                  код промокода
                </label>
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    placeholder="введите промокод"
                    value={promoCodeInput}
                    onChange={(e) => {
                      setPromoCodeInput(e.target.value);
                      if (promoErrorMsg) setPromoErrorMsg('');
                      if (promoSuccessMsg) setPromoSuccessMsg('');
                    }}
                    maxLength={32}
                    className="w-full h-11 px-4 rounded-xl bg-[var(--cab-raised)] border border-[var(--cab-line)] text-sm font-mono text-[var(--cab-text)] placeholder-[var(--cab-muted)]/60 focus:outline-none focus:border-[var(--cab-active)]/60 transition-colors uppercase"
                    disabled={promoLoading}
                  />
                  <Button
                    type="submit"
                    disabled={!promoCodeInput.trim() || promoLoading}
                    className="h-11 px-6 rounded-xl bg-[var(--cab-active)] hover:bg-[var(--cab-active)]/90 text-[var(--cab-base)] text-xs font-semibold  transition-colors shrink-0"
                  >
                    {promoLoading ? (
                      <RefreshCw className="w-4 h-4 animate-spin" />
                    ) : (
                      'применить'
                    )}
                  </Button>
                </div>
              </div>

              {promoSuccessMsg && (
                <div className="p-3.5 rounded-xl bg-[var(--cab-good-surface)] border border-[var(--cab-good)]/40 text-xs font-mono text-[var(--cab-good)] flex items-center gap-2">
                  <Check className="w-4 h-4 shrink-0" />
                  <span>{promoSuccessMsg}</span>
                </div>
              )}

              {promoErrorMsg && (
                <div className="p-3.5 rounded-xl bg-[var(--cab-error-surface)] border border-red-500/40 text-xs font-mono text-red-400 flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 shrink-0" />
                  <span>{promoErrorMsg}</span>
                </div>
              )}
            </form>
          </div>
        </div>
      )}

      {/* Tab 4: Security & Settings */}
      {activeTab === 'settings' && (
        <div className="space-y-6 max-w-2xl">
          {/* Card 1: Gmail / Google Account Linking (Top of Settings) */}
          <div className="p-6 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <Mail className="w-5 h-5 text-[var(--cab-active)]" />
                <div>
                  <h4 className="text-base font-medium text-[var(--cab-text)]">привязка google / gmail</h4>
                  <p className="text-xs text-[var(--cab-muted)]">
                    {userEmail
                      ? `к аккаунту привязана почта: ${userEmail}`
                      : 'привяжите почту google для быстрого входа на сайте без telegram'}
                  </p>
                </div>
              </div>
              {userEmail && (
                <Badge variant="outline" className="text-xs text-[var(--cab-good)] border-[var(--cab-good)]/30">
                  привязана
                </Badge>
              )}
            </div>

            {linkEmailSuccess && (
              <div role="status" className="p-3 rounded-xl bg-[var(--cab-good)]/10 border border-[var(--cab-good)]/20 text-xs text-[var(--cab-good)] flex items-center gap-2">
                <CheckCircle className="w-4 h-4 shrink-0" />
                <span>{linkEmailSuccess}</span>
              </div>
            )}
            {linkEmailError && (
              <p role="alert" className="text-xs text-red-400 p-2.5 rounded-xl bg-red-500/10 border border-red-500/20">
                {linkEmailError}
              </p>
            )}

            {userEmail ? (
              <div className="flex flex-wrap items-center gap-3 pt-1">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={linkEmailLoading}
                  onClick={handleStartLinkEmail}
                  className="text-xs text-[var(--cab-active)] border-[var(--cab-line)] hover:bg-[var(--cab-raised)]"
                >
                  изменить почту
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={linkEmailLoading}
                  onClick={handleUnlinkEmail}
                  className="text-xs text-red-400 border-red-500/20 hover:bg-red-500/10"
                >
                  отвязать почту
                </Button>
              </div>
            ) : linkEmailStep === 'idle' ? (
              <div className="pt-1">
                <Button
                  variant="default"
                  size="sm"
                  onClick={handleStartLinkEmail}
                  className="text-xs bg-[var(--cab-active)] text-[var(--cab-base)] hover:bg-[var(--cab-active)]/90 font-medium"
                >
                  привязать google / gmail
                </Button>
              </div>
            ) : linkEmailStep === 'input' ? (
              <form onSubmit={handleSendLinkEmailCode} className="space-y-3 pt-1">
                <input
                  type="email"
                  value={linkEmailInput}
                  onChange={(e) => setLinkEmailInput(e.target.value)}
                  placeholder="yourname@gmail.com"
                  required
                  className="w-full h-10 px-3.5 rounded-xl border border-[var(--cab-line)] bg-[var(--cab-surface)] text-xs text-[var(--cab-text)] font-mono focus:outline-none focus:border-[var(--cab-active)]"
                />
                <div className="flex items-center gap-2">
                  <Button
                    type="submit"
                    size="sm"
                    disabled={linkEmailLoading}
                    className="text-xs bg-[var(--cab-active)] text-[var(--cab-base)] hover:bg-[var(--cab-active)]/90"
                  >
                    {linkEmailLoading ? 'отправка…' : 'отправить код подтверждения'}
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setLinkEmailStep('idle')}
                    className="text-xs text-[var(--cab-muted)] hover:text-[var(--cab-text)]"
                  >
                    отмена
                  </Button>
                </div>
              </form>
            ) : (
              <form onSubmit={handleVerifyLinkEmailCode} className="space-y-3 pt-1">
                <p className="text-xs text-[var(--cab-muted)]">
                  код отправлен на <strong className="text-[var(--cab-text)] font-mono">{linkEmailInput}</strong>:
                </p>
                <input
                  type="text"
                  inputMode="numeric"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  value={linkEmailCode}
                  onChange={(e) => setLinkEmailCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                  placeholder="••••••"
                  className="w-48 h-10 px-3 rounded-xl border border-[var(--cab-line)] bg-[var(--cab-surface)] text-center font-mono text-base font-bold tracking-[0.4em] text-[var(--cab-text)] focus:outline-none focus:border-[var(--cab-active)]"
                />
                <div className="flex items-center gap-2">
                  <Button
                    type="submit"
                    size="sm"
                    disabled={linkEmailLoading || linkEmailCode.length !== 6}
                    className="text-xs bg-[var(--cab-active)] text-[var(--cab-base)] hover:bg-[var(--cab-active)]/90"
                  >
                    {linkEmailLoading ? 'проверка…' : 'подтвердить и привязать'}
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setLinkEmailStep('input')}
                    className="text-xs text-[var(--cab-muted)] hover:text-[var(--cab-text)]"
                  >
                    назад
                  </Button>
                </div>
              </form>
            )}
          </div>

          {!isSubscribed ? (
            <div className="p-8 sm:p-10 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] text-center space-y-3">
              <Shield className="w-8 h-8 text-[var(--cab-muted)] mx-auto" />
              <h4 className="text-base font-medium text-[var(--cab-text)]">Токен подписки не сгенерирован</h4>
              <p className="text-xs text-[var(--cab-muted)] max-w-md mx-auto">
                Персональный токен шифрования и ротации ключей будет создан автоматически сразу после активации подписки.
              </p>
              <div className="pt-2">
                <Button onClick={onOpenCheckout} variant="outline" className="text-xs border-[var(--cab-line)] text-[var(--cab-active)]">
                  выбрать тариф
                </Button>
              </div>
            </div>
          ) : (
            <div className="p-6 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] space-y-4">
              <div className="flex items-center gap-3">
                <Shield className="w-5 h-5 text-[var(--cab-active)]" />
                <div>
                  <h4 className="text-base font-medium text-[var(--cab-text)]">перевыпуск токена подписки</h4>
                  <p className="text-xs text-[var(--cab-muted)]">
                    перевыпуск отключит старую ссылку и сбросит устройства Happ и ./connect. обновите подписку на своих устройствах.
                  </p>
                </div>
              </div>

              {tokenReset && (
                <div role="status" className="p-3 rounded-xl bg-[var(--cab-good)]/10 border border-[var(--cab-good)]/20 text-xs text-[var(--cab-good)] flex items-center gap-2">
                  <CheckCircle className="w-4 h-4 shrink-0" />
                  <span>новый токен сгенерирован и активен</span>
                </div>
              )}
              {keyActionError && <p role="alert" className="text-xs text-red-300">{keyActionError}</p>}

              <Button
                variant="outline"
                size="sm"
                disabled={Boolean(keyAction)}
                onClick={() => updateHapp('reset')}
                className="text-xs text-amber-400 border-amber-500/20 hover:bg-amber-500/10 gap-2"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                {keyAction === 'reset' ? 'перевыпускаем…' : 'сгенерировать новый токен'}
              </Button>
            </div>
          )}

          <div className="p-6 rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] space-y-4">
            <div className="flex items-center gap-3">
              <Send className="w-5 h-5 text-[var(--cab-active)]" />
              <div>
                <h4 className="text-base font-medium text-[var(--cab-text)]">уведомления в telegram</h4>
                <p className="text-xs text-[var(--cab-muted)]">
                  подключите @deyttbot для получения уведомлений об окончании подписки и новых серверах.
                </p>
              </div>
            </div>

            <Button
              variant="outline"
              size="sm"
              onClick={() => openSafeExternal('https://t.me/deyttbot')}
              className="gap-2 text-xs"
            >
              <ExternalLink className="w-3.5 h-3.5" />
              открыть @deyttbot
            </Button>
          </div>
        </div>
      )}

      {/* QR Code Modal Dialog */}
      {qrModalKey && (
        <AccountDialog onClose={() => setQrModalKey(null)} label={qrModalKey.title} className="cabinet-qr-dialog">
          <div
            className="cabinet-dialog-surface w-full max-w-sm rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] p-6 text-center space-y-5  relative"

          >
            <button
              onClick={() => setQrModalKey(null)}
              aria-label="закрыть qr-код"
              className="absolute top-4 right-4 text-[var(--cab-muted)] hover:text-[var(--cab-text)] p-1 rounded-lg"
            >
              <X className="w-4 h-4" />
            </button>

            <div className="space-y-1">
              <span className="text-xs font-mono text-[var(--cab-active)]">быстрый импорт</span>
              <h4 className="text-base font-medium text-[var(--cab-text)]">{qrModalKey.title}</h4>
              <p className="text-xs text-[var(--cab-muted)]">
                отсканируйте камерой телефона в приложении Happ, sing-box или v2rayN
              </p>
            </div>

            {/* Local QR Code (never sends secrets to third-party services) */}
            <div className="p-4 rounded-2xl bg-white mx-auto inline-block ">
              <LocalQrCode
                value={qrModalKey.text}
                size={180}
                alt="QR Code"
                className="w-44 h-44 block"
              />
            </div>

            <Button
              size="sm"
              onClick={() => handleCopy(qrModalKey.text, 'qr_modal_copy')}
              className="w-full text-xs gap-2"
            >
              {copiedKey === 'qr_modal_copy' ? <Check className="w-3.5 h-3.5 text-[var(--cab-good)]" /> : <Copy className="w-3.5 h-3.5" />}
              <span>{copiedKey === 'qr_modal_copy' ? 'скопировано' : 'скопировать ссылку'}</span>
            </Button>
          </div>
        </AccountDialog>
      )}
      </div>
    </div>
  );
}
