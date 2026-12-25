import React, { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { ShieldCheck, Zap, Globe, Send, ArrowRight, Terminal } from 'lucide-react';
import { Badge } from '@/components/ui/badge';

const SIMULATION_TARGETS = [
  {
    id: 'banks',
    name: 'сбербанк · госуслуги · т-банк',
    category: 'рф сервисы',
    icon: ShieldCheck,
    routeType: 'direct',
    routeLabel: 'прямой домашний канал',
    routeBadge: 'прямой сплит',
    routeBadgeVariant: 'emerald',
    gateway: 'локальный провайдер (москва)',
    protocol: 'direct tcp/udp · без vpn',
    encryption: 'прямое tls-соединение банка',
    latency: '4 мс',
    speed: '100% домашняя',
    loss: '0%',
    statusText: 'нативный ip-адрес, вход в банк без смс-проверок и капч',
    pathNodes: ['ваш компьютер', 'openflux сплит', 'локальный провайдер', 'сервера сбер / т-банк']
  },
  {
    id: 'youtube',
    name: 'youtube 4k 60fps · видео',
    category: 'стриминг',
    icon: Zap,
    routeType: 'tunnel',
    routeLabel: 'hysteria 2 udp-quic',
    routeBadge: 'anti-trottling',
    routeBadgeVariant: 'cyan',
    gateway: 'амстердам (европейский узел)',
    protocol: 'hysteria 2 brutal · quic udp',
    encryption: 'tls 1.3 / chacha20-poly1305',
    latency: '18 мс',
    speed: '84–120 мбит/с',
    loss: '0% (устойчив к 30% потерям)',
    statusText: 'обход троттлинга тспу, мгновенный старт видео в 4k',
    pathNodes: ['ваш компьютер', 'openflux сплит', 'шлюз nl (амстердам)', 'google cdn']
  },
  {
    id: 'ai',
    name: 'chatgpt · claude · gemini',
    category: 'ai сервисы',
    icon: Globe,
    routeType: 'tunnel',
    routeLabel: 'vless reality stealth',
    routeBadge: 'tls 1.3 reality',
    routeBadgeVariant: 'default',
    gateway: 'хельсинки (европейский узел)',
    protocol: 'vless reality tcp · sni spoofing',
    encryption: 'настоящий сертификат доверенного сайта',
    latency: '16 мс',
    speed: 'до 1 гбит/с',
    loss: '0%',
    statusText: 'чистый европейский ip, доступ ко всем моделям без блокировок',
    pathNodes: ['ваш компьютер', 'openflux сплит', 'шлюз fi (хельсинки)', 'openai / anthropic / google']
  },
  {
    id: 'telegram',
    name: 'telegram мессенджер',
    category: 'мессенджер',
    icon: Send,
    routeType: 'mtproto',
    routeLabel: 'выделенный mtproto прокси',
    routeBadge: 'ee secret',
    routeBadgeVariant: 'outline',
    gateway: 'выделенный telegram прокси',
    protocol: 'mtproto proxy (секрет ee)',
    encryption: 'криптографический секрет telegram',
    latency: '22 мс',
    speed: 'до 1 гбит/с',
    loss: '0%',
    statusText: 'работает внутри telegram 24/7 отдельно от основного vpn, не сажает батарею',
    pathNodes: ['приложение telegram', 'шлюз mtproto (ee)', 'дата-центр telegram (dc4/dc5)']
  }
];

export default function RoutingSimulator() {
  const [selectedTarget, setSelectedTarget] = useState(SIMULATION_TARGETS[0]);

  return (
    <div className="rounded-3xl border border-[#252b33] bg-[#1a1e24] overflow-hidden shadow-sm">
      {/* Top Header Bar */}
      <div className="px-4 sm:px-6 py-4 border-b border-[#252b33] bg-[#111418]/60 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <Terminal className="w-4 h-4 text-[#38bdf8]" strokeWidth={1.75} />
          <span className="font-mono text-xs text-[#f2f4f7] font-medium">симулятор умной маршрутизации</span>
          <span className="text-[11px] font-mono text-[#8b94a3] hidden sm:inline">· live packet routing engine</span>
        </div>
        <div className="flex items-center gap-2 text-xs font-mono tabular-nums text-[#8b94a3]">
          <span className="w-1.5 h-1.5 rounded-full bg-[#3fcf82]" />
          <span>движок openflux активен</span>
        </div>
      </div>

      <div className="p-3 sm:p-6 md:p-8 space-y-6">
        <div>
          <span className="text-xs font-mono text-[#8b94a3] block mb-2">выберите целевой сервис для проверки маршрута:</span>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
            {SIMULATION_TARGETS.map((target) => {
              const Icon = target.icon;
              const active = selectedTarget.id === target.id;
              return (
                <button
                  key={target.id}
                  onClick={() => setSelectedTarget(target)}
                  className={`p-3.5 rounded-2xl border text-left transition-[background-color,border-color] duration-150 flex items-start gap-3 ${
                    active
                      ? 'bg-[#232830] border-[#38bdf8]/40 text-[#f2f4f7] shadow-sm'
                      : 'bg-[#1a1e24] border-[#252b33] text-[#8b94a3] hover:border-[rgba(242,244,247,0.15)] hover:text-[#f2f4f7]'
                  }`}
                >
                  <Icon className={`w-4 h-4 shrink-0 mt-0.5 ${active ? 'text-[#38bdf8]' : 'text-[#8b94a3]'}`} strokeWidth={1.5} />
                  <div className="min-w-0">
                    <div className="text-xs font-medium truncate">{target.name}</div>
                    <div className="text-[11px] font-mono text-[#8b94a3] mt-0.5">{target.category}</div>
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* Dynamic Route Visualizer Board */}
        <AnimatePresence mode="wait">
          <motion.div
            key={selectedTarget.id}
            initial={{ opacity: 0, transform: 'translateY(6px)' }}
            animate={{ opacity: 1, transform: 'translateY(0px)' }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="p-3 sm:p-5 md:p-6 rounded-2xl border border-[#252b33] bg-[#111418] space-y-6"
          >
            {/* Target Header */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-[#252b33] pb-4">
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium text-[#f2f4f7]">{selectedTarget.name}</span>
                  <Badge variant={selectedTarget.routeBadgeVariant}>{selectedTarget.routeBadge}</Badge>
                </div>
                <p className="text-xs text-[#8b94a3] mt-1">{selectedTarget.statusText}</p>
              </div>
              <div className="text-right sm:shrink-0">
                <span className="text-xs font-mono text-[#8b94a3] block">тип канала</span>
                <span className="text-xs font-mono text-[#f2f4f7] font-medium">{selectedTarget.routeLabel}</span>
              </div>
            </div>

            {/* Interactive Flow Nodes */}
            <div className="space-y-2">
              <span className="text-[11px] font-mono text-[#8b94a3] uppercase tracking-wider block">трассировка пакета</span>
              <div className="grid grid-cols-1 lg:grid-cols-4 gap-2 text-xs font-mono">
                {selectedTarget.pathNodes.map((node, idx) => (
                  <div
                    key={idx}
                    className="route-hop relative overflow-hidden p-3 rounded-xl bg-[#1a1e24] border border-[#252b33] flex items-center justify-between gap-2"
                    style={{ '--hop-delay': `${idx * 220}ms` }}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="text-[11px] text-[#8b94a3] font-mono">{String(idx + 1).padStart(2, '0')}</span>
                      <span className="text-[#f2f4f7] break-words text-xs">{node}</span>
                    </div>
                    {idx < selectedTarget.pathNodes.length - 1 && (
                      <ArrowRight className="w-3.5 h-3.5 text-[#38bdf8] shrink-0 max-lg:rotate-90" />
                    )}
                  </div>
                ))}
              </div>
            </div>

            {/* Telemetry Metrics Grid */}
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 pt-2 text-xs font-mono tabular-nums">
              <div className="p-3 rounded-xl bg-[#1a1e24] border border-[#252b33] space-y-1 min-w-0">
                <span className="text-[11px] text-[#8b94a3] block">задержка (ping)</span>
                <span className="text-sm font-medium text-[#3fcf82]">{selectedTarget.latency}</span>
              </div>
              <div className="p-3 rounded-xl bg-[#1a1e24] border border-[#252b33] space-y-1 min-w-0">
                <span className="text-[11px] text-[#8b94a3] block">транспорт</span>
                <span className="text-xs text-[#f2f4f7] break-words block">{selectedTarget.protocol}</span>
              </div>
              <div className="p-3 rounded-xl bg-[#1a1e24] border border-[#252b33] space-y-1 min-w-0">
                <span className="text-[11px] text-[#8b94a3] block">выходной узел</span>
                <span className="text-xs text-[#f2f4f7] break-words block">{selectedTarget.gateway}</span>
              </div>
              <div className="p-3 rounded-xl bg-[#1a1e24] border border-[#252b33] space-y-1 min-w-0">
                <span className="text-[11px] text-[#8b94a3] block">скорость</span>
                <span className="text-sm font-medium text-[#38bdf8]">{selectedTarget.speed}</span>
              </div>
            </div>
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  );
}
