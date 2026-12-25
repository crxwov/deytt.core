// Run with Vite at /scripts/site-access-gate.test.html; no real CAPTCHA or credentials.
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import SiteAccessGate from '../src/components/SiteAccessGate.jsx';
import '../src/index.css';

window.IS_REACT_ACT_ENVIRONMENT = true;
let options;
let resets = 0;
let removals = 0;
let renders = 0;
let allowToken = false;
const requests = [];
window.turnstile = {
  render(container, config) {
    options = config;
    renders++;
    container.textContent = 'mock turnstile';
    return 'test-widget';
  },
  reset(id) {
    assert(id === 'test-widget', 'retry targets the current widget');
    resets++;
  },
  remove() { removals++; },
};
window.fetch = async (url, init) => {
  requests.push({ url, init });
  return { ok: url.endsWith('/status') || allowToken, json: async () => ({ verified: false }) };
};
function assert(condition, message) {
  if (!condition) throw new Error(message);
}
const protectedContent = () => document.querySelector('[data-protected]');
const retryButton = () => [...document.querySelectorAll('button')].find((button) => button.textContent === 'повторить проверку');
const root = createRoot(document.getElementById('root'));

try {
  await act(async () => root.render(<SiteAccessGate><p data-protected>protected content</p></SiteAccessGate>));
  await act(async () => options['error-callback']('600010'));
  assert(!protectedContent(), 'challenge failure cannot unlock the site');
  assert(document.querySelector('[role="alert"]').textContent.includes('600010'), 'numeric failure code remains visible');
  assert(retryButton(), 'challenge failure must offer an explicit retry');

  await act(async () => retryButton().click());
  assert(resets === 1, 'retry resets the existing widget exactly once');
  assert(!document.querySelector('[role="alert"]'), 'retry clears the stale error');
  assert(!protectedContent(), 'retry cannot bypass server verification');

  for (const event of ['expired-callback', 'timeout-callback']) {
    await act(async () => options[event]());
    assert(retryButton(), `${event} offers recovery`);
    await act(async () => retryButton().click());
  }
  assert(resets === 3 && renders === 1, 'recovery reuses the widget');

  await act(async () => options.callback('rejected-fixture-token'));
  assert(!protectedContent(), 'server rejection cannot unlock the site');
  assert(retryButton(), 'server rejection offers recovery');
  allowToken = true;
  await act(async () => options.callback('accepted-fixture-token'));
  assert(protectedContent(), 'only server success unlocks the site');
  assert(removals === 1, 'successful entry removes the widget');
  assert(requests.filter(({ url }) => url.endsWith('/verify')).length === 2, 'each token is checked by the server');
  document.getElementById('result').textContent = 'PASS: failure, retry, expiry, timeout, rejection, verified entry';
} catch (error) {
  document.getElementById('result').textContent = `FAIL: ${error.message}`;
}
