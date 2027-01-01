const PRESETS = [
  { code: 'start', name: 'deytt./start', devices: 1, rubles: 59, isFeatured: false },
  { code: 'plus', name: 'deytt./plus', devices: 3, rubles: 109, isFeatured: true },
  { code: 'pro', name: 'deytt./pro', devices: 5, rubles: 179, isFeatured: false },
  { code: 'family', name: 'deytt./family', devices: 10, rubles: 299, isFeatured: false },
  { code: 'max', name: 'deytt./max', devices: 20, rubles: 499, isFeatured: false },
  { code: 'ultra', name: 'deytt./ultra', devices: 30, rubles: 699, isFeatured: false },
];

const RENEWAL_PRESETS = [
  { code: 'start', name: 'deytt./start', devices: 1, rubles: 89, isFeatured: false },
  { code: 'plus', name: 'deytt./plus', devices: 3, rubles: 149, isFeatured: true },
  { code: 'pro', name: 'deytt./pro', devices: 5, rubles: 229, isFeatured: false },
  { code: 'family', name: 'deytt./family', devices: 10, rubles: 369, isFeatured: false },
  { code: 'max', name: 'deytt./max', devices: 20, rubles: 599, isFeatured: false },
  { code: 'ultra', name: 'deytt./ultra', devices: 30, rubles: 799, isFeatured: false },
];

export const PRICING_CUTOVER_ISO = '2027-01-01T00:00:00+03:00';
const PRICING_CUTOVER_MS = Date.parse(PRICING_CUTOVER_ISO);

export function isRenewalPricingActive(now = new Date()) {
  const ts = now instanceof Date ? now.getTime() : Date.parse(now);
  return ts >= PRICING_CUTOVER_MS;
}

export function getMaxPurchaseMonths(catalog, now = new Date()) {
  if (Number.isInteger(catalog?.custom?.max_months)) {
    return catalog.custom.max_months;
  }
  return isRenewalPricingActive(now) ? 36 : 6;
}

const FEATURES = [
  ['1 подключённое устройство', 'безлимитный трафик без ограничений', '6 протоколов (vless, hysteria 2, trojan, tuic, anytls)', 'персональный mtproto прокси'],
  ['до 3 устройств одновременно', 'умный сплит-туннель для банков', '6 протоколов (vless, hysteria 2, trojan, tuic, anytls)', 'приоритетные скоростные шлюзы'],
  ['до 5 устройств для всей техники', 'безлимитный трафик без ограничений', 'клиенты windows, android, ios, macos', 'персональный mtproto прокси'],
  ['до 10 устройств для семьи или команды', 'максимальный приоритет пропускной полосы', 'выделенный канал поддержки', 'доступ ко всем локациям сети'],
  ['до 20 устройств для семьи или команды', 'максимальный приоритет пропускной полосы', 'выделенный канал поддержки', 'доступ ко всем локациям сети'],
  ['до 30 устройств для семьи или команды', 'максимальный приоритет пропускной полосы', 'выделенный канал поддержки', 'доступ ко всем локациям сети'],
];

function starsForRubles(rubles) {
  return Math.ceil(rubles * 1.36);
}

function interpolatePrices(presets) {
  const result = {};
  for (let index = 0; index < presets.length - 1; index += 1) {
    const lower = presets[index];
    const upper = presets[index + 1];
    const span = upper.devices - lower.devices;
    for (let devices = lower.devices; devices <= upper.devices; devices += 1) {
      const rubles = lower.rubles + Math.ceil(((devices - lower.devices) * (upper.rubles - lower.rubles)) / span);
      result[String(devices)] = { rubles, stars: starsForRubles(rubles) };
    }
  }
  return result;
}

const customPrices = interpolatePrices(PRESETS);
export const RENEWAL_CUSTOM_PRICES = interpolatePrices(RENEWAL_PRESETS);

export function computePlanTotal({ devices, months, firstMonthEligible = true, catalog = FALLBACK_TARIFF_CATALOG, now = new Date() } = {}) {
  const base = catalog?.custom?.prices?.[String(devices)] || customPrices[String(devices)];
  if (!base || !Number.isInteger(months) || months < 1) return { rubles: 0, stars: 0 };
  const active = typeof catalog?.renewal_pricing_active === 'boolean'
    ? catalog.renewal_pricing_active
    : isRenewalPricingActive(now);
  if (!active) {
    return { rubles: base.rubles * months, stars: base.stars * months };
  }
  const renewal = catalog?.custom?.renewal_prices?.[String(devices)] || RENEWAL_CUSTOM_PRICES[String(devices)] || base;
  if (firstMonthEligible) {
    const extra = months - 1;
    return {
      rubles: base.rubles + renewal.rubles * extra,
      stars: base.stars + renewal.stars * extra,
    };
  }
  return { rubles: renewal.rubles * months, stars: renewal.stars * months };
}

export const FALLBACK_TARIFF_CATALOG = {
  tariffs: PRESETS.map((preset) => ({
    ...preset,
    months: 1,
    stars: starsForRubles(preset.rubles),
  })),
  custom: {
    min_devices: 1,
    max_devices: 30,
    min_months: 1,
    max_months: isRenewalPricingActive() ? 36 : 6,
    prices: customPrices,
    renewal_prices: RENEWAL_CUSTOM_PRICES,
  },
};

export const CANONICAL_TARIFFS = FALLBACK_TARIFF_CATALOG.tariffs.map((tariff, index) => ({
  ...tariff,
  priceRubMonth: tariff.rubles,
  priceStarsMonth: tariff.stars,
  renewalRubMonth: RENEWAL_CUSTOM_PRICES[String(tariff.devices)]?.rubles ?? tariff.rubles,
  renewalStarsMonth: RENEWAL_CUSTOM_PRICES[String(tariff.devices)]?.stars ?? tariff.stars,
  priceRubQuarter: tariff.rubles * 3,
  priceRubYear: tariff.rubles * 12,
  features: FEATURES[index],
}));

export function normalizeTariffCatalog(value) {
  const expectedCodes = PRESETS.map(({ code }) => code);
  const keys = Array.from({ length: 30 }, (_, index) => String(index + 1));
  const valid = value
    && Array.isArray(value.tariffs)
    && value.tariffs.map(({ code }) => code).join(',') === expectedCodes.join(',')
    && value.tariffs.every(({ rubles, stars }) => Number.isInteger(rubles) && Number.isInteger(stars))
    && value.custom?.min_devices === 1
    && value.custom?.max_devices === 30
    && keys.every((key) => Number.isInteger(value.custom.prices?.[key]?.rubles)
      && Number.isInteger(value.custom.prices?.[key]?.stars));
  return valid ? value : FALLBACK_TARIFF_CATALOG;
}

export function tariffPlans(catalog = FALLBACK_TARIFF_CATALOG) {
  const prices = normalizeTariffCatalog(catalog);
  return prices.tariffs.map((tariff, index) => {
    const fallback = CANONICAL_TARIFFS[index];
    const renewal = prices.custom?.renewal_prices?.[String(tariff.devices)] || RENEWAL_CUSTOM_PRICES[String(tariff.devices)] || tariff;
    return {
      ...fallback,
      ...tariff,
      name: tariff.name || fallback.name,
      priceRubMonth: tariff.rubles,
      priceStarsMonth: tariff.stars,
      renewalRubMonth: renewal.rubles,
      renewalStarsMonth: renewal.stars,
      priceRubQuarter: tariff.rubles * 3,
      priceRubYear: tariff.rubles * 12,
    };
  });
}

export function resolveTariffForDevices(devices, catalog = FALLBACK_TARIFF_CATALOG) {
  if (!Number.isInteger(devices) || devices < 1 || devices > 30) return null;
  const prices = normalizeTariffCatalog(catalog);
  const preset = prices.tariffs.find((tariff) => tariff.devices === devices);
  const monthly = prices.custom.prices[String(devices)];
  const renewal = prices.custom?.renewal_prices?.[String(devices)] || RENEWAL_CUSTOM_PRICES[String(devices)] || monthly;
  return {
    code: preset?.code || 'custom',
    name: preset?.name || 'deytt./custom',
    devices,
    rubles: monthly.rubles,
    stars: monthly.stars,
    priceRubMonth: monthly.rubles,
    priceStarsMonth: monthly.stars,
    renewalRubMonth: renewal.rubles,
    renewalStarsMonth: renewal.stars,
  };
}

export function resolveSubscriptionTariff(subscription = {}, catalog = FALLBACK_TARIFF_CATALOG) {
  if (!subscription) return { name: null, code: null, devicesLimit: 0, unlimitedDevices: false };
  const active = Boolean(subscription.active || subscription.paid_active);
  const unlimitedDevices = Boolean(
    subscription.unlimited_devices === true || (active && subscription.device_limit === null),
  );
  if (!active) return { name: null, code: null, devicesLimit: 0, unlimitedDevices: false };
  if (unlimitedDevices) {
    return {
      name: subscription.tariff_name || 'deytt./unlimited',
      code: subscription.tariff_code || 'unlimited',
      devicesLimit: null,
      unlimitedDevices: true,
    };
  }

  const devicesLimit = Number.isInteger(subscription.device_limit) && subscription.device_limit >= 0
    ? subscription.device_limit
    : 1;
  if (devicesLimit === 0) {
    return {
      name: subscription.tariff_name || 'deytt./mt',
      code: subscription.tariff_code || 'proxy_only',
      devicesLimit: 0,
      unlimitedDevices: false,
    };
  }
  const tariff = resolveTariffForDevices(devicesLimit, catalog);
  return {
    name: tariff?.name || 'deytt./custom',
    code: tariff?.code || 'custom',
    devicesLimit,
    unlimitedDevices: false,
  };
}

export function resolveCheckoutSelection({ devices, months, subscription, catalog = FALLBACK_TARIFF_CATALOG } = {}) {
  const maxMonths = getMaxPurchaseMonths(catalog);
  if (!Number.isInteger(months) || months < 1 || months > maxMonths) return null;
  const plan = resolveTariffForDevices(devices, catalog);
  if (!plan) return null;

  const canExtend = Boolean(
    subscription && subscription.paid_active !== false && subscription.access_type !== 'trial',
  );
  const current = canExtend ? resolveSubscriptionTariff(subscription, catalog) : { name: null };
  if (!current.name) {
    return {
      kind: months === 1 && plan.code !== 'custom' ? 'preset' : 'custom',
      plan,
      devices,
      months,
      ...(months === 1 && plan.code !== 'custom' ? { code: plan.code } : {}),
    };
  }

  if (current.unlimitedDevices) return null;
  if (devices < current.devicesLimit) return null;
  if (devices === current.devicesLimit) {
    return { kind: 'add_time', plan, devices, months, extra: 0 };
  }
  return { kind: 'upgrade', plan, devices, months, extra: devices - current.devicesLimit };
}
