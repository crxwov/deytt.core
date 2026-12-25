import assert from 'node:assert/strict';
import test from 'node:test';

const pricing = await import('../src/lib/tariffs.js').catch(() => null);

function requirePricing() {
  assert.ok(pricing, 'tariff helpers are available');
  return pricing;
}

test('preset and custom device counts resolve to the catalog identity', () => {
  const { resolveTariffForDevices } = requirePricing();
  for (const [devices, code, name] of [
    [1, 'start', 'deytt./start'],
    [3, 'plus', 'deytt./plus'],
    [5, 'pro', 'deytt./pro'],
    [10, 'family', 'deytt./family'],
    [20, 'max', 'deytt./max'],
    [30, 'ultra', 'deytt./ultra'],
    [2, 'custom', 'deytt./custom'],
  ]) {
    assert.deepEqual(
      [resolveTariffForDevices(devices).code, resolveTariffForDevices(devices).name],
      [code, name],
    );
  }
});

test('fallback prices and monthly Stars match the backend catalog at 1 and 30 devices', () => {
  const { FALLBACK_TARIFF_CATALOG, resolveTariffForDevices } = requirePricing();
  assert.deepEqual(
    FALLBACK_TARIFF_CATALOG.tariffs.map(({ code, rubles, stars }) => [code, rubles, stars]),
    [
      ['start', 59, 81],
      ['plus', 109, 149],
      ['pro', 179, 244],
      ['family', 299, 407],
      ['max', 499, 679],
      ['ultra', 699, 951],
    ],
  );
  assert.deepEqual(
    [resolveTariffForDevices(29).rubles, resolveTariffForDevices(29).stars],
    [679, 924],
  );
});

test('device counts outside the supported 1–30 range do not resolve', () => {
  const { resolveTariffForDevices } = requirePricing();
  for (const devices of [0, -1, 31, 2.5, '5']) {
    assert.equal(resolveTariffForDevices(devices), null);
  }
});

test('legacy plan names follow the effective device limit, including zero-cap accounts', () => {
  const { resolveSubscriptionTariff } = requirePricing();
  assert.deepEqual(
    [
      resolveSubscriptionTariff({ active: true, tariff_code: 'custom_5_3', device_limit: 5 }).name,
      resolveSubscriptionTariff({ active: true, tariff_code: 'ultra', device_limit: 10 }).name,
      resolveSubscriptionTariff({ active: true, tariff_code: 'ultra', device_limit: 30 }).name,
      resolveSubscriptionTariff({ active: true, tariff_code: 'proxy_only', device_limit: 0 }).devicesLimit,
    ],
    ['deytt./pro', 'deytt./family', 'deytt./ultra', 0],
  );
});

test('only the unlimited flag or an active null limit preserves unlimited devices', () => {
  const { resolveSubscriptionTariff } = requirePricing();
  assert.deepEqual(
    [
      resolveSubscriptionTariff({ active: true, unlimited_devices: true, device_limit: 30 }).unlimitedDevices,
      resolveSubscriptionTariff({ active: true, device_limit: null }).unlimitedDevices,
      resolveSubscriptionTariff({ active: true, tariff_code: 'ultra', device_limit: 30 }).unlimitedDevices,
      resolveSubscriptionTariff({ active: false, device_limit: null }).unlimitedDevices,
    ],
    [true, true, false, false],
  );
  assert.equal(
    resolveSubscriptionTariff({ active: true, unlimited_devices: true, device_limit: 30 }).devicesLimit,
    null,
  );
});

test('new purchases use a preset only for an exact one-month tier', () => {
  const { resolveCheckoutSelection } = requirePricing();
  assert.equal(typeof resolveCheckoutSelection, 'function', 'checkout selection helper is implemented');
  assert.deepEqual(
    [
      resolveCheckoutSelection({ devices: 5, months: 1 }).kind,
      resolveCheckoutSelection({ devices: 2, months: 1 }).kind,
      resolveCheckoutSelection({ devices: 30, months: 12 }).kind,
    ],
    ['preset', 'custom', 'custom'],
  );
});

test('active accounts renew the same cap or use the existing upgrade path', () => {
  const { resolveCheckoutSelection } = requirePricing();
  assert.equal(typeof resolveCheckoutSelection, 'function', 'checkout selection helper is implemented');
  const subscription = { active: true, device_limit: 3 };
  assert.deepEqual(
    [
      resolveCheckoutSelection({ devices: 3, months: 6, subscription }).kind,
      resolveCheckoutSelection({ devices: 5, months: 3, subscription }).extra,
      resolveCheckoutSelection({ devices: 1, months: 3, subscription }),
    ],
    ['add_time', 2, null],
  );
});

test('active unlimited accounts keep their existing limit and cannot enter finite checkout', () => {
  const { resolveCheckoutSelection } = requirePricing();
  const subscription = {
    active: true,
    tariff_name: 'deytt./legacy',
    unlimited_devices: true,
    device_limit: null,
  };
  const selection = resolveCheckoutSelection({ devices: 30, months: 3, subscription });
  assert.equal(selection, null);
  const { resolveSubscriptionTariff } = requirePricing();
  assert.deepEqual(
    [resolveSubscriptionTariff(subscription).name, resolveSubscriptionTariff(subscription).devicesLimit],
    ['deytt./legacy', null],
  );
});
