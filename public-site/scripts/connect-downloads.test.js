import assert from 'node:assert/strict';
import { test } from 'node:test';

import { resolveConnectDownload } from '../src/lib/connectDownloads.js';

const releases = 'https://github.com/crxwov/deytt.connect/releases';
const mirror = 'https://deytt.space/connect/releases/';

for (const [format, field, file, contentType] of [
  ['msi', 'windows_msi_url', 'DEYTTConnect-Windows-0.12.3.msi', 'application/octet-stream'],
  ['apk', 'apk_url', 'app-universal-release.apk', 'application/vnd.android.package-archive'],
  ['zip', 'windows_zip_url', 'deytt-connect-0.12.3-portable.zip', 'application/zip'],
]) {
  test(`downloads ${format} from the current mirror manifest`, async (t) => {
    const url = mirror + file;
    const fetch = t.mock.method(globalThis, 'fetch', async (request, options) => {
      if (request === '/connect/releases/update.json') return Response.json({ [field]: url });
      assert.equal(request, new URL(url).pathname);
      assert.equal(options.method, 'HEAD');
      return new Response(null, { headers: { 'Content-Type': contentType } });
    });

    assert.equal(await resolveConnectDownload(format), url);
    assert.equal(fetch.mock.callCount(), 2);
  });
}

for (const status of [404, 200]) {
  test(`opens the latest GitHub release when the MSI response is HTML (${status})`, async (t) => {
    t.mock.method(globalThis, 'fetch', async (_request, options) => {
      if (options.method === 'HEAD') return new Response(null, { status, headers: { 'Content-Type': 'text/html' } });
      return Response.json({ windows_msi_url: `${mirror}stale.msi` });
    });

    assert.equal(await resolveConnectDownload('msi'), `${releases}/latest`);
  });
}

test('opens the release list when the manifest does not list a portable build', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({}));

  assert.equal(await resolveConnectDownload('zip'), releases);
  assert.equal(fetch.mock.callCount(), 1);
});

test('ignores unexpected URLs in the manifest', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ apk_url: 'https://example.org/app.apk' }));

  assert.equal(await resolveConnectDownload('apk'), releases);
  assert.equal(fetch.mock.callCount(), 1);
});

test('opens the newest release list, including prereleases, if the manifest is offline', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => { throw new TypeError('network unavailable'); });

  assert.equal(await resolveConnectDownload('apk'), releases);
});
