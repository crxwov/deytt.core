import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

let server, CabinetConsole, mapProxyKeys, NetworkPage;

before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false } });
  ({ default: CabinetConsole, mapProxyKeys } = await server.ssrLoadModule('/src/components/CabinetConsole.jsx'));
  ({ default: NetworkPage } = await server.ssrLoadModule('/src/pages/NetworkPage.jsx'));
});

after(async () => {
  await server?.close();
});

test('CabinetConsole renders no hardcoded fallback proxy secrets or dead hosts', () => {
  const subscribedHtml = renderToStaticMarkup(createElement(CabinetConsole, {
    user: {
      token: 'fixture-token',
      username: '@example',
      isSubscribed: true,
      plan: 'deytt./start',
      devicesLimit: 3,
      devicesUsed: 1,
      devices: [],
    },
  }));
  assert.doesNotMatch(subscribedHtml, /73d2e52a|fff9991c|29c9773a|multi\.deytt\.space|proxy\.deytt\.space/);
  assert.match(subscribedHtml, /доступные прокси-серверы \(0\)/);
  assert.match(subscribedHtml, /получить персональные прокси/);
});

test('mapProxyKeys maps fi/fl, nl, de, ru endpoints cleanly', () => {
  const mapped = mapProxyKeys([
    { name: 'tg1_fi', server_name: 'fi', endpoint: 'fl.deytt.space', port: 2053, link: 'tg://proxy?server=fl.deytt.space&port=2053&secret=eeaa' },
    { name: 'tg1_nl', server_name: 'nl', endpoint: 'nl.deytt.space', port: 2053, link: 'tg://proxy?server=nl.deytt.space&port=2053&secret=eebb' },
    { name: 'tg1_de', server_name: 'de', endpoint: 'de.deytt.space', port: 2053, link: 'tg://proxy?server=de.deytt.space&port=2053&secret=eecc' },
    { name: 'tg1_ru', server_name: 'ru', endpoint: 'ru.deytt.space', port: 2053, link: 'tg://proxy?server=ru.deytt.space&port=2053&secret=eedd' },
  ]);
  assert.deepEqual(mapped.map((item) => item.name), ['Финляндия', 'Нидерланды', 'Германия', 'Россия']);
  assert.equal(mapped[0].city, 'Хельсинки');
  assert.equal(mapped[0].endpoint, 'fl.deytt.space:2053');
});

test('NetworkPage contains no dead proxy.deytt.space links and links to cabinet and bot', () => {
  const html = renderToStaticMarkup(createElement(NetworkPage, { onNavigate: () => {} }));
  assert.doesNotMatch(html, /proxy\.deytt\.space|ee1601020304/);
  assert.match(html, /получить в кабинете/);
  assert.match(html, /@deyttbot/);
});
