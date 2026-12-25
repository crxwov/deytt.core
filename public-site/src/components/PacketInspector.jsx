import React, { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { X, Check, Zap, Layers } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';

export default function PacketInspector() {
  const [activeTab, setActiveTab] = useState('awg');

  return (
    <div className="rounded-3xl border border-[#252b33] bg-[#1a1e24] overflow-hidden shadow-sm">
      {/* Top Header */}
      <div className="px-4 sm:px-6 py-4 border-b border-[#252b33] bg-[#111418]/60 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <Layers className="w-4 h-4 text-[#38bdf8]" strokeWidth={1.75} />
          <span className="font-mono text-xs text-[#f2f4f7] font-medium">инспектор анти-тспу сигнатур</span>
          <span className="text-[11px] font-mono text-[#8b94a3] hidden lg:inline">· packet structure analysis</span>
        </div>
        <Tabs value={activeTab} onValueChange={setActiveTab}>
          <TabsList className="h-8 mobile-tabs">
            <TabsTrigger value="awg" className="text-xs px-2.5 py-1"><span className="hidden sm:inline">wireguard vs&nbsp;</span>awg</TabsTrigger>
            <TabsTrigger value="hysteria" className="text-xs px-2.5 py-1">hysteria 2<span className="hidden sm:inline">&nbsp;quic</span></TabsTrigger>
            <TabsTrigger value="reality" className="text-xs px-2.5 py-1">vless<span className="hidden sm:inline">&nbsp;reality</span></TabsTrigger>
          </TabsList>
        </Tabs>
      </div>

      <div className="p-3 sm:p-6 md:p-8 space-y-6">
        <AnimatePresence mode="wait">
          {activeTab === 'awg' && (
            <motion.div
              key="awg"
              initial={{ opacity: 0, transform: 'translateY(6px)' }}
              animate={{ opacity: 1, transform: 'translateY(0px)' }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.18 }}
              className="grid grid-cols-1 md:grid-cols-2 gap-5"
            >
              {/* Legacy WireGuard */}
              <div className="p-3 sm:p-5 rounded-2xl border border-[rgba(255,95,104,0.2)] bg-[#111418] space-y-4">
                <div className="flex flex-wrap gap-2 items-center justify-between">
                  <div className="flex items-center gap-2">
                    <X className="w-4 h-4 text-[#ff5f68]" strokeWidth={1.75} />
                    <span className="text-sm font-medium text-[#f2f4f7]">стандартный wireguard</span>
                  </div>
                  <Badge variant="destructive">блокируется тспу</Badge>
                </div>

                <p className="text-xs text-[#8b94a3] leading-relaxed">
                  пакет рукопожатия имеет фиксированный байт типа 0x01 и длину 148 байт. фильтры тспу мгновенно детектируют его и отправляют rst.
                </p>

                <div className="p-3 rounded-xl bg-[#1a1e24] font-mono text-[11px] text-[#8b94a3] space-y-1">
                  <div className="text-[#ff5f68] font-medium">// сигнатура handshake в tcpdump:</div>
                  <div className="text-[#f2f4f7]">0000: <span className="text-[#ff5f68] font-bold">01</span> 00 00 00 28 a1 9b fc ... [148 bytes fixed]</div>
                  <div className="text-[#8b94a3]">результат: <span className="text-[#ff5f68]">drop / handshake timeout</span></div>
                </div>
              </div>

              {/* AmneziaWG Obfuscated */}
              <div className="p-3 sm:p-5 rounded-2xl border border-[rgba(63,207,130,0.2)] bg-[#111418] space-y-4">
                <div className="flex flex-wrap gap-2 items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Check className="w-4 h-4 text-[#3fcf82]" strokeWidth={1.75} />
                    <span className="text-sm font-medium text-[#f2f4f7]">стек deytt amneziawg</span>
                  </div>
                  <Badge variant="emerald">обход сигнатур</Badge>
                </div>

                <p className="text-xs text-[#8b94a3] leading-relaxed">
                  заголовки рандомизированы параметрами jc, jmin, jmax, s1, s2. пакет выглядит как неструктурированный шум и проходит сквозь белые списки.
                </p>

                <div className="p-3 rounded-xl bg-[#1a1e24] font-mono text-[11px] text-[#8b94a3] space-y-1">
                  <div className="text-[#3fcf82] font-medium">// рандомизированный заголовок:</div>
                  <div className="text-[#f2f4f7]">0000: <span className="text-[#3fcf82] font-bold">7b e4 f9 12</span> a0 dc 88 41 ... [random padding]</div>
                  <div className="text-[#8b94a3]">результат: <span className="text-[#3fcf82]">соединение установлено (0 мс потерь)</span></div>
                </div>
              </div>
            </motion.div>
          )}

          {activeTab === 'hysteria' && (
            <motion.div
              key="hysteria"
              initial={{ opacity: 0, transform: 'translateY(6px)' }}
              animate={{ opacity: 1, transform: 'translateY(0px)' }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.18 }}
              className="grid grid-cols-1 md:grid-cols-2 gap-5"
            >
              {/* Legacy OpenVPN/TCP */}
              <div className="p-3 sm:p-5 rounded-2xl border border-[rgba(255,95,104,0.2)] bg-[#111418] space-y-4">
                <div className="flex flex-wrap gap-2 items-center justify-between">
                  <div className="flex items-center gap-2">
                    <X className="w-4 h-4 text-[#ff5f68]" strokeWidth={1.75} />
                    <span className="text-sm font-medium text-[#f2f4f7]">openvpn / tcp туннели</span>
                  </div>
                  <Badge variant="destructive">троттлинг 128 кбит/с</Badge>
                </div>

                <p className="text-xs text-[#8b94a3] leading-relaxed">
                  при потерях 5% пакетов на мобильном lte классический tcp сбрасывает скорость в ноль из-за ожидания подтверждений (head-of-line blocking).
                </p>

                <div className="p-3 rounded-xl bg-[#1a1e24] font-mono text-[11px] text-[#8b94a3] space-y-1">
                  <div className="text-[#ff5f68] font-medium">// поведение tcp congestion control:</div>
                  <div className="text-[#f2f4f7]">packet_loss: 8% -&gt; window halved -&gt; <span className="text-[#ff5f68]">speed: 64 kbps</span></div>
                  <div className="text-[#8b94a3]">статус youtube: <span className="text-[#ff5f68]">буферизация 144p</span></div>
                </div>
              </div>

              {/* Hysteria 2 UDP-QUIC */}
              <div className="p-3 sm:p-5 rounded-2xl border border-[rgba(56,189,248,0.25)] bg-[#111418] space-y-4">
                <div className="flex flex-wrap gap-2 items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Zap className="w-4 h-4 text-[#38bdf8]" strokeWidth={1.75} />
                    <span className="text-sm font-medium text-[#f2f4f7]">hysteria 2 brutal (quic)</span>
                  </div>
                  <Badge variant="cyan">полная скорость 4k</Badge>
                </div>

                <p className="text-xs text-[#8b94a3] leading-relaxed">
                  транспорт udp-quic маскируется под http/3 веб-трафик. алгоритм brutal игнорирует потери до 30% и удерживает заданную пропускную полосу.
                </p>

                <div className="p-3 rounded-xl bg-[#1a1e24] font-mono text-[11px] text-[#8b94a3] space-y-1">
                  <div className="text-[#38bdf8] font-medium">// алгоритм brutal congestion:</div>
                  <div className="text-[#f2f4f7]">packet_loss: 25% -&gt; aggressive push -&gt; <span className="text-[#38bdf8]">speed: 84 mbps</span></div>
                  <div className="text-[#8b94a3]">статус youtube: <span className="text-[#3fcf82]">4k 60fps без задержек</span></div>
                </div>
              </div>
            </motion.div>
          )}

          {activeTab === 'reality' && (
            <motion.div
              key="reality"
              initial={{ opacity: 0, transform: 'translateY(6px)' }}
              animate={{ opacity: 1, transform: 'translateY(0px)' }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.18 }}
              className="grid grid-cols-1 md:grid-cols-2 gap-5"
            >
              {/* Standard Shadowsocks / Plain TLS */}
              <div className="p-3 sm:p-5 rounded-2xl border border-[rgba(255,95,104,0.2)] bg-[#111418] space-y-4">
                <div className="flex flex-wrap gap-2 items-center justify-between">
                  <div className="flex items-center gap-2">
                    <X className="w-4 h-4 text-[#ff5f68]" strokeWidth={1.75} />
                    <span className="text-sm font-medium text-[#f2f4f7]">самоподписанный tls / ss</span>
                  </div>
                  <Badge variant="destructive">активный пробинг</Badge>
                </div>

                <p className="text-xs text-[#8b94a3] leading-relaxed">
                  роскомнадзор отправляет тестовые запросы (active probing) на неизвестный ip с самоподписанным сертификатом и блокирует сервер в течение суток.
                </p>

                <div className="p-3 rounded-xl bg-[#1a1e24] font-mono text-[11px] text-[#8b94a3] space-y-1">
                  <div className="text-[#ff5f68] font-medium">// active probe ответ:</div>
                  <div className="text-[#f2f4f7]">sni: vpn.unknown.xyz -&gt; invalid cert -&gt; <span className="text-[#ff5f68]">ip blacklisted</span></div>
                  <div className="text-[#8b94a3]">время жизни ip: <span className="text-[#ff5f68]">менее 24 часов</span></div>
                </div>
              </div>

              {/* VLESS Reality Stealth */}
              <div className="p-3 sm:p-5 rounded-2xl border border-[rgba(242,244,247,0.15)] bg-[#111418] space-y-4">
                <div className="flex flex-wrap gap-2 items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Check className="w-4 h-4 text-[#3fcf82]" strokeWidth={1.75} />
                    <span className="text-sm font-medium text-[#f2f4f7]">vless reality стелс</span>
                  </div>
                  <Badge variant="default">нулевой след</Badge>
                </div>

                <p className="text-xs text-[#8b94a3] leading-relaxed">
                  клиент перенаправляет чужие проверочные запросы на реальный сайт (google/apple). внешне сервер неотличим от официального веб-сервера.
                </p>

                <div className="p-3 rounded-xl bg-[#1a1e24] font-mono text-[11px] text-[#8b94a3] space-y-1">
                  <div className="text-[#3fcf82] font-medium">// проверка тспу:</div>
                  <div className="text-[#f2f4f7]">sni: google.com -&gt; valid tls 1.3 cert -&gt; <span className="text-[#3fcf82]">probe passed</span></div>
                  <div className="text-[#8b94a3]">время жизни ip: <span className="text-[#3fcf82]">бессрочно</span></div>
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}
