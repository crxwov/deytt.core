export function isSafeUrl(raw, allowedProtocols = ['https:']) {
  if (!raw || typeof raw !== 'string') return false;
  const trimmed = raw.trim();
  if (trimmed.startsWith('//')) return false;
  try {
    const parsed = new URL(trimmed);
    return allowedProtocols.includes(parsed.protocol);
  } catch {
    return false;
  }
}

export function openSafeExternal(raw, allowedProtocols = ['https:']) {
  if (!isSafeUrl(raw, allowedProtocols)) return false;
  const parsed = new URL(raw.trim());
  window.open(parsed.href, '_blank', 'noopener,noreferrer');
  return true;
}
