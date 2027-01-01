import AccountDialog from './AccountDialog';
import { isSafeUrl, openSafeExternal } from '../lib/safeUrl';
import React, { useState, useEffect, useRef, useCallback } from 'react';
import {
  ShieldCheck,
  Check,
  Copy,
  Clock,
  Sparkles,
  ArrowRight,
  ExternalLink,
  X,
  AlertCircle,
  Lock,
  CreditCard,
  Loader2,
  RefreshCw,
  Zap,
  CheckCircle2,
  Send,
  Smartphone
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import {
  computePlanTotal,
  getMaxPurchaseMonths,
  isRenewalPricingActive,
  resolveCheckoutSelection,
  resolveTariffForDevices,
  tariffPlans,
} from '../lib/tariffs';

// Duration options with human-readable labels
const BASE_DURATION_OPTIONS = [
  { id: 'month', months: 1, label: '1 месяц', badge: null, multiplier: 1.0 },
  { id: 'quarter', months: 3, label: '3 месяца', badge: null, multiplier: 3.0 },
  { id: 'half_year', months: 6, label: '6 месяцев', badge: null, multiplier: 6.0 },
];
const YEAR_DURATION_OPTION = { id: 'year', months: 12, label: '12 месяцев', badge: null, multiplier: 12.0 };

function getDurationOptions(maxMonths) {
  return maxMonths >= 12 ? [...BASE_DURATION_OPTIONS, YEAR_DURATION_OPTION] : BASE_DURATION_OPTIONS;
}

function normalizeDurationId(value, maxMonths = getMaxPurchaseMonths()) {
  const options = getDurationOptions(maxMonths);
  if (value === 'year' && maxMonths < 12) return 'half_year';
  return options.some((item) => item.id === value) ? value : 'month';
}

const CHECKOUT_ERROR_MESSAGES = {
  extend_unavailable: 'подписка изменилась — обновите кабинет',
  subscription_active_extend_only: 'подписка уже активна — обновите кабинет',
  unlimited_devices_plan: 'тариф без лимита устройств нельзя изменить',
  devices_max: 'превышен максимум устройств',
  payment_unavailable: 'этот тариф сейчас недоступен для оплаты',
  tariffs_unavailable: 'тарифы временно недоступны, попробуйте позже',
  checkout_unavailable: 'платёжный шлюз Platega временно недоступен. попробуйте ещё раз.',
};

function formatCheckoutError(raw, fallback = 'не удалось выполнить запрос') {
  if (!raw) return fallback;
  return CHECKOUT_ERROR_MESSAGES[raw] || raw;
}

export default function CheckoutModal({
  isOpen,
  onClose,
  plan = null,
  billingPeriod = 'month',
  tariffCatalog,
  user = null,
  telegramMiniApp = false,
  onPaymentSuccess,
  onOpenAuth,
}) {
  const maxMonths = getMaxPurchaseMonths(tariffCatalog);
  const DURATION_OPTIONS = getDurationOptions(maxMonths);
  // 1. Selection states
  const [selectedDevices, setSelectedDevices] = useState(() => (plan?.devices || 3));
  const [selectedDurationId, setSelectedDurationId] = useState(() => normalizeDurationId(billingPeriod, maxMonths));
  const [selectedMethod, setSelectedMethod] = useState('platega'); // 'platega' | 'stars' | 'crypto'
  const [guestEmail, setGuestEmail] = useState('');
  const [promoInput, setPromoInput] = useState('');
  const [appliedPromo, setAppliedPromo] = useState('');
  const [discountPercent, setDiscountPercent] = useState(0);
  const [promoStatus, setPromoStatus] = useState(null); // null | 'checking' | 'success' | 'error'
  const [promoError, setPromoError] = useState('');

  // 2. Lifecycle states: 'configure' | 'creating' | 'pending' | 'paid' | 'error'
  const [stage, setStage] = useState('configure');
  const [payUrl, setPayUrl] = useState('');
  const [externalId, setExternalId] = useState('');
  const [copiedLink, setCopiedLink] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [isCheckingManual, setIsCheckingManual] = useState(false);
  const [timeLeft, setTimeLeft] = useState(15 * 60);
  const [activeQuote, setActiveQuote] = useState(null);
  const [quoteError, setQuoteError] = useState('');
  const [paymentRubles, setPaymentRubles] = useState(null);

  const pollIntervalRef = useRef(null);

  const activeSubscription = typeof user?.isPaidSubscribed === 'boolean'
    ? user.isPaidSubscribed
    : Boolean(user?.isSubscribed);

  // Sync selected plan when opened with an external plan prop
  useEffect(() => {
    const activeLimit = activeSubscription && Number.isInteger(user?.devicesLimit) ? user.devicesLimit : null;
    const requestedDevices = plan?.devices || 3;
    setSelectedDevices(activeSubscription && user?.unlimitedDevices ? requestedDevices : Math.max(requestedDevices, activeLimit || 1));
    if (billingPeriod) {
      setSelectedDurationId(normalizeDurationId(billingPeriod, maxMonths));
    }
  }, [plan, billingPeriod, isOpen, activeSubscription, user?.devicesLimit, user?.unlimitedDevices]);

  // Clean state when modal opens/closes
  useEffect(() => {
    if (isOpen) {
      setStage('configure');
      setPayUrl('');
      setExternalId('');
      setCopiedLink(false);
      setErrorMsg('');
      setTimeLeft(15 * 60);
      setPromoInput('');
      setAppliedPromo('');
      setDiscountPercent(0);
      setPromoStatus(null);
      setPromoError('');
      setActiveQuote(null);
      setQuoteError('');
      setPaymentRubles(null);
    } else {
      if (pollIntervalRef.current) {
        clearInterval(pollIntervalRef.current);
        pollIntervalRef.current = null;
      }
    }
    return () => {
      if (pollIntervalRef.current) {
        clearInterval(pollIntervalRef.current);
      }
    };
  }, [isOpen]);

  // Countdown timer for active payment link
  useEffect(() => {
    if (!isOpen || stage !== 'pending') return;
    const timer = setInterval(() => {
      setTimeLeft((prev) => {
        if (prev <= 1) {
          clearInterval(timer);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [isOpen, stage]);

  const catalogPlans = tariffPlans(tariffCatalog);
  const renewalActive = typeof tariffCatalog?.renewal_pricing_active === 'boolean'
    ? tariffCatalog.renewal_pricing_active
    : isRenewalPricingActive();
  const currentPlan = resolveTariffForDevices(selectedDevices, tariffCatalog) || resolveTariffForDevices(3, tariffCatalog);
  const activeUnlimited = activeSubscription && (user?.unlimitedDevices === true || user?.devicesLimit === null);
  const checkoutSubscription = user ? {
    active: activeSubscription,
    paid_active: activeSubscription,
    unlimited_devices: activeUnlimited,
    device_limit: activeUnlimited
      ? null
      : Number.isInteger(user.devicesLimit) ? user.devicesLimit : (activeSubscription ? 1 : 0),
    tariff_name: user.plan || null,
    tariff_code: user.planCode || null,
    expires_at: user.expireDateRaw || null,
  } : null;
  const checkoutSelection = resolveCheckoutSelection({
    devices: selectedDevices,
    months: DURATION_OPTIONS.find((item) => item.id === selectedDurationId)?.months || 1,
    subscription: checkoutSubscription,
    catalog: tariffCatalog,
  });
  const activeQuoteMatches = Boolean(activeQuote
    && checkoutSelection
    && activeQuote.kind === checkoutSelection.kind
    && activeQuote.devices === checkoutSelection.devices
    && activeQuote.months === checkoutSelection.months);
  const currentPlanName = activeUnlimited
    ? (user?.plan || 'deytt./unlimited')
    : activeQuoteMatches ? activeQuote.name : currentPlan.name;

  const currentDuration =
    DURATION_OPTIONS.find((d) => d.id === selectedDurationId) || DURATION_OPTIONS[0];

  // Calculate price dynamically (parity with backend custom calculation & promo discounts)
  const fallbackTotals = computePlanTotal({
    devices: currentPlan?.devices || selectedDevices,
    months: currentDuration.months,
    firstMonthEligible: !activeSubscription,
    catalog: tariffCatalog,
  });
  const basePrice = activeQuoteMatches ? activeQuote.rubles : fallbackTotals.rubles;
  const calculatedRubles = activeQuoteMatches
    ? activeQuote.rubles
    : activeSubscription
    ? 0
    : discountPercent > 0
    ? Math.max(1, Math.round(basePrice * (100 - discountPercent) / 100))
    : basePrice;
  const calculatedStars = activeQuoteMatches
    ? activeQuote.stars
    : activeSubscription
    ? 0
    : fallbackTotals.stars;
  const displayedRubles = paymentRubles ?? calculatedRubles;

  const paymentSuccessDetails = (name = currentPlanName, amount = displayedRubles) => {
    const days = (activeSubscription ? (user?.daysLeft || 0) : 0) + currentDuration.months * 30;
    const expiresAt = new Date(activeSubscription && user?.expireDateRaw ? user.expireDateRaw : Date.now());
    expiresAt.setDate(expiresAt.getDate() + currentDuration.months * 30);
    return {
      planName: name,
      planCode: activeQuoteMatches ? activeQuote.code : currentPlan.code,
      devices: checkoutSelection?.devices ?? null,
      period: currentDuration.id,
      months: currentDuration.months,
      days,
      expireDate: expiresAt.toLocaleDateString('ru-RU'),
      expireDateRaw: expiresAt.toISOString(),
      amount,
    };
  };

  useEffect(() => {
    if (!isOpen || !activeSubscription) return undefined;
    setActiveQuote(null);
    setQuoteError('');
    if (!checkoutSelection || activeUnlimited || !user?.expireDateRaw) {
      setQuoteError(activeUnlimited
        ? 'действующий тариф без ограничения по устройствам нельзя перевести на конечный тариф.'
        : !user?.expireDateRaw
          ? 'не удалось определить срок подписки для расчёта. обновите кабинет и попробуйте снова.'
          : 'можно сохранить текущий лимит устройств или увеличить его. уменьшение лимита недоступно.');
      return undefined;
    }

    const params = new URLSearchParams({ kind: checkoutSelection.kind });
    if (checkoutSelection.kind === 'upgrade') {
      params.set('extra', String(checkoutSelection.extra));
      params.set('months', String(checkoutSelection.months));
    } else {
      params.set('months', String(checkoutSelection.months));
    }
    const controller = new AbortController();
    const token = user?.token || '';
    fetch(`/api/tg/quote?${params}`, {
      headers: { 'X-TG-App-Token': token },
      signal: controller.signal,
    })
      .then(async (response) => {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(formatCheckoutError(data.error || data.detail, 'не удалось рассчитать стоимость'));
        setActiveQuote(data);
      })
      .catch((error) => {
        if (error.name !== 'AbortError') setQuoteError(formatCheckoutError(error.message, 'не удалось рассчитать стоимость'));
      });
    return () => controller.abort();
  }, [
    isOpen,
    activeSubscription,
    activeUnlimited,
    checkoutSelection?.kind,
    checkoutSelection?.extra,
    checkoutSelection?.months,
    selectedDevices,
    user?.expireDateRaw,
    user?.token,
  ]);

  useEffect(() => {
    if (!user && selectedMethod === 'stars') setSelectedMethod('platega');
  }, [selectedMethod, user]);

  const handleApplyPromo = async () => {
    const raw = promoInput.trim().toUpperCase();
    if (!raw) return;
    setPromoStatus('checking');
    setPromoError('');
    try {
      const res = await fetch(`/api/tg/promo/check?code=${encodeURIComponent(raw)}`);
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.ok) {
        setAppliedPromo(data.code || raw);
        setDiscountPercent(Number(data.discount_percent) || 0);
        setPromoStatus('success');
      } else {
        setPromoStatus('error');
        setPromoError(data.error === 'promo_exhausted' ? 'промокод исчерпан' : 'неверный промокод');
      }
    } catch {
      setPromoStatus('error');
      setPromoError('ошибка проверки');
    }
  };

  const handleRemovePromo = () => {
    setAppliedPromo('');
    setDiscountPercent(0);
    setPromoInput('');
    setPromoStatus(null);
    setPromoError('');
  };

  // Check payment status from backend
  const checkStatusOnce = useCallback(
    async (txId, token) => {
      if (!txId || txId.startsWith('fallback_')) return false;
      const sessionToken = token || user?.token || '';
      try {
        const res = await fetch(`/api/tg/payment-status?external_id=${encodeURIComponent(txId)}`, {
          headers: {
            'X-TG-App-Token': sessionToken,
          },
        });
        if (res.ok) {
          const data = await res.json();
          if (data.status === 'paid') {
            if (pollIntervalRef.current) {
              clearInterval(pollIntervalRef.current);
              pollIntervalRef.current = null;
            }
            setStage('paid');

            // Trigger success callback
            if (onPaymentSuccess) {
            onPaymentSuccess(paymentSuccessDetails());
            }
            return true;
          }
        }
      } catch (err) {
        console.warn('Payment check error:', err);
      }
      return false;
    },
    [paymentSuccessDetails, onPaymentSuccess, telegramMiniApp, user]
  );

  // Start polling
  const startPolling = useCallback(
    (txId, token) => {
      if (!txId || txId.startsWith('fallback_')) return;
      if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);

      pollIntervalRef.current = setInterval(async () => {
        await checkStatusOnce(txId, token);
      }, 3000);
    },
    [checkStatusOnce]
  );

  const handleManualCheck = async () => {
    setIsCheckingManual(true);
    await checkStatusOnce(externalId);
    setTimeout(() => setIsCheckingManual(false), 600);
  };

  // Action: Create payment link & proceed
  const handleProceedPayment = async () => {
    setErrorMsg('');

    if (!checkoutSelection) {
      setErrorMsg(quoteError || 'этот тариф нельзя оформить для текущей подписки.');
      return;
    }
    if (activeSubscription && (!activeQuote || quoteError)) {
      setErrorMsg(quoteError || 'дождитесь расчёта стоимости подписки.');
      return;
    }

    setStage('creating');
    setPaymentRubles(null);
    const months = currentDuration.months;
    const token = user?.token || '';
    const resolvedEmail = (
      user?.email ||
      (user?.username && !user.username.startsWith('@') ? `${user.username}@deytt.space` : '') ||
      guestEmail ||
      ''
    ).trim();

    const body = { kind: checkoutSelection.kind, method: selectedMethod };
    if (checkoutSelection.kind === 'preset') body.plan = checkoutSelection.code;
    if (checkoutSelection.kind === 'custom') {
      body.devices = checkoutSelection.devices;
      body.months = checkoutSelection.months;
    }
    if (checkoutSelection.kind === 'add_time') body.months = checkoutSelection.months;
    if (checkoutSelection.kind === 'upgrade') {
      body.extra = checkoutSelection.extra;
      body.months = checkoutSelection.months;
    }
    if (!activeSubscription) {
      body.email = resolvedEmail || undefined;
      body.promo_code = appliedPromo ? appliedPromo.trim() : undefined;
    }

    try {
      const res = await fetch('/api/tg/checkout', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-TG-App-Token': token,
        },
        body: JSON.stringify(body),
      });

      const data = await res.json().catch(() => ({}));

      if (res.ok && selectedMethod === 'stars' && data.invoice_url) {
        if (!isSafeUrl(data.invoice_url)) {
          setStage('configure');
          setErrorMsg('не удалось открыть счёт telegram stars.');
          return;
        }
        setPayUrl(data.invoice_url);
        const handleStarsPaid = () => {
          setStage('paid');
          onPaymentSuccess?.(paymentSuccessDetails(data.name || currentPlanName, data.rubles || displayedRubles));
        };
        const webApp = window.Telegram?.WebApp;
        if (telegramMiniApp && webApp?.openInvoice) {
          webApp.openInvoice(data.invoice_url, (status) => {
            if (status === 'paid') handleStarsPaid();
            else if (status === 'pending') {
              setStage('stars_pending');
              if (webApp.openLink) webApp.openLink(data.invoice_url);
            } else {
              setStage('configure');
              if (status !== 'cancelled') setErrorMsg('не удалось открыть счёт telegram stars.');
            }
          });
        } else {
          openSafeExternal(data.invoice_url);
          setStage('stars_pending');
        }
        return;
      }

      if (res.ok && data.pay_url) {
        if (!isSafeUrl(data.pay_url)) {
          setStage('configure');
          setErrorMsg('не удалось открыть ссылку на оплату.');
          return;
        }
        setPayUrl(data.pay_url);
        if (Number.isFinite(data.rubles)) setPaymentRubles(data.rubles);
        setExternalId(data.external_id || '');
        if (data.token && !telegramMiniApp) {
          localStorage.setItem('tg_session_token', data.token);
        }
        setStage('pending');
        startPolling(data.external_id, data.token || token);
        // Automatically open the real Platega URL in a new window/tab
        try {
          const webApp = window.Telegram?.WebApp;
          if (telegramMiniApp && webApp?.openLink) webApp.openLink(data.pay_url);
          else openSafeExternal(data.pay_url);
        } catch (_) {}
        return;
      }

      setStage('configure');
      setErrorMsg(
        formatCheckoutError(
          data?.error || data?.detail,
          'не удалось сформировать платёж в Platega. попробуйте ещё раз.',
        )
      );
    } catch (e) {
      console.warn('Checkout failed:', e);
      setStage('configure');
      setErrorMsg('ошибка соединения с сервером при создании платежа.');
    }
  };

  const handleCopyLink = () => {
    if (!payUrl) return;
    navigator.clipboard.writeText(payUrl);
    setCopiedLink(true);
    setTimeout(() => setCopiedLink(false), 2000);
  };

  if (!isOpen) return null;

  const minutes = Math.floor(timeLeft / 60);
  const seconds = timeLeft % 60;
  const timeFormatted = `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;

  return (
    <AccountDialog onClose={onClose} label="покупка подписки" className="cabinet-checkout-dialog">
      <div
        className="cabinet-dialog-surface relative w-full max-w-[560px] rounded-3xl border border-[var(--cab-line)] bg-[var(--cab-surface)] p-6 sm:p-8 text-[var(--cab-text)]  animate-in zoom-in-95 duration-150"

      >
        {/* Close Button */}
        <button
          onClick={onClose}
          className="absolute top-5 right-5 p-2 rounded-xl text-[var(--cab-muted)] hover:text-[var(--cab-text)] hover:bg-[var(--cab-raised)] transition-colors"
          aria-label="Закрыть"
        >
          <X className="w-4 h-4" />
        </button>

        {/* ── STAGE 1: CONFIGURE ─────────────────────────────────── */}
        {stage === 'configure' && (
          <div className="space-y-6">
            {/* Header */}
            <div>
              <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[var(--cab-raised)] border border-[var(--cab-active)]/30 text-[11px] font-mono text-[var(--cab-active)] mb-2">
                <Sparkles className="w-3 h-3" />
                <span>оплата подписки</span>
              </div>
              <h3 className="text-xl font-medium tracking-tight text-[var(--cab-text)]">
                выбор тарифа и срока
              </h3>
              <p className="text-xs text-[var(--cab-muted)] mt-1">
                сконфигурируйте подписку deytt. доступ ко всем протоколам и локациям.
              </p>
            </div>

            {/* Error Message */}
            {errorMsg && (
              <div role="alert" className="p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-xs text-red-400 flex items-center gap-2">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>{errorMsg}</span>
              </div>
            )}

            {/* 1. Plan Grid */}
            <div className="space-y-2">
              <label className="text-[11px] font-mono  text-[var(--cab-muted)]">
                тариф
              </label>
              <div className="grid grid-cols-2 gap-2.5">
                {catalogPlans.map((item) => {
                  const isSelected = item.devices === selectedDevices;
                  const belowActiveLimit = activeSubscription && Number.isInteger(user?.devicesLimit)
                    && user.devicesLimit > 0 && item.devices < user.devicesLimit;
                  return (
                    <button
                      key={item.code}
                      data-selected={isSelected}
                      aria-pressed={isSelected}
                      type="button"
                      disabled={activeUnlimited || belowActiveLimit}
                      onClick={() => setSelectedDevices(item.devices)}
                      className={`p-3.5 rounded-2xl border text-left transition-colors disabled:opacity-45 disabled:cursor-not-allowed ${
                        isSelected
                          ? 'border-[var(--cab-active)] bg-[var(--cab-raised)] '
                          : 'border-[var(--cab-line)] bg-[var(--cab-surface)] hover:bg-[var(--cab-hover)]'
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-semibold text-[var(--cab-text)]">{item.name}</span>

                      </div>
                      <div className="cabinet-price text-base font-bold text-[var(--cab-text)] mt-1">
                        {renewalActive && activeSubscription ? item.renewalRubMonth : item.priceRubMonth} ₽
                        <span className="text-[11px] font-normal text-[var(--cab-muted)]">
                          {renewalActive && !activeSubscription ? ' / 1-й мес' : ' / мес'}
                        </span>
                      </div>
                      {renewalActive && !activeSubscription && (
                        <div className="text-[11px] text-[var(--cab-muted)] mt-0.5 tabular-nums">
                          далее {item.renewalRubMonth} ₽ / мес
                        </div>
                      )}
                      <div className="text-[11px] text-[var(--cab-muted)] mt-1">
                        {item.devices === 1 ? '1 устройство' : `${item.devices} устройств`}
                      </div>
                    </button>
                  );
                })}
              </div>
              <div className="space-y-2 pt-1">
                <div className="flex items-center justify-between text-[11px] text-[var(--cab-muted)]">
                  <label htmlFor="checkout-device-count" className="font-mono">свой лимит устройств</label>
                  <output id="checkout-device-count-output" htmlFor="checkout-device-count" className="font-mono text-[var(--cab-text)]">
                    {activeUnlimited ? 'без лимита' : `${selectedDevices} ${selectedDevices === 1 ? 'устройство' : 'устройств'}`}
                  </output>
                </div>
                <input
                  id="checkout-device-count"
                  type="range"
                  min={activeSubscription && Number.isInteger(user?.devicesLimit) && user.devicesLimit > 0 ? user.devicesLimit : 1}
                  max="30"
                  step="1"
                  value={selectedDevices}
                  aria-valuetext={activeUnlimited ? 'без лимита устройств' : `${selectedDevices} ${selectedDevices === 1 ? 'устройство' : 'устройств'}`}
                  disabled={activeUnlimited}
                  onChange={(event) => setSelectedDevices(Number(event.target.value))}
                  className="w-full accent-[var(--cab-active)] disabled:opacity-40"
                />
                <p className="text-[11px] text-[var(--cab-muted)]">
                  {activeSubscription
                    ? 'можно сохранить текущий лимит или увеличить его'
                    : renewalActive
                      ? `тариф: ${currentPlan.name} · ${currentPlan.priceRubMonth} ₽ / 1-й мес · далее ${currentPlan.renewalRubMonth} ₽ / мес`
                      : `тариф: ${currentPlan.name} · ${currentPlan.priceRubMonth} ₽ / мес · ${currentPlan.priceStarsMonth} ⋆ / мес`}
                </p>
              </div>
            </div>

            {/* 2. Duration Selector */}
            <div className="space-y-2">
              <label className="text-[11px] font-mono  text-[var(--cab-muted)]">
                срок действия
              </label>
              <div className="cabinet-duration-grid grid grid-cols-4 gap-2">
                {DURATION_OPTIONS.map((dur) => {
                  const isSelected = dur.id === selectedDurationId;
                  return (
                    <button
                      key={dur.id}
                      data-selected={isSelected}
                      aria-pressed={isSelected}
                      type="button"
                      onClick={() => setSelectedDurationId(dur.id)}
                      className={`py-2.5 px-2 rounded-xl border text-center transition-colors ${
                        isSelected
                          ? 'border-[var(--cab-active)] bg-[var(--cab-raised)] text-[var(--cab-active)] font-medium'
                          : 'border-[var(--cab-line)] bg-[var(--cab-surface)] text-[var(--cab-muted)] hover:text-[var(--cab-text)] hover:bg-[var(--cab-hover)]'
                      }`}
                    >
                      <div className="text-xs font-medium">{dur.label}</div>
                      {dur.badge && (
                        <div className="text-[11px] text-[var(--cab-good)] font-mono mt-0.5">
                          {dur.badge}
                        </div>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* 3. Payment Method */}
            <div className="space-y-2">
              <label className="text-[11px] font-mono  text-[var(--cab-muted)]">
                способ оплаты
              </label>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  data-selected={selectedMethod === 'platega'}
                  aria-pressed={selectedMethod === 'platega'}
                  onClick={() => setSelectedMethod('platega')}
                  className={`p-3 rounded-2xl border text-center transition-colors ${
                    selectedMethod === 'platega'
                      ? 'border-[var(--cab-active)] bg-[var(--cab-raised)] text-[var(--cab-active)]'
                      : 'border-[var(--cab-line)] bg-[var(--cab-surface)] text-[var(--cab-muted)] hover:bg-[var(--cab-hover)] hover:text-[var(--cab-text)]'
                  }`}
                >
                  <CreditCard className="w-4 h-4 mx-auto mb-1 text-[var(--cab-active)]" />
                  <div className="text-xs font-medium">Карта РФ / СБП</div>
                  <div className="text-[11px] text-[var(--cab-muted)] font-mono mt-0.5">0% Platega</div>
                </button>

                <button
                  type="button"
                  data-selected={selectedMethod === 'stars'}
                  aria-pressed={selectedMethod === 'stars'}
                  onClick={() => setSelectedMethod('stars')}
                  disabled={!user}
                  className={`p-3 rounded-2xl border text-center transition-colors ${
                    selectedMethod === 'stars'
                      ? 'border-[var(--cab-active)] bg-[var(--cab-raised)] text-[var(--cab-active)]'
                      : 'border-[var(--cab-line)] bg-[var(--cab-surface)] text-[var(--cab-muted)] hover:bg-[var(--cab-hover)] hover:text-[var(--cab-text)]'
                  } disabled:opacity-45 disabled:cursor-not-allowed`}
                >
                  <Sparkles className="w-4 h-4 mx-auto mb-1 text-amber-400" />
                  <div className="text-xs font-medium">Telegram Stars</div>
                  <div className="text-[11px] text-[var(--cab-muted)] font-mono mt-0.5">в @deyttbot</div>
                </button>

              </div>
            </div>

            {/* Account binding note or guest email input */}
            {user ? (
              <div className="cabinet-payment-owner">
                <div className="flex items-center gap-2">
                  <div className="w-2 h-2 rounded-full bg-[var(--cab-good)]" />
                  <span className="text-[var(--cab-muted)]">активация для:</span>
                  <span className="font-mono text-[var(--cab-text)] font-medium">{user.email || user.username}</span>
                </div>
                <span className="text-[11px] text-[var(--cab-active)] font-mono">аккаунт привязан</span>
              </div>
            ) : (
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-mono text-[var(--cab-muted)] ">email для ключей и чека</span>
                  <span className="text-[var(--cab-muted)]/60">(для доступа в кабинет)</span>
                </div>
                <input
                  type="email"
                  placeholder="name@example.com"
                  value={guestEmail}
                  onChange={(e) => setGuestEmail(e.target.value)}
                  className="w-full h-10 px-3.5 rounded-xl bg-[var(--cab-surface)] border border-[var(--cab-line)] text-xs text-[var(--cab-text)] placeholder-[var(--cab-muted)]/60 focus:outline-none focus:border-[var(--cab-active)]/60 transition-colors font-mono"
                />
              </div>
            )}

            {/* Promo Code Input */}
            {!activeSubscription && <div className="space-y-1.5">
              <span className="text-[11px] font-mono text-[var(--cab-muted)] ">
                промокод (если есть)
              </span>
              {appliedPromo ? (
                <div className="flex items-center justify-between p-2.5 rounded-xl bg-[var(--cab-good-surface)] border border-[var(--cab-good)]/40 text-xs font-mono">
                  <div className="flex items-center gap-2 text-[var(--cab-good)]">
                    <Check className="w-3.5 h-3.5" />
                    <span>{appliedPromo} (−{discountPercent}%)</span>
                  </div>
                  <button
                    type="button"
                    onClick={handleRemovePromo}
                    className="text-[var(--cab-muted)] hover:text-red-400 text-xs transition-colors"
                  >
                    удалить
                  </button>
                </div>
              ) : (
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    placeholder="введите код"
                    value={promoInput}
                    onChange={(e) => {
                      setPromoInput(e.target.value);
                      if (promoError) setPromoError('');
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        handleApplyPromo();
                      }
                    }}
                    className="w-full h-10 px-3.5 rounded-xl bg-[var(--cab-surface)] border border-[var(--cab-line)] text-xs text-[var(--cab-text)] placeholder-[var(--cab-muted)]/60 focus:outline-none focus:border-[var(--cab-active)]/60 transition-colors font-mono"
                  />
                  <button
                    type="button"
                    onClick={handleApplyPromo}
                    disabled={!promoInput.trim() || promoStatus === 'checking'}
                    className="h-10 px-4 rounded-xl bg-[var(--cab-raised)] hover:bg-[var(--cab-hover)] text-xs font-mono text-[var(--cab-active)] border border-[var(--cab-line)] disabled:opacity-50 transition-colors shrink-0"
                  >
                    {promoStatus === 'checking' ? 'проверка...' : 'применить'}
                  </button>
                </div>
              )}
              {promoError && (
                <span className="text-[11px] text-red-400 font-mono block">{promoError}</span>
              )}
            </div>}

            {/* Summary Box */}
            <div className="p-4 rounded-2xl bg-[var(--cab-surface)] border border-[var(--cab-line)] space-y-2 text-xs">
              <div className="flex items-center justify-between text-[var(--cab-muted)]">
                <span>Тариф:</span>
                <span className="text-[var(--cab-text)] font-medium">
                  {currentPlanName} ({activeUnlimited ? 'без лимита устройств' : `${selectedDevices} ${selectedDevices === 1 ? 'устройство' : 'устройств'}`})
                </span>
              </div>
              <div className="flex items-center justify-between text-[var(--cab-muted)]">
                <span>Период:</span>
                <span className="text-[var(--cab-text)] font-medium">{currentDuration.label}</span>
              </div>
              <div className="flex items-center justify-between gap-3 text-[var(--cab-muted)]">
                <span className="shrink-0">Протоколы:</span>
                <span className="text-[var(--cab-text)] font-mono text-right">VLESS, Hysteria 2, MTProto, AWG</span>
              </div>
              {discountPercent > 0 && (
                <div className="flex items-center justify-between text-[var(--cab-good)]">
                  <span>Скидка ({appliedPromo}):</span>
                  <span className="font-mono font-medium">−{discountPercent}%</span>
                </div>
              )}
              <div className="pt-2 border-t border-[var(--cab-line)] flex items-center justify-between text-sm">
                <span className="font-medium text-[var(--cab-text)]">Итого к оплате:</span>
                <div className="text-right flex items-center gap-2">
                  {discountPercent > 0 && (
                    <span className="text-xs text-[var(--cab-muted)] line-through font-mono">{basePrice} ₽</span>
                  )}
                    <span className="text-lg font-bold text-[var(--cab-active)]">
                      {activeSubscription && !activeQuote ? (quoteError ? '—' : 'расчёт…') : `${displayedRubles} ₽`}
                    </span>
                </div>
                </div>
                {!activeSubscription && <div className="flex items-center justify-between text-[var(--cab-muted)]">
                <span>Telegram Stars:</span>
                <span className="text-[var(--cab-text)] font-medium">{calculatedStars} ⋆</span>
                </div>}
            </div>

            {/* Primary Action Button */}
            <button
              type="button"
              onClick={handleProceedPayment}
              disabled={!checkoutSelection || (activeSubscription && !activeQuoteMatches) || (selectedMethod === 'stars' && !user)}
              className="w-full py-3.5 px-4 rounded-2xl bg-[var(--cab-active)] hover:bg-[var(--cab-active)]/90 text-[var(--cab-base)] font-semibold text-sm flex items-center justify-center gap-2 transition-colors disabled:opacity-45 disabled:cursor-not-allowed"
            >
              <span>{selectedMethod === 'stars'
                ? `оплатить ${calculatedStars} ⋆ через telegram`
                : `создать ссылку и оплатить (${displayedRubles} ₽)`}</span>
              <ArrowRight className="w-4 h-4" />
            </button>
            {activeSubscription && quoteError && <p role="status" className="text-xs text-[var(--cab-muted)]">{quoteError}</p>}
          </div>
        )}

        {/* ── STAGE 2: CREATING ─────────────────────────────────── */}
        {stage === 'creating' && (
          <div className="py-12 text-center space-y-4">
            <Loader2 className="w-8 h-8 animate-spin text-[var(--cab-active)] mx-auto" />
            <h4 className="text-base font-medium text-[var(--cab-text)]">
              {selectedMethod === 'stars' ? 'создаём счёт telegram stars…' : 'создаём защищённую платёжную ссылку platega…'}
            </h4>
            <p className="text-xs text-[var(--cab-muted)] max-w-sm mx-auto">
              {selectedMethod === 'stars'
                ? 'после подтверждения оплаты подписка обновится в кабинете.'
                : 'генерируем транзакцию сбп / банковской карты рф с мгновенной активацией подписки.'}
            </p>
          </div>
        )}

        {stage === 'stars_pending' && (
          <div className="space-y-5 text-center">
            <Sparkles className="w-8 h-8 mx-auto text-amber-400" />
            <div>
              <h3 className="text-lg font-medium text-[var(--cab-text)]">счёт telegram stars открыт</h3>
              <p className="mt-2 text-xs text-[var(--cab-muted)]">после оплаты вернитесь в кабинет и обновите подписку.</p>
            </div>
            <a href={payUrl} target="_blank" rel="noreferrer" className="block w-full py-3 rounded-xl bg-[var(--cab-active)] text-[var(--cab-base)] text-sm font-medium">
              открыть счёт · {calculatedStars} ⋆
            </a>
            <button type="button" onClick={() => setStage('configure')} className="text-xs text-[var(--cab-muted)] hover:text-[var(--cab-text)]">
              ← вернуться к тарифу
            </button>
          </div>
        )}

        {/* ── STAGE 3: PENDING (LINK READY & POLLING) ───────────── */}
        {stage === 'pending' && (
          <div className="space-y-6">
            {/* Header */}
            <div className="flex items-start justify-between">
              <div>
                <span className="text-[11px] font-mono text-[var(--cab-active)] ">
                  платёжная ссылка сформирована
                </span>
                <h3 className="text-xl font-medium tracking-tight text-[var(--cab-text)] mt-1">
                  оплата {currentPlanName} ({displayedRubles} ₽)
                </h3>
              </div>
              <div className="flex items-center gap-1.5 px-3 py-1 rounded-xl bg-[var(--cab-surface)] border border-[var(--cab-line)] text-xs font-mono text-[var(--cab-active)]">
                <Clock className="w-3.5 h-3.5 text-[var(--cab-active)]" />
                <span>{timeFormatted}</span>
              </div>
            </div>

            {/* Main Action: Go to Platega */}
            <div className="space-y-3">
              <a
                href={payUrl}
                target="_blank"
                rel="noreferrer"
                className="w-full py-4 px-6 rounded-2xl bg-[var(--cab-active)] hover:bg-[var(--cab-active)]/90  text-[var(--cab-base)] font-bold text-sm flex items-center justify-center gap-2   transition-colors text-center"
              >
                <span>Перейти к оплате в Platega ({displayedRubles} ₽)</span>
                <ExternalLink className="w-4 h-4" />
              </a>

              {/* Copy link option */}
              <div className="flex items-center gap-2">
                <input
                  type="text"
                  readOnly
                  value={payUrl}
                  className="w-full h-10 px-3 rounded-xl bg-[var(--cab-surface)] border border-[var(--cab-line)] text-xs font-mono text-[var(--cab-muted)] focus:outline-none"
                />
                <button
                  type="button"
                  onClick={handleCopyLink}
                  className="h-10 px-4 rounded-xl border border-[var(--cab-line)] bg-[var(--cab-surface)] hover:bg-[var(--cab-hover)] text-xs font-medium text-[var(--cab-text)] flex items-center gap-1.5 shrink-0 transition-colors"
                >
                  {copiedLink ? (
                    <>
                      <Check className="w-3.5 h-3.5 text-[var(--cab-good)]" />
                      <span className="text-[var(--cab-good)]">скопировано</span>
                    </>
                  ) : (
                    <>
                      <Copy className="w-3.5 h-3.5" />
                      <span>копировать</span>
                    </>
                  )}
                </button>
              </div>
            </div>

            {/* Live Polling Status Indicator */}
            <div className="p-4 rounded-2xl bg-[var(--cab-surface)] border border-[var(--cab-line)] flex items-center justify-between">
              <div className="flex items-center gap-3">
                <span className="relative flex h-3 w-3">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-[var(--cab-active)] opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-3 w-3 bg-[var(--cab-active)]"></span>
                </span>
                <div>
                  <div className="text-xs font-medium text-[var(--cab-text)]">
                    ожидаем подтверждения оплаты...
                  </div>
                  <div className="text-[11px] text-[var(--cab-muted)]">
                    статус обновится автоматически сразу после оплаты
                  </div>
                </div>
              </div>

              <button
                type="button"
                onClick={handleManualCheck}
                disabled={isCheckingManual}
                className="px-3 py-1.5 rounded-xl border border-[var(--cab-line)] bg-[var(--cab-hover)] hover:bg-[var(--cab-hover)] text-xs font-mono text-[var(--cab-muted)] hover:text-[var(--cab-text)] flex items-center gap-1.5 transition-colors disabled:opacity-50"
              >
                <RefreshCw className={`w-3 h-3 ${isCheckingManual ? 'animate-spin text-[var(--cab-active)]' : ''}`} />
                <span>проверить</span>
              </button>
            </div>

            {/* Security note */}
            <div className="flex items-center justify-center gap-2 text-[11px] text-[var(--cab-muted)] font-mono">
              <Lock className="w-3 h-3 text-[var(--cab-good)]" />
              <span>Шлюз Platega Processing · 256-битное SSL шифрование</span>
            </div>
          </div>
        )}

        {/* ── STAGE 4: PAID (SUCCESS CELEBRATION) ────────────────── */}
        {stage === 'paid' && (
          <div className="py-8 text-center space-y-5 animate-in zoom-in-95 duration-200">
            <div className="w-16 h-16 rounded-3xl bg-[var(--cab-good)]/10 border border-[var(--cab-good)]/30 flex items-center justify-center mx-auto text-[var(--cab-good)]  /10">
              <CheckCircle2 className="w-8 h-8" />
            </div>

            <div>
              <span className="text-[11px] font-mono text-[var(--cab-good)] ">
                оплата успешно проведена
              </span>
              <h3 className="text-2xl font-bold tracking-tight text-[var(--cab-text)] mt-1">
                подписка активирована!
              </h3>
              <p className="text-xs text-[var(--cab-muted)] mt-2 max-w-sm mx-auto">
                Тариф <span className="text-[var(--cab-text)] font-medium">{currentPlanName}</span> на{' '}
                <span className="text-[var(--cab-text)] font-medium">{currentDuration.label}</span> успешно оплачен. Ключи доступа и персональный MTProto сформированы.
              </p>
            </div>

            <div className="p-4 rounded-2xl bg-[var(--cab-surface)] border border-[var(--cab-line)] max-w-xs mx-auto text-left text-xs space-y-1.5">
              <div className="flex justify-between text-[var(--cab-muted)]">
                <span>Устройств:</span>
                <span className="text-[var(--cab-text)] font-medium">{currentPlan.devices} одновременно</span>
              </div>
              <div className="flex justify-between text-[var(--cab-muted)]">
                <span>Трафик:</span>
                <span className="text-[var(--cab-good)] font-medium">безлимитно</span>
              </div>
              <div className="flex justify-between text-[var(--cab-muted)]">
                <span>Протоколы:</span>
                <span className="text-[var(--cab-text)] font-mono">VLESS, Hysteria 2, AWG</span>
              </div>
            </div>

            <button
              type="button"
              onClick={onClose}
              className="w-full py-3.5 px-4 rounded-2xl bg-[var(--cab-good)] hover:bg-[var(--cab-good)]/90 text-[var(--cab-base)] font-bold text-sm flex items-center justify-center gap-2   transition-colors"
            >
              <span>Перейти в личный кабинет</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        )}

      </div>
    </AccountDialog>
  );
}
