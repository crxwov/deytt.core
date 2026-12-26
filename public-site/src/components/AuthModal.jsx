import AccountDialog from './AccountDialog';
import { isSafeUrl } from '../lib/safeUrl';
import React, { useState, useEffect, useRef } from 'react';
import { Send, Check, X, Loader2, ArrowRight, Mail, Sparkles, ExternalLink, ShieldCheck } from 'lucide-react';
import { Input } from '@/components/ui/input';
import { resolveSubscriptionTariff } from '../lib/tariffs';

export const DEFAULT_GOOGLE_CLIENT_ID = '799707382121-str4acstbsgufo7q2vh7bh7mm3fj0hmb.apps.googleusercontent.com';
export const TELEGRAM_BOT_ID = '8721662102';
export const TELEGRAM_BOT_USERNAME = 'deyttbot';

let telegramWidgetPromise = null;
function loadTelegramWidget() {
  if (window.Telegram?.Login?.auth) return Promise.resolve(window.Telegram);
  if (!telegramWidgetPromise) {
    telegramWidgetPromise = new Promise((resolve) => {
      const script = document.createElement('script');
      script.src = 'https://telegram.org/js/telegram-widget.js?22';
      script.async = true;
      script.onload = () => resolve(window.Telegram || null);
      script.onerror = () => {
        telegramWidgetPromise = null;
        resolve(null);
      };
      document.head.appendChild(script);
    });
  }
  return telegramWidgetPromise;
}

export default function AuthModal({
  isOpen,
  onClose,
  onSuccess,
}) {
  const [activeTab, setActiveTab] = useState('login'); // 'login' | 'register'
  const [errorMsg, setErrorMsg] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [loadingProvider, setLoadingProvider] = useState(null);

  // Email auth state
  const [email, setEmail] = useState('');
  const [emailStep, setEmailStep] = useState('input'); // 'input' | 'code'
  const [emailCode, setEmailCode] = useState('');
  const [emailCooldown, setEmailCooldown] = useState(0);
  const emailCodeInputRef = useRef(null);
  const cooldownTimerRef = useRef(null);

  // Bot fallback pairing state
  const [showBotFallback, setShowBotFallback] = useState(false);
  const [tgBotUrl, setTgBotUrl] = useState('');
  const [tgPolling, setTgPolling] = useState(false);
  const tgPollIntervalRef = useRef(null);
  const tgWidgetRef = useRef(null);

  // Google client ID (pinned from build config, never overridden by localStorage)
  const [googleClientId] = useState(() => {
    return import.meta.env.VITE_GOOGLE_CLIENT_ID || DEFAULT_GOOGLE_CLIENT_ID;
  });

  // Cleanup on unmount or close
  useEffect(() => {
    if (!isOpen) {
      if (tgPollIntervalRef.current) clearInterval(tgPollIntervalRef.current);
      if (cooldownTimerRef.current) clearInterval(cooldownTimerRef.current);
      setTgPolling(false);
    }
    return () => {
      if (tgPollIntervalRef.current) clearInterval(tgPollIntervalRef.current);
      if (cooldownTimerRef.current) clearInterval(cooldownTimerRef.current);
    };
  }, [isOpen]);

  // Reset state upon opening
  useEffect(() => {
    if (isOpen) {
      setErrorMsg('');
      setIsLoading(false);
      setLoadingProvider(null);
      setEmail('');
      setEmailStep('input');
      setEmailCode('');
      setEmailCooldown(0);
      setShowBotFallback(false);
      setTgBotUrl('');
      setTgPolling(false);
    }
  }, [isOpen]);

  // Countdown timer for email code
  useEffect(() => {
    if (emailCooldown > 0) {
      cooldownTimerRef.current = setInterval(() => {
        setEmailCooldown((prev) => {
          if (prev <= 1) {
            clearInterval(cooldownTimerRef.current);
            return 0;
          }
          return prev - 1;
        });
      }, 1000);
    }
    return () => {
      if (cooldownTimerRef.current) clearInterval(cooldownTimerRef.current);
    };
  }, [emailCooldown]);

  // Global callback for Telegram Login
  useEffect(() => {
    if (!isOpen) return;
    loadTelegramWidget();

    window.onTelegramAuth = (tgData) => {
      if (tgData) {
        handleRealTelegramUser(tgData);
      }
    };

    const handleGooglePopupMessage = async (event) => {
      if (event.origin !== window.location.origin) return;
      const user = event.data?.type === 'DEYTT_AUTH_SUCCESS' ? event.data.user : null;
      if (user?.provider !== 'google' || typeof user.googleIdToken !== 'string' || typeof user.email !== 'string') return;

      setErrorMsg('');
      try {
        await onSuccess(user);
      } catch {
        setErrorMsg('не удалось подтвердить вход. попробуйте ещё раз.');
      } finally {
        setIsLoading(false);
        setLoadingProvider(null);
      }
    };
    window.addEventListener('message', handleGooglePopupMessage);

    return () => {
      delete window.onTelegramAuth;
      window.removeEventListener('message', handleGooglePopupMessage);
    };
  }, [isOpen, onSuccess]);

  if (!isOpen) return null;

  // 1. Official Telegram OAuth Flow
  const handleTelegramAuth = () => {
    setErrorMsg('');
    setIsLoading(true);
    setLoadingProvider('telegram');

    if (window.Telegram?.Login?.auth) {
      window.Telegram.Login.auth(
        { bot_id: TELEGRAM_BOT_ID, request_access: 'write', lang: 'ru' },
        (tgUser) => {
          setIsLoading(false);
          setLoadingProvider(null);
          if (tgUser) {
            handleRealTelegramUser(tgUser);
          }
        }
      );
    } else {
      const origin = window.location.origin;
      const url = `https://oauth.telegram.org/auth?bot_id=${TELEGRAM_BOT_ID}&origin=${encodeURIComponent(origin)}&request_access=write&lang=ru&return_to=${encodeURIComponent(window.location.href)}`;
      const width = 550;
      const height = 480;
      const left = Math.max(0, Math.round(window.screenX + (window.outerWidth - width) / 2));
      const top = Math.max(0, Math.round(window.screenY + (window.outerHeight - height) / 2));

      try {
        const popup = window.open(
          url,
          'telegram_oauth',
          `width=${width},height=${height},left=${left},top=${top},status=0,location=0,menubar=0,toolbar=0,resizable=yes,scrollbars=yes`
        );
        if (!popup || popup.closed || typeof popup.closed === 'undefined') {
          window.location.href = url;
        }
      } catch {
        window.location.href = url;
      }

      setIsLoading(false);
      setLoadingProvider(null);
    }
  };

  const handleRealTelegramUser = async (tgData) => {
    setIsLoading(true);
    setLoadingProvider('telegram');
    try {
      const res = await fetch('/api/tg/widget-auth', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(tgData),
      });

      if (res.ok) {
        const data = await res.json();
        const token = data?.token || '';
        if (token) localStorage.setItem('tg_session_token', token);
        const sub = data?.profile?.subscription;
        const isActive = Boolean(sub?.active || sub?.paid_active);
        const subscriptionTariff = resolveSubscriptionTariff(sub || {});

        const tgUser = {
          id: `usr_tg_${tgData.id}`,
          tgId: tgData.id,
          token,
          email: data?.profile?.email || '',
          username: tgData.username ? `@${tgData.username}` : (tgData.first_name ? `@${tgData.first_name}` : `@user_${tgData.id}`),
          name: [tgData.first_name, tgData.last_name].filter(Boolean).join(' ') || tgData.username || 'telegram user',
          avatar: tgData.photo_url || '',
          provider: 'telegram',
          isSubscribed: isActive,
          isPaidSubscribed: Boolean(sub?.paid_active),
          plan: isActive ? subscriptionTariff.name : null,
          planCode: isActive ? subscriptionTariff.code : null,
          daysLeft: isActive && sub.expires_at ? Math.max(0, Math.ceil((new Date(sub.expires_at) - new Date()) / 86400000)) : 0,
          expireDate: isActive && sub.expires_at ? new Date(sub.expires_at).toLocaleDateString('ru-RU') : null,
          expireDateRaw: isActive ? sub.expires_at || null : null,
          unlimitedDevices: subscriptionTariff.unlimitedDevices,
          devicesLimit: subscriptionTariff.devicesLimit,
          devicesUsed: sub?.devices_used || 0,
          trafficUsed: sub?.traffic_total_bytes ? `${(sub.traffic_total_bytes / (1024 * 1024 * 1024)).toFixed(1)} гб` : '0 гб',
          trafficLimit: isActive ? 'безлимит' : '—',
          subToken: data?.profile?.sub_token || null,
          devices: [],
        };
        setIsLoading(false);
        setLoadingProvider(null);
        onSuccess(tgUser);
        return;
      }
    } catch (e) {
      console.warn('Backend tg verification error:', e);
    }

    setIsLoading(false);
    setLoadingProvider(null);
    setErrorMsg('не удалось подтвердить вход через telegram. попробуйте ещё раз.');
  };

  // Bot 1-click fallback pairing
  const handleStartBotFallback = async () => {
    setShowBotFallback(true);
    setIsLoading(true);
    setLoadingProvider('tg_bot');
    if (tgPollIntervalRef.current) clearInterval(tgPollIntervalRef.current);

    try {
      const res = await fetch('/api/tg/mobile/pair/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: null }),
      });
      if (res.ok) {
        const data = await res.json();
        setTgBotUrl(isSafeUrl(data.bot_url, ['https:', 'tg:']) ? data.bot_url : 'https://t.me/deyttbot');
        setIsLoading(false);
        setLoadingProvider(null);
        setTgPolling(true);

        tgPollIntervalRef.current = setInterval(async () => {
          try {
            const checkRes = await fetch(`/api/tg/mobile/pair/check?challenge=${encodeURIComponent(data.challenge)}`);
            if (checkRes.ok) {
              const checkData = await checkRes.json();
              if (checkData.authenticated && checkData.token) {
                clearInterval(tgPollIntervalRef.current);
                setTgPolling(false);
                localStorage.setItem('tg_session_token', checkData.token);
                onSuccess(checkData.user || {
                  id: `usr_tg_${checkData.tg_id}`,
                  tgId: checkData.tg_id,
                  token: checkData.token,
                  username: checkData.username ? `@${checkData.username}` : '@user',
                  name: checkData.first_name || checkData.username || 'telegram user',
                  provider: 'telegram',
                });
              } else if (checkData.expired) {
                clearInterval(tgPollIntervalRef.current);
                setTgPolling(false);
                setErrorMsg('сессия истекла, нажмите обновить');
              }
            }
          } catch (e) {
            console.warn('Telegram poll check error:', e);
          }
        }, 1500);
        return;
      }
    } catch (e) {
      console.warn('Pair start error:', e);
      setErrorMsg('ошибка соединения с сервером');
    }
    setIsLoading(false);
    setLoadingProvider(null);
  };

  // 2. Google OAuth 2.0
  const handleGoogleAuth = () => {
    setErrorMsg('');
    setIsLoading(true);
    setLoadingProvider('google');

    const redirectUri = window.location.origin;
    const randomHex = (bytes = 16) => {
      const buf = new Uint8Array(bytes);
      window.crypto.getRandomValues(buf);
      return Array.from(buf, (b) => b.toString(16).padStart(2, '0')).join('');
    };
    const nonce = randomHex(16);
    const state = randomHex(16);
    sessionStorage.setItem('deytt_google_oauth_nonce', nonce);
    sessionStorage.setItem('deytt_google_oauth_state', state);
    const params = new URLSearchParams({
      client_id: googleClientId,
      redirect_uri: redirectUri,
      response_type: 'id_token',
      scope: 'openid email profile',
      access_type: 'offline',
      prompt: 'select_account',
      nonce,
      state,
    });

    const googleAuthUrl = `https://accounts.google.com/o/oauth2/v2/auth?${params.toString()}`;
    window.location.assign(googleAuthUrl);
  };

  // 3. Email Code Verification Flow
  const handleSendEmailCode = async (e) => {
    if (e) e.preventDefault();
    const cleanEmail = email.trim().toLowerCase();
    if (!cleanEmail || !cleanEmail.includes('@') || !cleanEmail.includes('.')) {
      setErrorMsg('укажите корректный адрес почты (например, name@gmail.com)');
      return;
    }

    setErrorMsg('');
    setIsLoading(true);
    setLoadingProvider('email_send');

    try {
      const res = await fetch('/api/tg/email/send-code', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cleanEmail, purpose: activeTab }),
      });

      if (res.ok) {
        setEmailStep('code');
        setEmailCooldown(30);
        setIsLoading(false);
        setLoadingProvider(null);
        setTimeout(() => emailCodeInputRef.current?.focus(), 60);
        return;
      }

      const data = await res.json().catch(() => ({}));
      if (res.status === 404) {
        setErrorMsg('аккаунт с такой почтой не найден. войдите через telegram или продолжите с google.');
      } else if (res.status === 429) {
        setErrorMsg('слишком много попыток. подождите минуту перед повторным запросом.');
      } else {
        setErrorMsg(data?.error || 'не удалось отправить код. проверьте адрес почты.');
      }
    } catch (err) {
      console.warn('Send email code error:', err);
      setErrorMsg('ошибка соединения с сервером');
    }
    setIsLoading(false);
    setLoadingProvider(null);
  };

  const handleVerifyEmailCode = async (codeToVerify) => {
    const cleanCode = (codeToVerify || emailCode).trim();
    if (cleanCode.length !== 6) return;

    setErrorMsg('');
    setIsLoading(true);
    setLoadingProvider('email_verify');

    try {
      const res = await fetch('/api/tg/email/verify-code', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          email: email.trim().toLowerCase(),
          code: cleanCode,
          purpose: activeTab,
        }),
      });

      if (res.ok) {
        const data = await res.json();
        const p = data.profile || data;
        const sub = p.subscription || {};
        const isActive = Boolean(sub.active || sub.paid_active);
        const subscriptionTariff = resolveSubscriptionTariff(sub);
        const token = data.token;
        if (token) localStorage.setItem('tg_session_token', token);

        const emailUser = {
          id: p.tg_id ? `usr_tg_${p.tg_id}` : `usr_email_${Math.random().toString(36).substring(2, 9)}`,
          tgId: p.tg_id,
          token,
          email: email.trim().toLowerCase(),
          username: p.username ? `@${p.username}` : `@${email.split('@')[0]}`,
          name: p.first_name || p.username || email.split('@')[0],
          avatar: '',
          provider: 'email',
          isSubscribed: isActive,
          isPaidSubscribed: Boolean(sub.paid_active),
          unlimitedTime: Boolean(isActive && (sub.unlimited_time || !sub.expires_at)),
          plan: isActive ? subscriptionTariff.name : null,
          planCode: isActive ? subscriptionTariff.code : null,
          daysLeft: isActive && sub.expires_at ? Math.max(0, Math.ceil((new Date(sub.expires_at) - new Date()) / 86400000)) : 0,
          expireDate: isActive && sub.expires_at ? new Date(sub.expires_at).toLocaleDateString('ru-RU') : null,
          expireDateRaw: isActive ? sub.expires_at || null : null,
          unlimitedDevices: subscriptionTariff.unlimitedDevices,
          devicesLimit: subscriptionTariff.devicesLimit,
          devicesUsed: sub.devices_used || 0,
          trafficUsed: sub.traffic_total_bytes ? `${(sub.traffic_total_bytes / (1024 * 1024 * 1024)).toFixed(1)} гб` : '0 гб',
          trafficLimit: isActive ? 'безлимит' : '—',
          subToken: p.sub_token || null,
          devices: [],
        };

        setIsLoading(false);
        setLoadingProvider(null);
        onSuccess(emailUser);
        return;
      }

      const errData = await res.json().catch(() => ({}));
      if (errData?.error === 'code_expired') {
        setErrorMsg('срок действия кода истёк. запросите новый код.');
      } else if (errData?.error === 'too_many_attempts') {
        setErrorMsg('слишком много неверных попыток. запросите код заново.');
      } else {
        setErrorMsg('неверный 6-значный код подтверждения.');
      }
    } catch (err) {
      console.warn('Verify email code error:', err);
      setErrorMsg('ошибка подтверждения кода');
    }
    setIsLoading(false);
    setLoadingProvider(null);
  };

  const handleEmailCodeChange = (val) => {
    const digits = val.replace(/\D/g, '').slice(0, 6);
    setEmailCode(digits);
    if (digits.length === 6) {
      handleVerifyEmailCode(digits);
    }
  };

  return (
    <AccountDialog onClose={onClose} label="вход в кабинет" className="cabinet-auth-dialog">
      <div
        className="cabinet-dialog-surface w-full max-w-[420px] rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] p-6 sm:p-7  relative text-[var(--cab-text)] font-sans"

      >
        {/* Close button */}
        <button
          onClick={onClose}
          className="absolute top-5 right-5 p-2 rounded-xl text-[var(--cab-muted)] hover:text-[var(--cab-text)] hover:bg-[var(--cab-raised)] transition-colors"
          aria-label="закрыть"
        >
          <X className="w-4 h-4" />
        </button>

        {/* Modal header */}
        <div className="space-y-1.5 text-left">
          <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-mono bg-[var(--cab-raised)] border border-[var(--cab-line)] text-[var(--cab-active)]">
            <span className="w-1.5 h-1.5 rounded-full bg-[var(--cab-active)]" />
            deytt./auth
          </div>
          <h3 className="text-xl font-medium tracking-tight text-[var(--cab-text)] lowercase">
            личный кабинет
          </h3>
          <p className="text-xs text-[var(--cab-muted)] leading-relaxed">
            доступ к управлению подпиской, ключам wireguard/vless и сессиям
          </p>
        </div>

        {/* Segmented switcher: вход / регистрация */}
        <div className="mt-5 p-1 rounded-2xl bg-[var(--cab-base)] border border-[var(--cab-hover)] grid grid-cols-2 gap-1">
          <button
            type="button"
            onClick={() => {
              setActiveTab('login');
              setErrorMsg('');
            }}
            data-selected={activeTab === 'login'}
            className={`py-2 text-xs font-medium rounded-xl transition-colors duration-150 ${
              activeTab === 'login'
                ? 'bg-[var(--cab-raised)] text-[var(--cab-text)] '
                : 'text-[var(--cab-muted)] hover:text-[var(--cab-text)]'
            }`}
          >
            вход
          </button>
          <button
            type="button"
            onClick={() => {
              setActiveTab('register');
              setErrorMsg('');
            }}
            data-selected={activeTab === 'register'}
            className={`py-2 text-xs font-medium rounded-xl transition-colors duration-150 ${
              activeTab === 'register'
                ? 'bg-[var(--cab-raised)] text-[var(--cab-text)] '
                : 'text-[var(--cab-muted)] hover:text-[var(--cab-text)]'
            }`}
          >
            регистрация
          </button>
        </div>

        {/* Action buttons */}
        <div className="mt-5 space-y-3">
          {/* Telegram Login Button (Official Telegram OAuth Verification) */}
          <button
            type="button"
            onClick={handleTelegramAuth}
            disabled={isLoading}
            className="w-full h-11 px-4 rounded-xl border border-[var(--cab-line)] bg-[var(--cab-surface)] hover:bg-[var(--cab-hover)] hover:border-[var(--cab-active)]/40 text-[var(--cab-text)] text-xs font-medium flex items-center justify-center gap-2.5 transition-colors   disabled:opacity-60"
          >
            {loadingProvider === 'telegram' ? (
              <Loader2 className="w-4 h-4 animate-spin text-[var(--cab-active)]" />
            ) : (
              <Send className="w-4 h-4 text-[var(--cab-active)]" />
            )}
            <span>войти через telegram</span>
          </button>

          {/* Google Button */}
          <button
            type="button"
            onClick={handleGoogleAuth}
            disabled={isLoading}
            className="w-full h-11 px-4 rounded-xl border border-[var(--cab-line)] bg-[var(--cab-surface)] hover:bg-[var(--cab-hover)] text-[var(--cab-text)] text-xs font-medium flex items-center justify-center gap-2.5 transition-colors   disabled:opacity-60"
          >
            {loadingProvider === 'google' ? (
              <Loader2 className="w-4 h-4 animate-spin text-[var(--cab-active)]" />
            ) : (
              <svg className="w-4 h-4 shrink-0" viewBox="0 0 24 24">
                <path
                  fill="#4285F4"
                  d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                />
                <path
                  fill="#34A853"
                  d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                />
                <path
                  fill="#FBBC05"
                  d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
                />
                <path
                  fill="#EA4335"
                  d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
                />
              </svg>
            )}
            <span>продолжить с google</span>
          </button>

          {/* Divider */}
          <div className="relative my-3">
            <div className="absolute inset-0 flex items-center">
              <div className="w-full border-t border-[var(--cab-hover)]" />
            </div>
            <div className="relative flex justify-center text-[11px]">
              <span className="bg-[var(--cab-surface)] px-3 text-[var(--cab-muted)]">или по почте</span>
            </div>
          </div>

          {/* Email input flow */}
          {emailStep === 'input' ? (
            <form onSubmit={handleSendEmailCode} className="space-y-2.5">
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@gmail.com"
                required
                className="w-full h-11 px-3.5 rounded-xl border border-[var(--cab-line)] bg-[var(--cab-base)] text-xs text-[var(--cab-text)] font-mono focus:outline-none focus:border-[var(--cab-active)]/60 placeholder:text-[var(--cab-muted)] transition-colors"
              />
              <button
                type="submit"
                disabled={isLoading}
                className="w-full h-11 px-4 rounded-xl bg-[var(--cab-raised)] hover:bg-[var(--cab-hover)] border border-[var(--cab-line)] hover:border-[var(--cab-active)]/40 text-[var(--cab-text)] text-xs font-medium transition-colors flex items-center justify-center gap-2 disabled:opacity-60  "
              >
                {loadingProvider === 'email_send' ? (
                  <Loader2 className="w-4 h-4 animate-spin text-[var(--cab-active)]" />
                ) : (
                  <ArrowRight className="w-4 h-4 text-[var(--cab-active)]" />
                )}
                <span>получить код на почту</span>
              </button>
            </form>
          ) : (
            <div className="space-y-3 pt-1">
              <div className="text-[11px] text-[var(--cab-muted)] leading-relaxed flex items-center justify-between">
                <span>код отправлен на <strong className="text-[var(--cab-text)] font-mono">{email}</strong></span>
                <button
                  type="button"
                  onClick={() => setEmailStep('input')}
                  className="text-[var(--cab-active)] hover:underline"
                >
                  изменить
                </button>
              </div>

              <Input
                ref={emailCodeInputRef}
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                autoCapitalize="off"
                spellCheck={false}
                enterKeyHint="done"
                pattern="[0-9]{6}"
                maxLength={6}
                value={emailCode}
                onChange={(e) => handleEmailCodeChange(e.target.value)}
                placeholder="••••••"
                className="h-11 text-center font-mono text-base font-bold tracking-[0.5em] bg-[var(--cab-base)] border-[var(--cab-line)] focus:border-[var(--cab-active)]/60 text-[var(--cab-text)]"
              />

              <div className="flex items-center justify-between text-[11px] text-[var(--cab-muted)] pt-0.5">
                <button
                  type="button"
                  disabled={emailCooldown > 0 || isLoading}
                  onClick={() => handleSendEmailCode()}
                  className="text-[var(--cab-active)] hover:underline disabled:text-[var(--cab-muted)] disabled:no-underline"
                >
                  {emailCooldown > 0 ? `повторить через ${emailCooldown}с` : 'отправить код повторно'}
                </button>
                {loadingProvider === 'email_verify' && (
                  <span className="flex items-center gap-1 text-[var(--cab-active)]">
                    <Loader2 className="w-3 h-3 animate-spin" />
                    проверка...
                  </span>
                )}
              </div>
            </div>
          )}

          {/* Registration perk hints */}
          {activeTab === 'register' && (
            <div className="pt-2 text-center text-[11px] text-[var(--cab-muted)] space-y-1">
              <div>при первом входе аккаунт создаётся автоматически</div>
              <div className="text-[var(--cab-active)]/80 font-mono text-[11px]">
                anti-dpi стек · до 30 устройств · без логов ip
              </div>
            </div>
          )}

          {/* Optional Bot 1-click fallback trigger */}
          {!showBotFallback ? (
            <div className="pt-2 text-center">
              <button
                type="button"
                onClick={handleStartBotFallback}
                className="text-[11px] text-[var(--cab-muted)] hover:text-[var(--cab-muted)] transition-colors"
              >
                или открыть бота @deyttbot напрямую
              </button>
            </div>
          ) : (
            <div className="p-3.5 rounded-2xl bg-[var(--cab-base)] border border-[var(--cab-hover)] space-y-2.5 text-center">
              <div className="text-[11px] text-[var(--cab-muted)]">
                нажмите запустить в боте для подтверждения:
              </div>
              <a
                href={tgBotUrl || 'https://t.me/deyttbot'}
                target="_blank"
                rel="noreferrer"
                className="w-full h-9 px-3 rounded-xl bg-[var(--cab-raised)] hover:bg-[var(--cab-hover)] border border-[var(--cab-line)] text-[var(--cab-active)] text-xs font-medium flex items-center justify-center gap-1.5 transition-colors"
              >
                <Send className="w-3.5 h-3.5" />
                <span>перейти в @deyttbot ↗</span>
              </a>
              {tgPolling && (
                <div className="flex items-center justify-center gap-2 text-[11px] text-[var(--cab-muted)]">
                  <span className="relative flex h-1.5 w-1.5">
                    <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-[var(--cab-active)] opacity-75"></span>
                    <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-[var(--cab-active)]"></span>
                  </span>
                  <span>ожидание подтверждения...</span>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Global Error Alert */}
        {errorMsg && (
          <div role="alert" className="mt-4 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-xs text-red-400">
            {errorMsg}
          </div>
        )}
      </div>
    </AccountDialog>
  );
}
