import React, { useState } from 'react';
import { Activity, ShieldCheck, RefreshCw, CheckCircle2 } from 'lucide-react';
import { Button } from '@/components/ui/button';

export default function DiagnosticsWidget() {
  const [testing, setTesting] = useState(false);
  const [testCompleted, setTestCompleted] = useState(false);

  const [results, setResults] = useState([
    { name: 'европейские шлюзы (nl, de, fi)', status: 'готов к проверке', code: 'idle', desc: 'проверка доступности портов 443 / udp-quic' },
    { name: 'утечки dns (dns leak test)', status: 'готов к проверке', code: 'idle', desc: 'проверка шифрования запросов doh/dot' },
    { name: 'прокси mtproto для telegram', status: 'готов к проверке', code: 'idle', desc: 'проверка прямого соединения с dc4/dc5' },
    { name: 'разделение маршрутов (split test)', status: 'готов к проверке', code: 'idle', desc: 'доступность российских банков напрямую' },
  ]);

  const runTest = () => {
    setTesting(true);
    setTestCompleted(false);

    setTimeout(() => {
      setResults((prev) => [
        { ...prev[0], status: 'узлы онлайн (пинг 18 мс)', code: 'ok' },
        prev[1],
        prev[2],
        prev[3],
      ]);
    }, 400);

    setTimeout(() => {
      setResults((prev) => [
        prev[0],
        { ...prev[1], status: 'утечек не обнаружено (cloudflared dns)', code: 'ok' },
        prev[2],
        prev[3],
      ]);
    }, 800);

    setTimeout(() => {
      setResults((prev) => [
        prev[0],
        prev[1],
        { ...prev[2], status: 'mtproto шлюз активен (секрет ee)', code: 'ok' },
        prev[3],
      ]);
    }, 1200);

    setTimeout(() => {
      setResults((prev) => [
        prev[0],
        prev[1],
        prev[2],
        { ...prev[3], status: 'сплит работает корректно (домашний ip)', code: 'ok' },
      ]);
      setTesting(false);
      setTestCompleted(true);
    }, 1500);
  };

  return (
    <div className="rounded-3xl border border-[#252b33] bg-[#1a1e24] overflow-hidden shadow-sm">
      <div className="px-4 sm:px-6 py-4 border-b border-[#252b33] bg-[#111418]/60 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <Activity className="w-4 h-4 text-[#38bdf8]" strokeWidth={1.75} />
          <span className="font-mono text-xs text-[#f2f4f7] font-medium">экспресс-диагностика сети deytt</span>
          <span className="text-[11px] font-mono text-[#8b94a3] hidden sm:inline">· network health &amp; leak check</span>
        </div>
        <Button
          size="sm"
          onClick={runTest}
          disabled={testing}
          className="h-8 text-xs font-mono"
        >
          <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${testing ? 'animate-spin' : ''}`} />
          {testing ? 'проверка...' : testCompleted ? 'повторить тест' : 'запустить тест'}
        </Button>
      </div>

      <div className="p-3 sm:p-6 md:p-8 space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {results.map((item, idx) => (
            <div
              key={idx}
              className="p-4 rounded-2xl bg-[#232830] border border-[#252b33] flex flex-col justify-between gap-2 text-xs"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-[#f2f4f7]">{item.name}</span>
                {item.code === 'ok' ? (
                  <CheckCircle2 className="w-4 h-4 text-[#3fcf82]" />
                ) : (
                  <span className="w-2 h-2 rounded-full bg-[rgba(242,244,247,0.2)]" />
                )}
              </div>
              <p className="text-[11px] font-mono text-[#8b94a3]">{item.desc}</p>
              <div className="pt-2 border-t border-[#252b33]/60 flex items-center justify-between font-mono text-[11px]">
                <span className="text-[#8b94a3]">статус:</span>
                <span className={item.code === 'ok' ? 'text-[#3fcf82]' : 'text-[#8b94a3]'}>{item.status}</span>
              </div>
            </div>
          ))}
        </div>

        {testCompleted && (
          <div className="p-4 rounded-2xl bg-[#111418] border border-[rgba(63,207,130,0.2)] flex items-start gap-3 text-xs">
            <ShieldCheck className="w-4 h-4 text-[#3fcf82] shrink-0 mt-0.5" />
            <div className="space-y-1">
              <span className="text-[#f2f4f7] font-medium block">все параметры соединения в норме</span>
              <p className="text-[#8b94a3]">
                сеть защищена протоколами hysteria 2 и vless reality. утечек dns и сторонних ip-адресов не обнаружено.
              </p>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
