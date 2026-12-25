import React, { useState } from 'react';
import { Globe, ShieldCheck, ChevronRight, Check, X, Send, ExternalLink } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Table, TableHeader, TableBody, TableHead, TableRow, TableCell } from '@/components/ui/table';
import PageHero from '../components/PageHero';
import { ARCH_LAYERS, EDGE_NODES } from '../data/siteData';

export default function NetworkPage({ onNavigate }) {
  const [selectedArchLayer, setSelectedArchLayer] = useState('protocols');
  const [splitActiveScenario, setSplitActiveScenario] = useState('direct');

  const currentLayer = ARCH_LAYERS.find((l) => l.id === selectedArchLayer) || ARCH_LAYERS[0];

  return (
    <div>
      <PageHero
        scene="waveguide"
        title="сеть и протоколы маршрутизации"
        description="адаптивный транспортный стек обходит троттлинг тспу, а раздельное туннелирование направляет российские банки и госуслуги напрямую"
      />

      <div className="max-w-[1200px] mx-auto px-4 sm:px-6 py-10 sm:py-20 space-y-14 sm:space-y-24">
        {/* Interactive Split-Tunneling */}
        <section className="space-y-8">
          <div className="flex flex-col md:flex-row md:items-end justify-between gap-6">
            <div className="max-w-xl space-y-2">
              <h2 className="font-sans text-[clamp(22px,6.1vw,26px)] max-sm:text-balance sm:text-[32px] font-medium tracking-tight text-[#f2f4f7] lowercase leading-[1.18]">
                банки напрямую, медиа через туннель
              </h2>
              <p className="text-[15px] text-[#8b94a3]">
                сравните поведение сети в трёх режимах маршрутизации
              </p>
            </div>

            <Tabs value={splitActiveScenario} onValueChange={setSplitActiveScenario}>
              <TabsList className="mobile-tabs">
                <TabsTrigger value="direct">умный сплит<span className="max-sm:hidden">&nbsp;deytt</span></TabsTrigger>
                <TabsTrigger value="full">обычный vpn</TabsTrigger>
                <TabsTrigger value="blocked">без защиты</TabsTrigger>
              </TabsList>
            </Tabs>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <Card className="p-4 sm:p-6 space-y-5">
              <div className="flex flex-wrap gap-2 items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <ShieldCheck className="w-4 h-4 text-[#8b94a3]" strokeWidth={1.5} />
                  <h3 className="text-base font-medium text-[#f2f4f7]">российские сервисы и банки</h3>
                </div>
                <Badge variant={splitActiveScenario === 'direct' ? 'emerald' : splitActiveScenario === 'full' ? 'destructive' : 'outline'}>
                  {splitActiveScenario === 'direct' ? 'прямой канал' : splitActiveScenario === 'full' ? 'через зарубежный ip' : 'прямой'}
                </Badge>
              </div>

              <p className="text-xs text-[#8b94a3]">
                сбербанк, госуслуги, т-банк, озон, wildberries, кинопоиск
              </p>

              <div className="divide-y divide-[#252b33]/60 border-t border-[#252b33]/60 text-xs font-mono tabular-nums">
                <div className="py-2.5 flex flex-wrap gap-1 justify-between">
                  <span className="text-[#8b94a3]">маршрут</span>
                  <span className="text-[#f2f4f7]">{splitActiveScenario === 'full' ? 'европейский шлюз' : 'локальный провайдер'}</span>
                </div>
                <div className="py-2.5 flex flex-wrap gap-1 justify-between">
                  <span className="text-[#8b94a3]">внешний ip</span>
                  <span className="text-[#f2f4f7]">{splitActiveScenario === 'full' ? 'зарубежный (капчи)' : 'домашний адрес'}</span>
                </div>
                <div className="py-2.5 flex flex-wrap gap-1 justify-between">
                  <span className="text-[#8b94a3]">добавочный пинг</span>
                  <span className={splitActiveScenario === 'full' ? 'text-[#ff5f68]' : 'text-[#3fcf82]'}>
                    {splitActiveScenario === 'full' ? '+65 мс' : '0 мс'}
                  </span>
                </div>
              </div>
            </Card>

            <Card className="p-4 sm:p-6 space-y-5">
              <div className="flex flex-wrap gap-2 items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <Globe className="w-4 h-4 text-[#8b94a3]" strokeWidth={1.5} />
                  <h3 className="text-base font-medium text-[#f2f4f7]">международные сервисы и ai</h3>
                </div>
                <Badge variant={splitActiveScenario === 'blocked' ? 'destructive' : 'cyan'}>
                  {splitActiveScenario === 'blocked' ? 'блокировка тспу' : 'шифрованный туннель'}
                </Badge>
              </div>

              <p className="text-xs text-[#8b94a3]">
                youtube 4k, chatgpt, claude, discord, instagram, x
              </p>

              <div className="divide-y divide-[#252b33]/60 border-t border-[#252b33]/60 text-xs font-mono tabular-nums">
                <div className="py-2.5 flex flex-wrap gap-1 justify-between">
                  <span className="text-[#8b94a3]">транспорт</span>
                  <span className="text-[#f2f4f7]">{splitActiveScenario === 'blocked' ? 'прямое соединение' : 'hysteria 2 / vless reality'}</span>
                </div>
                <div className="py-2.5 flex flex-wrap gap-1 justify-between">
                  <span className="text-[#8b94a3]">фильтрация</span>
                  <span className={splitActiveScenario === 'blocked' ? 'text-[#ff5f68]' : 'text-[#3fcf82]'}>
                    {splitActiveScenario === 'blocked' ? 'троттлинг до 128 кбит/с' : 'без ограничений'}
                  </span>
                </div>
                <div className="py-2.5 flex flex-wrap gap-1 justify-between">
                  <span className="text-[#8b94a3]">воспроизведение</span>
                  <span className={splitActiveScenario === 'blocked' ? 'text-[#ff5f68]' : 'text-[#3fcf82]'}>
                    {splitActiveScenario === 'blocked' ? 'буферизация 144p' : '4k 60fps'}
                  </span>
                </div>
              </div>
            </Card>
          </div>
        </section>

        {/* 4-Layer Architecture Explorer */}
        <section className="space-y-8 cv-auto">
          <div className="max-w-2xl space-y-2">
            <h2 className="font-sans text-[clamp(22px,6.1vw,26px)] max-sm:text-balance sm:text-[32px] font-medium tracking-tight text-[#f2f4f7] lowercase leading-[1.18]">
              четыре уровня защиты и стабильности
            </h2>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
            <div className="lg:col-span-4 space-y-1.5">
              {ARCH_LAYERS.map((layer) => {
                const Icon = layer.icon;
                const active = selectedArchLayer === layer.id;
                return (
                  <button
                    key={layer.id}
                    onClick={() => setSelectedArchLayer(layer.id)}
                    className={`w-full text-left px-4 py-3.5 rounded-xl border transition-[background-color,border-color] duration-150 flex items-center justify-between gap-3 ${
                      active
                        ? 'bg-[#232830] border-[#38bdf8]/40 text-[#f2f4f7]'
                        : 'bg-[#1a1e24] border-[#252b33] text-[#8b94a3] hover:border-[rgba(242,244,247,0.15)] hover:text-[#f2f4f7]'
                    }`}
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <span className="w-5 shrink-0 font-mono text-xs text-[#8b94a3] tabular-nums">{layer.num}</span>
                      <Icon className="w-4 h-4 shrink-0 text-[#8b94a3]" strokeWidth={1.5} />
                      <span className="text-sm font-medium break-words">{layer.title}</span>
                    </div>
                    <ChevronRight className={`w-4 h-4 shrink-0 ${active ? 'text-[#38bdf8]' : 'text-[#8b94a3]'}`} strokeWidth={1.5} />
                  </button>
                );
              })}
            </div>

            <Card className="lg:col-span-8 p-6 space-y-6">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-[#252b33] pb-5">
                <div>
                  <span className="text-xs font-mono text-[#8b94a3] tabular-nums">уровень {currentLayer.num}</span>
                  <h3 className="text-xl font-medium text-[#f2f4f7] mt-0.5">{currentLayer.title}</h3>
                </div>
                <Badge variant="cyan">{currentLayer.tag}</Badge>
              </div>

              <p className="text-sm text-[#8b94a3] leading-relaxed">{currentLayer.desc}</p>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                {currentLayer.specs.map((spec, idx) => (
                  <div key={idx} className="p-4 rounded-xl border border-[#252b33] bg-[#111418] space-y-2.5">
                    <h4 className="text-xs font-medium text-[#f2f4f7]">{spec.name}</h4>
                    <ul className="space-y-1.5">
                      {spec.points.map((p, pIdx) => (
                        <li key={pIdx} className="text-xs text-[#8b94a3] flex items-start gap-2 leading-snug">
                          <span className="text-[#38bdf8] leading-none mt-0.5">·</span>
                          <span>{p}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 pt-4 border-t border-[#252b33]">
                {currentLayer.metrics.map((m, idx) => (
                  <div key={idx} className="space-y-1">
                    <span className="text-xs text-[#8b94a3] block">{m.label}</span>
                    <span className="text-xs font-mono text-[#f2f4f7] tabular-nums">{m.value}</span>
                  </div>
                ))}
              </div>
            </Card>
          </div>
        </section>

        {/* Brand Insert: Dedicated MTProto Proxy for Telegram Showcase */}
        <section className="p-6 md:p-8 rounded-3xl border border-[#252b33] bg-[#1a1e24] space-y-6 shadow-sm cv-auto">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
            <div className="space-y-2 max-w-2xl">
              <div className="flex items-center gap-2 text-xs font-mono text-[#8b94a3]">
                <Send className="w-4 h-4 text-[#38bdf8]" strokeWidth={1.5} />
                <span>фирменный mtproto прокси с префиксом ee</span>
              </div>
              <h3 className="font-sans text-[22px] sm:text-[26px] font-medium text-[#f2f4f7] lowercase">
                связь в telegram всегда онлайн без включения vpn
              </h3>
              <p className="text-sm text-[#8b94a3] leading-relaxed">
                персональный криптографический прокси активируется в 1 клик и работает в фоновом режиме на ios, android и windows.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3 shrink-0">
              <Button onClick={() => onNavigate?.('/cabinet')} className="gap-2">
                <Send className="w-4 h-4" />
                получить в кабинете
              </Button>
              <Button
                variant="outline"
                onClick={() => window.open('https://t.me/deyttbot', '_blank', 'noopener,noreferrer')}
                className="text-xs font-mono gap-1.5"
              >
                <span>открыть @deyttbot</span>
                <ExternalLink className="w-3.5 h-3.5" />
              </Button>
            </div>
          </div>

          <div className="p-4 rounded-xl bg-[#111418] border border-[#252b33] font-mono text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-[#8b94a3]">
            <span className="break-words">узлы: nl · de · fi · ru · порт 2053 · fake-tls (front.deytt.space)</span>
            <span className="text-[#3fcf82] font-medium shrink-0">персональные ключи в кабинете и @deyttbot</span>
          </div>
        </section>

        {/* Protocol Matrix Table */}
        <section className="space-y-8 cv-auto">
          <div className="max-w-2xl space-y-2">
            <h2 className="font-sans text-[clamp(22px,6.1vw,26px)] max-sm:text-balance sm:text-[32px] font-medium tracking-tight text-[#f2f4f7] lowercase leading-[1.18]">
              почему классические vpn перестали работать
            </h2>
          </div>

          <Table className="mobile-comparison">
            <TableHeader>
              <TableRow>
                <TableHead className="w-[26%]">параметр</TableHead>
                <TableHead className="w-[37%]">openvpn / обычный wireguard</TableHead>
                <TableHead className="w-[37%] text-[#f2f4f7]">стек deytt./connect</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {[
                {
                  param: 'обход тспу и dpi',
                  bad: 'блокируются по статичным сигнатурам рукопожатия',
                  good: 'маскировка под обычный https/http3 трафик (tls 1.3 reality и quic)',
                },
                {
                  param: 'скорость при потерях пакетов',
                  bad: 'резкое падение битрейта и разрывы на мобильном интернете',
                  good: 'hysteria 2 brutal сохраняет полную скорость при 30% потерях',
                },
                {
                  param: 'банки и госуслуги',
                  bad: 'требуется ручное отключение vpn или постоянные капчи',
                  good: 'российские сервисы автоматически идут напрямую с домашним ip',
                },
                {
                  param: 'работа telegram',
                  bad: 'зависит от основного туннеля и расходует заряд',
                  good: 'выделенный персональный mtproto прокси с секретом ee',
                },
                {
                  param: 'журналы на серверах',
                  bad: 'часто сохраняются на дисках дата-центра',
                  good: 'логи подключений и ip отключены, считаются только байты',
                },
              ].map((row, idx) => (
                <TableRow key={idx}>
                  <TableCell className="font-medium text-[#f2f4f7]">{row.param}</TableCell>
                  <TableCell data-label="openvpn / обычный wireguard" className="text-[#8b94a3]">
                    <div className="flex items-start gap-2.5">
                      <X className="w-4 h-4 text-[#ff5f68] shrink-0 mt-0.5" strokeWidth={1.5} />
                      <span>{row.bad}</span>
                    </div>
                  </TableCell>
                  <TableCell data-label="стек deytt./connect" className="text-[#f2f4f7]">
                    <div className="flex items-start gap-2.5">
                      <Check className="w-4 h-4 text-[#3fcf82] shrink-0 mt-0.5" strokeWidth={1.5} />
                      <span>{row.good}</span>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </section>

        {/* Active Edge Nodes Table */}
        <section className="space-y-6 cv-auto">
          <div className="max-w-2xl space-y-2">
            <h2 className="font-sans text-[24px] sm:text-[28px] font-medium tracking-tight text-[#f2f4f7] lowercase leading-[1.18]">
              текущая география серверов
            </h2>
          </div>

          <Table className="mobile-comparison node-comparison">
            <TableHeader>
              <TableRow>
                <TableHead>код</TableHead>
                <TableHead>локация</TableHead>
                <TableHead>основной транспорт</TableHead>
                <TableHead>канал</TableHead>
                <TableHead>нагрузка</TableHead>
                <TableHead>задержка</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {EDGE_NODES.map((node) => (
                <TableRow key={node.code} className="tabular-nums">
                  <TableCell className="font-mono text-[#8b94a3]">{node.code}</TableCell>
                  <TableCell className="font-medium text-[#f2f4f7]">{node.city}</TableCell>
                  <TableCell data-label="транспорт" className="font-mono text-xs text-[#8b94a3]">{node.protocol}</TableCell>
                  <TableCell data-label="канал" className="font-mono text-xs text-[#8b94a3]">{node.uplink}</TableCell>
                  <TableCell data-label="нагрузка" className="font-mono text-xs text-[#8b94a3]">{node.load}</TableCell>
                  <TableCell data-label="задержка" className="font-mono text-xs text-[#3fcf82]">{node.ping} мс</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </section>
      </div>
    </div>
  );
}
