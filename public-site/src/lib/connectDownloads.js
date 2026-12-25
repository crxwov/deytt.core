export const CONNECT_REPOSITORY_URL = 'https://github.com/crxwov/deytt.connect';
export const CONNECT_RELEASES_URL = `${CONNECT_REPOSITORY_URL}/releases`;

const MIRROR_PATH = '/connect/releases/';
const MIRROR_URL = `https://deytt.space${MIRROR_PATH}`;
const MANIFEST_FIELDS = { msi: 'windows_msi_url', apk: 'apk_url', zip: 'windows_zip_url' };
const PACKAGE_MIME = /^application\/(octet-stream|x-msi|x-zip-compressed|zip|vnd\.android\.package-archive)(?:;|$)/i;

export async function loadConnectRelease() {
  try {
    const response = await fetch(`${MIRROR_PATH}update.json`, {
      cache: 'no-store',
      signal: AbortSignal.timeout?.(3000),
    });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

export async function resolveConnectDownload(format) {
  const release = await loadConnectRelease();
  const url = release?.[MANIFEST_FIELDS[format]];

  if (typeof url === 'string' && url.startsWith(MIRROR_URL)) {
    try {
      const { pathname } = new URL(url);
      if (pathname.startsWith(MIRROR_PATH) && pathname.toLowerCase().endsWith(`.${format}`)) {
        const response = await fetch(pathname, {
          method: 'HEAD',
          cache: 'no-store',
          redirect: 'error',
          signal: AbortSignal.timeout?.(3000),
        });
        if (response.ok && PACKAGE_MIME.test(response.headers.get('content-type'))) return url;
      }
    } catch {
      // An unreachable mirror should still let the user get to the release.
    }
  }

  return format === 'msi' ? `${CONNECT_RELEASES_URL}/latest` : CONNECT_RELEASES_URL;
}

export async function downloadConnect(format) {
  window.location.assign(await resolveConnectDownload(format));
}
