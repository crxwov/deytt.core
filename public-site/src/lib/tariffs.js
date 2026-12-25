const PRESETS = [
  { code: 'start', name: 'deytt./start', devices: 1, rubles: 59, isFeatured: false },
  { code: 'plus', name: 'deytt./plus', devices: 3, rubles: 109, isFeatured: true },
  { code: 'pro', name: 'deytt./pro', devices: 5, rubles: 179, isFeatured: false },
  { code: 'family', name: 'deytt./family', devices: 10, rubles: 299, isFeatured: false },
  { code: 'max', name: 'deytt./max', devices: 20, rubles: 499, isFeatured: false },
  { code: 'ultra', name: 'deytt./ultra', devices: 30, rubles: 699, isFeatured: false },
];

const FEATURES = [
  ['1 подключённое устройство', 'безлимитный трафик без ограничений', 'все протоколы (vless, hysteria 2, awg)', 'персональный mtproto прокси'],
  ['до 3 устройств одновременно', 'умный сплит-туннель для банков', 'все протоколы (vless, hysteria 2, awg)', 'приоритетные скоростные шлюзы'],
  ['до 5 устройств для всей техники', 'безлимитный трафик без ограничений', 'клиенты windows, android, ios, macos', 'персональный mtproto прокси'],
  ['до 10 устройств для семьи или команды', 'максимальный приоритет пропускной полосы', 'выделенный канал поддержки', 'доступ ко всем локациям сети'],
  ['до 20 устройств для семьи или команды', 'максимальный приоритет пропускной полосы', 'выделенный канал поддержки', 'доступ ко всем локациям сети'],
  ['до 30 устройств для семьи или команды', 'максимальный приоритет пропускной полосы', 'выделенный канал поддержки', 'доступ ко всем локациям сети'],
];

function starsForRubles(rubles) {
  return Math.ceil(rubles * 1.36);
}

const customPrices = {};
for (let index = 0; index < PRESETS.length - 1; index += 1) {
  const lower = PRESETS[index];
  const upper = PRESETS[index + 1];
  const span = upper.devices - lower.devices;
  for (let devices = lower.devices; devices <= upper.devices; devices += 1) {
    const rubles = lower.rubles + Math.ceil(((devices - lower.devices) * (upper.rubles - lower.rubles)) / span);
    customPrices[String(devices)] = { rubles, stars: starsForRubles(rubles) };
  }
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
    max_months: 36,
    prices: customPrices,
  },
};

export const CANONICAL_TARIFFS = FALLBACK_TARIFF_CATALOG.tariffs.map((tariff, index) => ({
  ...tariff,
  priceRubMonth: tariff.rubles,
  priceStarsMonth: tariff.stars,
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
    return {
      ...fallback,
      ...tariff,
      name: tariff.name || fallback.name,
      priceRubMonth: tariff.rubles,
      priceStarsMonth: tariff.stars,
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
  return {
    code: preset?.code || 'custom',
    name: preset?.name || 'deytt./custom',
    devices,
    rubles: monthly.rubles,
    stars: monthly.stars,
    priceRubMonth: monthly.rubles,
    priceStarsMonth: monthly.stars,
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
  if (!Number.isInteger(months) || months < 1 || months > 36) return null;
  const plan = resolveTariffForDevices(devices, catalog);
  if (!plan) return null;

  const current = resolveSubscriptionTariff(subscription, catalog);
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
