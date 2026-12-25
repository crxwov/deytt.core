import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

let server, CabinetConsole;
before(async () => {
  server = await createServer({ server: { middlewareMode: true } });
  ({ default: CabinetConsole } = await server.ssrLoadModule('/src/components/CabinetConsole.jsx'));
});
after(async () => { await server?.close(); });

for (const [active, blocked] of [[5, 5], [0, 5], [6, 4]]) {
  test(`${active} active and ${blocked} blocked devices use ${active} slots`, () => {
    const devices = Array.from({ length: active + blocked }, (_, id) => ({ id, isBlocked: id >= active }));
    const html = renderToStaticMarkup(createElement(CabinetConsole, { user: {
      token: 'fixture', username: '@example', isSubscribed: true,
      plan: 'deytt./custom', planCode: 'custom_5_1', devicesLimit: 5,
      devicesUsed: 10, devices,
    } }));
    const metric = html.slice(html.indexOf('слоты устройств'), html.indexOf('слоты устройств') + 900);
    assert.match(metric, new RegExp(`>\\s*${active} / 5\\s*<`));
  });
}
