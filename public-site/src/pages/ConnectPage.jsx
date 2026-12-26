import React, { useEffect, useState } from 'react';
import { Download, Monitor, Smartphone, ExternalLink, Laptop, ArrowRight, Copy, Check, Terminal } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import ConnectArt from '../components/ConnectArt';
import PageHero from '../components/PageHero';
import QrCodeInsert from '../components/QrCodeInsert';
import { CONNECT_REPOSITORY_URL, downloadConnect, loadConnectRelease } from '../lib/connectDownloads';

export default function ConnectPage({ onNavigate }) {
  const [copiedHash, setCopiedHash] = useState(null);
  const [copiedCli, setCopiedCli] = useState(false);
  const [release, setRelease] = useState(null);

  const msiSha256 = typeof release?.windows_msi_sha256 === 'string' ? release.windows_msi_sha256 : '';
  const apkSha256 = typeof release?.apk_sha256 === 'string' ? release.apk_sha256 : '';
  const cliCommand = 'winget install Deytt.Connect';

  useEffect(() => {
    let active = true;
    loadConnectRelease().then((manifest) => {
      if (active) setRelease(manifest);
    });
    return () => { active = false; };
  }, []);

  const copyToClipboard = (text, key) => {
    navigator.clipboard.writeText(text);
    if (key === 'cli') {
      setCopiedCli(true);
      setTimeout(() => setCopiedCli(false), 2000);
    } else {
      setCopiedHash(key);
      setTimeout(() => setCopiedHash(null), 2000);
    }
  };

  return (
    <div>
      <PageHero
        illustration={<ConnectArt />}
        title="клиенты deytt./connect"
        description="официальные приложения с открытым исходным кодом для windows и android, а также мгновенная настройка для ios и macos через @deyttbot"
      >
        <div className="grid grid-cols-2 gap-2 sm:gap-3 sm:flex sm:flex-wrap items-center max-sm:[&>button]:px-1 max-sm:[&>button]:text-sm">
          <Button
            size="xl"
            onClick={() => downloadConnect('msi')}
            className="gap-2"
          >
            <Download className="w-4 h-4" strokeWidth={1.75} />
            <span className="sm:hidden">windows</span><span className="hidden sm:inline">windows installer (.msi)</span>
          </Button>
          <Button
            variant="outline"
            size="xl"
            onClick={() => downloadConnect('apk')}
            className="gap-2"
          >
            <Smartphone className="w-4 h-4" strokeWidth={1.75} />
            <span className="sm:hidden">android</span><span className="hidden sm:inline">android (.apk)</span>
          </Button>
        </div>
      </PageHero>

      <div className="max-w-[1200px] mx-auto px-4 sm:px-6 py-10 sm:py-20 space-y-14 sm:space-y-24">
        {/* Terminal 1-liner install row */}
        <section className="p-4 md:p-5 rounded-2xl border border-[#252b33] bg-[#1a1e24] flex flex-col sm:flex-row sm:items-center justify-between gap-4 font-mono text-xs shadow-sm">
          <div className="flex items-center gap-3 min-w-0">
            <Terminal className="w-4 h-4 text-[#38bdf8] shrink-0" />
            <span className="text-[#8b94a3] hidden sm:inline">установка через winget:</span>
            <span className="text-[#f2f4f7] bg-[#232830] px-3 py-1.5 rounded-lg border border-[#252b33] break-words min-w-0">
              {cliCommand}
            </span>
          </div>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => copyToClipboard(cliCommand, 'cli')}
            className="text-xs shrink-0 self-start sm:self-auto"
          >
            {copiedCli ? <Check className="w-3.5 h-3.5 mr-1 text-[#3fcf82]" /> : <Copy className="w-3.5 h-3.5 mr-1" />}
            {copiedCli ? 'скопировано' : 'скопировать'}
          </Button>
        </section>

        {/* Native Platform Cards with SHA-256 verification */}
        <section className="space-y-8">
          <div className="max-w-2xl space-y-2">
            <h2 className="font-sans text-[clamp(22px,6.1vw,26px)] max-sm:text-balance sm:text-[32px] font-medium tracking-tight text-[#f2f4f7] lowercase leading-[1.18]">
              официальные пакеты для загрузки
            </h2>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            {/* Windows Card */}
            <Card className="p-4 sm:p-6 flex flex-col justify-between space-y-6 hover:border-[#38bdf8]/30">
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2.5">
                    <Monitor className="w-4 h-4 text-[#8b94a3]" strokeWidth={1.5} />
                    <h3 className="text-base font-medium text-[#f2f4f7]">windows 10 / 11</h3>
                  </div>
                  <Badge variant="default">x64</Badge>
                </div>

                <p className="text-sm text-[#8b94a3] leading-relaxed">
                  установщик msi со службой системных прав и портативная версия с webgl-атласом маршрутов и раздельным туннелированием приложений
                </p>

                <div className="divide-y divide-[#252b33]/60 border-y border-[#252b33]/60 text-xs font-mono tabular-nums">
                  <div className="py-2.5 flex gap-2 justify-between max-sm:flex-wrap max-sm:[&>:last-child]:text-right">
                    <span className="text-[#8b94a3]">формат</span>
                    <span className="text-[#f2f4f7]">msi installer / portable zip</span>
                  </div>
                  <div className="py-2.5 flex gap-2 justify-between max-sm:flex-wrap max-sm:[&>:last-child]:text-right">
                    <span className="text-[#8b94a3]">драйвер</span>
                    <span className="text-[#f2f4f7]">wintun / openflux</span>
                  </div>
                  {msiSha256 && <div className="py-2.5 flex gap-2 justify-between max-sm:flex-wrap max-sm:[&>:last-child]:text-right items-center">
                    <span className="text-[#8b94a3]">sha-256 зеркала</span>
                    <button
                      onClick={() => copyToClipboard(msiSha256, 'msi')}
                      className="text-[11px] text-[#38bdf8] hover:underline inline-flex items-center gap-1 font-mono"
                    >
                      {copiedHash === 'msi' ? 'хэш скопирован' : `${msiSha256.slice(0, 10)}... (скопировать)`}
                    </button>
                  </div>}
                  <div className="py-2.5 flex gap-2 justify-between max-sm:flex-wrap max-sm:[&>:last-child]:text-right">
                    <span className="text-[#8b94a3]">исходный код</span>
                    <a
                      href={CONNECT_REPOSITORY_URL}
                      target="_blank"
                      rel="noreferrer"
                      className="text-[#38bdf8] hover:underline inline-flex items-center gap-1"
                    >
                      github <ExternalLink className="w-3 h-3" strokeWidth={1.5} />
                    </a>
                  </div>
                </div>
              </div>

              <div className="flex flex-col sm:flex-row gap-3">
                <Button
                  className="flex-1"
                  onClick={() => downloadConnect('msi')}
                >
                  <Download className="w-4 h-4 mr-2" strokeWidth={1.75} />
                  скачать msi
                </Button>
                <Button
                  variant="outline"
                  onClick={() => downloadConnect('zip')}
                >
                  portable zip
                </Button>
              </div>
            </Card>

            {/* Android Card */}
            <Card className="p-4 sm:p-6 flex flex-col justify-between space-y-6 hover:border-[#38bdf8]/30">
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2.5">
                    <Smartphone className="w-4 h-4 text-[#8b94a3]" strokeWidth={1.5} />
                    <h3 className="text-base font-medium text-[#f2f4f7]">android 8.0+</h3>
                  </div>
                  <Badge variant="emerald">universal apk</Badge>
                </div>

                <p className="text-sm text-[#8b94a3] leading-relaxed">
                  универсальный установочный пакет для всех архитектур с нативным ядром openflux, поддержкой amneziawg и низким расходом батареи
                </p>

                <div className="divide-y divide-[#252b33]/60 border-y border-[#252b33]/60 text-xs font-mono tabular-nums">
                  <div className="py-2.5 flex gap-2 justify-between max-sm:flex-wrap max-sm:[&>:last-child]:text-right">
                    <span className="text-[#8b94a3]">архитектуры</span>
                    <span className="text-[#f2f4f7]">arm64-v8a · armeabi-v7a · x86_64</span>
                  </div>
                  <div className="py-2.5 flex gap-2 justify-between max-sm:flex-wrap max-sm:[&>:last-child]:text-right">
                    <span className="text-[#8b94a3]">протоколы</span>
                    <span className="text-[#f2f4f7]">amneziawg · vless · hysteria 2</span>
                  </div>
                  {apkSha256 && <div className="py-2.5 flex gap-2 justify-between max-sm:flex-wrap max-sm:[&>:last-child]:text-right items-center">
                    <span className="text-[#8b94a3]">sha-256 зеркала</span>
                    <button
                      onClick={() => copyToClipboard(apkSha256, 'apk')}
                      className="text-[11px] text-[#38bdf8] hover:underline inline-flex items-center gap-1 font-mono"
                    >
                      {copiedHash === 'apk' ? 'хэш скопирован' : `${apkSha256.slice(0, 10)}... (скопировать)`}
                    </button>
                  </div>}
                  <div className="py-2.5 flex gap-2 justify-between max-sm:flex-wrap max-sm:[&>:last-child]:text-right">
                    <span className="text-[#8b94a3]">подписка happ</span>
                    <button
                      onClick={() => window.open('https://t.me/deyttbot', '_blank', 'noopener,noreferrer')}
                      className="text-[#38bdf8] hover:underline"
                    >
                      получить в боте
                    </button>
                  </div>
                </div>
              </div>

              <div className="flex flex-col sm:flex-row gap-3">
                <Button
                  className="flex-1"
                  onClick={() => downloadConnect('apk')}
                >
                  <Download className="w-4 h-4 mr-2" strokeWidth={1.75} />
                  скачать apk
                </Button>
                <Button
                  variant="outline"
                  onClick={() => window.open('https://t.me/deyttbot', '_blank', 'noopener,noreferrer')}
                >
                  импорт в happ
                </Button>
              </div>
            </Card>
          </div>
        </section>

        {/* Brand Insert: QR Code Quick Download */}
        <section className="cv-auto">
          <QrCodeInsert />
        </section>

        {/* iOS / macOS / Linux Notice */}
        <section className="cv-auto">
          <Card className="p-6 md:p-8 flex flex-col md:flex-row md:items-center justify-between gap-6">
            <div className="space-y-2 max-w-2xl">
              <div className="flex items-center gap-2 text-xs font-mono text-[#8b94a3]">
                <Laptop className="w-4 h-4" strokeWidth={1.5} />
                <span>ios · macos · linux</span>
              </div>
              <h3 className="text-lg font-medium text-[#f2f4f7]">быстрый импорт через happ, v2raytun и sing-box</h3>
              <p className="text-sm text-[#8b94a3] leading-relaxed">
                откройте бот @deyttbot и нажмите кнопку подключения — автоматическая ссылка добавит все локации и правила маршрутизации в приложение на iphone, mac или linux.
              </p>
            </div>
            <div className="flex flex-wrap gap-3 shrink-0">
              <Button onClick={() => window.open('https://t.me/deyttbot', '_blank', 'noopener,noreferrer')}>
                открыть бота <ExternalLink className="w-4 h-4 ml-2" strokeWidth={1.5} />
              </Button>
              <Button variant="outline" onClick={() => onNavigate('/faq')}>
                инструкция <ArrowRight className="w-4 h-4 ml-1.5" strokeWidth={1.5} />
              </Button>
            </div>
          </Card>
        </section>
      </div>
    </div>
  );
}
