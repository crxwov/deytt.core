import React, { useState } from 'react';
import { QrCode, Copy, Check } from 'lucide-react';
import { Button } from '@/components/ui/button';

export default function QrCodeInsert() {
  const [activeTab, setActiveTab] = useState('apk');
  const [copied, setCopied] = useState(false);

  const apkUrl = 'https://deytt.space/connect/releases/app-universal-release.apk';
  const botUrl = 'https://t.me/deyttbot';

  const handleCopy = (text) => {
    navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="rounded-3xl border border-[#252b33] bg-[#1a1e24] p-6 md:p-8 flex flex-col md:flex-row items-center justify-between gap-8 shadow-sm">
      <div className="space-y-4 max-w-lg">
        <div className="flex items-center gap-2 text-xs font-mono text-[#8b94a3]">
          <QrCode className="w-4 h-4 text-[#38bdf8]" strokeWidth={1.5} />
          <span>быстрая установка на смартфон</span>
        </div>

        <h3 className="font-sans text-[22px] sm:text-[26px] font-medium tracking-tight text-[#f2f4f7] lowercase">
          наведите камеру телефона для прямой загрузки
        </h3>

        <p className="text-sm text-[#8b94a3] leading-relaxed">
          скачивайте официальный universal apk напрямую с сервера deytt.space без использования google play и сторонних маркетов.
        </p>

        <div className="flex flex-wrap items-center gap-2 pt-1">
          <Button
            variant={activeTab === 'apk' ? 'default' : 'outline'}
            size="sm"
            onClick={() => setActiveTab('apk')}
          >
            universal apk
          </Button>
          <Button
            variant={activeTab === 'bot' ? 'default' : 'outline'}
            size="sm"
            onClick={() => setActiveTab('bot')}
          >
            telegram bot
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => handleCopy(activeTab === 'apk' ? apkUrl : botUrl)}
            className="text-xs font-mono"
          >
            {copied ? <Check className="w-3.5 h-3.5 mr-1 text-[#3fcf82]" /> : <Copy className="w-3.5 h-3.5 mr-1" />}
            {copied ? 'ссылка скопирована' : 'скопировать url'}
          </Button>
        </div>
      </div>

      {/* High-Contrast Crisp QR Visual Box */}
      <div className="shrink-0 p-4 rounded-2xl bg-[#ffffff] shadow-[0_12px_40px_rgba(0,0,0,0.35)] flex flex-col items-center gap-2">
        <img
          src={`https://api.qrserver.com/v1/create-qr-code/?size=160x160&color=111418&bgcolor=ffffff&data=${encodeURIComponent(
            activeTab === 'apk' ? apkUrl : botUrl
          )}`}
          alt="qr-код для загрузки клиента deytt"
          className="w-36 h-36 block rounded-xl select-none"
          loading="lazy"
        />
        <span className="text-[11px] font-mono text-[#111418] font-semibold tracking-tight">
          {activeTab === 'apk' ? 'deytt./connect apk' : '@deyttbot'}
        </span>
      </div>
    </div>
  );
}
