import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';

export default function ConnectSignIn({ token }) {
  const [pairing, setPairing] = useState(null);
  const [failed, setFailed] = useState(false);
  const [copyStatus, setCopyStatus] = useState('');

  useEffect(() => {
    const request = new AbortController();
    let poll;
    let expiry;

    async function refresh() {
      try {
        const response = await fetch('/api/tg/mobile/pair/cabinet', {
          headers: { 'X-TG-App-Token': token },
          cache: 'no-store',
          signal: request.signal,
        });
        if (!response.ok) throw new Error('pairing unavailable');
        const data = await response.json();
        if (request.signal.aborted) return;
        clearTimeout(expiry);
        setPairing(data);
        setFailed(false);
        if (data.code) {
          expiry = setTimeout(() => setPairing({ ...data, code: null }), data.expires_in * 1000);
        }
      } catch {
        if (request.signal.aborted) return;
        clearTimeout(expiry);
        setPairing(null);
        setFailed(true);
      }
      poll = setTimeout(refresh, 4000);
    }

    refresh();
    return () => {
      request.abort();
      clearTimeout(poll);
      clearTimeout(expiry);
    };
  }, [token]);

  const login = pairing ? `@${pairing.username}` : '';

  async function copyLogin() {
    try {
      await navigator.clipboard.writeText(login);
      setCopyStatus('имя скопировано');
    } catch {
      setCopyStatus('выделите имя и скопируйте вручную');
    }
  }

  return (
    <Card className="rounded-3xl border-[var(--cab-line)] bg-[var(--cab-surface)] md:col-span-2">
      <CardHeader>
        <CardTitle className="text-base text-[var(--cab-text)]">вход в deytt./connect</CardTitle>
        <CardDescription className="text-[var(--cab-muted)]">
          введите это имя в поле имени telegram и нажмите «получить код». если приложение предложит открыть бота, просто введите код с сайта.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {login && (
          <section aria-label="имя для входа" className="flex flex-wrap items-center gap-2.5">
            <code className="select-all break-all font-mono text-xs text-[var(--cab-text)]">{login}</code>
            <Button type="button" size="sm" variant="outline" onClick={copyLogin}>скопировать имя</Button>
            <small role="status" className="text-[var(--cab-muted)]">{copyStatus}</small>
          </section>
        )}
        <p role="status" className="text-sm text-[var(--cab-muted)]">
          {pairing?.code ? (
            <>код <code className="select-all font-mono text-lg text-[var(--cab-text)]">{pairing.code}</code> · действует 5 минут с момента запроса</>
          ) : failed ? 'не удалось загрузить данные для входа. повторяем запрос…'
            : pairing ? 'код появится здесь после запроса в приложении.'
              : 'загрузка данных для входа…'}
        </p>
      </CardContent>
    </Card>
  );
}
