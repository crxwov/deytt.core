import React, { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Download, Monitor, Smartphone, Terminal, Copy, Check, Radio, Zap, Shield, Globe, ExternalLink, RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';

import desktopImg from '../../assets/connect-desktop-current-20261103.png';
import androidImg from '../../assets/connect-android-current-20261103.png';

const GATEWAYS = [
  { code: 'nl', city: 'амстердам', ping: 18, protocol: 'hysteria 2', speed: '92 мбит/с' },
  { code: 'fi', city: 'хельсинки', ping: 16, protocol: 'amneziawg', speed: '88 мбит/с' },
  { code: 'de', city: 'франкфурт', ping: 24, protocol: 'vless reality', speed: '74 мбит/с' },
  { code: 'it', city: 'милан', ping: 32, protocol: 'trojan cdn', speed: '68 мбит/с' },
  { code: 'ru', city: 'москва (direct)', ping: 4, protocol: 'прямой сплит', speed: '980 мбит/с' },
];

export default function ClientShowcaseWindow({ className = '' }) {
  const [activeTab, setActiveTab] = useState('windows'); // 'windows' | 'android' | 'gateways'
  const [selectedGateway, setSelectedGateway] = useState('de');
  const [isConnected, setIsConnected] = useState(true);
  const [isMeasuring, setIsMeasuring] = useState(false);
  const [measuredSpeed, setMeasuredSpeed] = useState(74);
  const [copiedCli, setCopiedCli] = useState(false);

  const cliCommand = 'winget install Deytt.Connect';

  const copyCli = () => {
    navigator.clipboard.writeText(cliCommand);
    setCopiedCli(true);
    setTimeout(() => setCopiedCli(false), 2000);
  };

  const handleRefreshSpeed = () => {
    setIsMeasuring(true);
    setTimeout(() => {
      const activeG = GATEWAYS.find((g) => g.code === selectedGateway) || GATEWAYS[2];
      setMeasuredSpeed(parseInt(activeG.speed, 10) + Math.floor(Math.random() * 8) - 4);
      setIsMeasuring(false);
    }, 800);
  };

  const currentGw = GATEWAYS.find((g) => g.code === selectedGateway) || GATEWAYS[2];

  return (
    <div className={`space-y-6 ${className}`}>
      {/* Outer Dark Window Frame (Image 2 Replica) */}
      <div className="rounded-2xl sm:rounded-3xl border border-[#252b33] bg-[#0d1015] shadow-[0_24px_64px_rgba(0,0,0,0.65)] overflow-hidden">
        {/* Top Window Chrome */}
        <div className="px-4 sm:px-6 py-3.5 border-b border-[#252b33] bg-[#111418] flex flex-wrap items-center justify-between gap-3">
          {/* Traffic dots + Title */}
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-1.5" aria-hidden="true">
              <span className="w-2.5 h-2.5 rounded-full bg-[#252b33] inline-block" />
              <span className="w-2.5 h-2.5 rounded-full bg-[#252b33] inline-block" />
              <span className="w-2.5 h-2.5 rounded-full bg-[#252b33] inline-block" />
            </div>
            <div className="flex items-center gap-2 font-mono text-xs text-[#8b94a3]">
              <span className="text-[#f2f4f7] font-medium">deytt./connect</span>
              <span>·</span>
              <span className="text-[#38bdf8]">v0.11.118</span>
            </div>
          </div>

          {/* Segmented Control Tabs */}
          <div className="flex items-center p-0.5 rounded-xl bg-[#161a20] border border-[#252b33] text-xs">
            <button
              onClick={() => setActiveTab('windows')}
              className={`px-3 py-1.5 rounded-lg transition-all duration-150 font-medium ${
                activeTab === 'windows'
                  ? 'bg-[#232830] text-[#f2f4f7] shadow-sm'
                  : 'text-[#8b94a3] hover:text-[#f2f4f7]'
              }`}
            >
              windows клиент
            </button>
            <button
              onClick={() => setActiveTab('android')}
              className={`px-3 py-1.5 rounded-lg transition-all duration-150 font-medium ${
                activeTab === 'android'
                  ? 'bg-[#232830] text-[#f2f4f7] shadow-sm'
                  : 'text-[#8b94a3] hover:text-[#f2f4f7]'
              }`}
            >
              android клиент
            </button>
            <button
              onClick={() => setActiveTab('gateways')}
              className={`px-3 py-1.5 rounded-lg transition-all duration-150 font-medium ${
                activeTab === 'gateways'
                  ? 'bg-[#232830] text-[#f2f4f7] shadow-sm'
                  : 'text-[#8b94a3] hover:text-[#f2f4f7]'
              }`}
            >
              шлюзы и пинг
            </button>
          </div>
        </div>

        {/* Frame Body: Left Sidebar + Right Stage */}
        <div className="p-4 sm:p-6 grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
          {/* Left Sidebar: Network State & Gateway Cards */}
          <div className="lg:col-span-4 flex flex-col justify-between space-y-4">
            <div className="space-y-3">
              <div className="flex items-center justify-between text-xs">
                <span className="text-[#8b94a3]">состояние сети</span>
                <span className="font-mono text-[#3fcf82] flex items-center gap-1.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-[#3fcf82] animate-pulse" />5 шлюзов онлайн
                </span>
              </div>

              {/* 5 Gateway Cards */}
              <div className="space-y-2">
                {GATEWAYS.map((gw) => {
                  const isSelected = selectedGateway === gw.code;
                  return (
                    <button
                      key={gw.code}
                      onClick={() => {
                        setSelectedGateway(gw.code);
                        if (!isConnected) setIsConnected(true);
                      }}
                      className={`w-full text-left p-3 rounded-xl border transition-all duration-150 flex items-center justify-between ${
                        isSelected
                          ? 'border-[#38bdf8]/50 bg-[#1a232f] shadow-sm'
                          : 'border-[#252b33] bg-[#161a20] hover:border-[#38bdf8]/30 hover:bg-[#1a1e24]'
                      }`}
                    >
                      <div className="flex items-center gap-3">
                        <span className="font-mono text-xs text-[#8b94a3] w-5 uppercase">{gw.code}</span>
                        <div>
                          <div className="text-xs font-medium text-[#f2f4f7]">{gw.city}</div>
                          <div className="text-[10px] font-mono text-[#8b94a3]">{gw.protocol}</div>
                        </div>
                      </div>
                      <div className="font-mono text-xs text-[#3fcf82] tabular-nums">
                        {gw.ping} мс
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Bottom Meta Badges */}
            <div className="pt-3 border-t border-[#252b33] flex items-center justify-between text-[11px] font-mono text-[#8b94a3]">
              <span>open source · mit</span>
              <span>no-log шлюзы</span>
            </div>
          </div>

          {/* Right Stage: Interactive Showcase */}
          <div className="lg:col-span-8 flex flex-col justify-between">
            <AnimatePresence mode="wait">
              {activeTab === 'windows' && (
                <motion.div
                  key="windows"
                  initial={{ opacity: 0, scale: 0.98 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0, scale: 0.98 }}
                  transition={{ duration: 0.2 }}
                  className="space-y-4"
                >
                  {/* Windows Client Preview Frame */}
                  <div className="relative rounded-2xl overflow-hidden border border-[#252b33] bg-[#07090e] shadow-inner group">
                    <img
                      src={desktopImg}
                      alt="интерфейс windows-клиента deytt./connect с webgl-атласом"
                      className="w-full h-auto block object-cover max-h-[460px]"
                    />

                    {/* Interactive Overlay HUD for Selected Gateway & Control */}
                    <div className="absolute top-4 right-4 sm:top-6 sm:right-6 max-w-[220px] p-3 rounded-xl border border-[#252b33] bg-[#111418]/90 backdrop-blur-md space-y-2.5 text-xs shadow-lg">
                      <div className="flex items-center justify-between">
                        <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full font-mono text-[10px] ${
                          isConnected ? 'bg-[#3fcf82]/10 text-[#3fcf82] border border-[#3fcf82]/20' : 'bg-red-500/10 text-red-400 border border-red-500/20'
                        }`}>
                          <span className={`w-1.5 h-1.5 rounded-full ${isConnected ? 'bg-[#3fcf82]' : 'bg-red-400'}`} />
                          {isConnected ? 'connected' : 'disconnected'}
                        </span>
                        <span className="font-mono text-[10px] text-[#8b94a3] uppercase">{currentGw.code}</span>
                      </div>

                      <div className="space-y-0.5">
                        <div className="font-medium text-[#f2f4f7] truncate">{currentGw.city}</div>
                        <div className="text-[11px] font-mono text-[#8b94a3]">{currentGw.protocol}</div>
                      </div>

                      <div className="pt-1.5 border-t border-[#252b33] flex items-center justify-between font-mono text-[11px]">
                        <span className="text-[#8b94a3]">скорость:</span>
                        <span className="text-[#38bdf8] font-medium">{measuredSpeed} мбит/с</span>
                      </div>

                      <div className="flex gap-2 pt-1">
                        <Button
                          size="sm"
                          variant={isConnected ? 'destructive' : 'default'}
                          onClick={() => setIsConnected(!isConnected)}
                          className="h-7 text-[11px] flex-1"
                        >
                          {isConnected ? 'отключить' : 'подключить'}
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={handleRefreshSpeed}
                          disabled={isMeasuring || !isConnected}
                          className="h-7 w-7 p-0 shrink-0"
                          title="замерить скорость"
                        >
                          <RefreshCw className={`w-3.5 h-3.5 ${isMeasuring ? 'animate-spin' : ''}`} />
                        </Button>
                      </div>
                    </div>
                  </div>

                  {/* Windows Download Actions & Winget */}
                  <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <Button
                        size="default"
                        onClick={() => (window.location.href = 'https://deytt.space/connect/releases/DeyttConnect-Setup-0.11.118-x64.msi')}
                        className="gap-2"
                      >
                        <Download className="w-4 h-4" strokeWidth={1.75} />
                        скачать для windows (.msi)
                      </Button>
                      <Button
                        variant="outline"
                        size="default"
                        onClick={() => (window.location.href = 'https://deytt.space/connect/releases/DeyttConnect-0.11.118-portable.zip')}
                      >
                        portable zip
                      </Button>
                    </div>

                    <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-[#252b33] bg-[#161a20] text-xs font-mono text-[#8b94a3]">
                      <Terminal className="w-3.5 h-3.5 text-[#38bdf8]" />
                      <span className="text-[#f2f4f7] select-all">{cliCommand}</span>
                      <button
                        onClick={copyCli}
                        className="text-[#8b94a3] hover:text-[#f2f4f7] ml-1 p-0.5"
                        title="скопировать команду"
                      >
                        {copiedCli ? <Check className="w-3 h-3 text-[#3fcf82]" /> : <Copy className="w-3 h-3" />}
                      </button>
                    </div>
                  </div>
                </motion.div>
              )}

              {activeTab === 'android' && (
                <motion.div
                  key="android"
                  initial={{ opacity: 0, scale: 0.98 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0, scale: 0.98 }}
                  transition={{ duration: 0.2 }}
                  className="space-y-4"
                >
                  {/* Android Client Stage */}
                  <div className="grid grid-cols-1 md:grid-cols-12 gap-6 p-4 rounded-2xl border border-[#252b33] bg-[#07090e] items-center">
                    <div className="md:col-span-5 flex justify-center">
                      <div className="w-[200px] rounded-3xl overflow-hidden border-2 border-[#252b33] shadow-2xl bg-black">
                        <img
                          src={androidImg}
                          alt="интерфейс android-клиента deytt./connect"
                          className="w-full h-auto block object-cover"
                        />
                      </div>
                    </div>

                    <div className="md:col-span-7 space-y-4">
                      <div>
                        <Badge variant="outline" className="text-[#3fcf82] border-[#3fcf82]/30 mb-2">
                          openflux + amneziawg
                        </Badge>
                        <h4 className="text-lg font-medium text-[#f2f4f7]">нативный клиент android 8.0+</h4>
                        <p className="text-xs text-[#8b94a3] leading-relaxed mt-1">
                          прямой туннель без посредников. бережет аккумулятор телефона, не выгружается системой в фоне и автоматически выбирает оптимальный транспорт (Hysteria 2 или AmneziaWG).
                        </p>
                      </div>

                      <div className="grid grid-cols-2 gap-2 text-xs font-mono">
                        <div className="p-2.5 rounded-lg bg-[#161a20] border border-[#252b33]">
                          <div className="text-[#8b94a3]">память</div>
                          <div className="text-[#3fcf82] font-medium mt-0.5">&lt; 45 мб ram</div>
                        </div>
                        <div className="p-2.5 rounded-lg bg-[#161a20] border border-[#252b33]">
                          <div className="text-[#8b94a3]">архитектуры</div>
                          <div className="text-[#f2f4f7] font-medium mt-0.5">arm64, v7a, x86</div>
                        </div>
                      </div>

                      <div className="flex flex-wrap gap-2.5 pt-2">
                        <Button
                          size="default"
                          onClick={() => (window.location.href = 'https://deytt.space/connect/releases/app-universal-release.apk')}
                          className="gap-2"
                        >
                          <Smartphone className="w-4 h-4" strokeWidth={1.75} />
                          скачать universal apk
                        </Button>
                        <Button
                          variant="outline"
                          size="default"
                          onClick={() => window.open('https://t.me/deyttbot', '_blank')}
                          className="gap-2"
                        >
                          ключ для сторонних приложений (happ/sing-box)
                        </Button>
                      </div>
                    </div>
                  </div>
                </motion.div>
              )}

              {activeTab === 'gateways' && (
                <motion.div
                  key="gateways"
                  initial={{ opacity: 0, scale: 0.98 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0, scale: 0.98 }}
                  transition={{ duration: 0.2 }}
                  className="space-y-4"
                >
                  {/* Gateways Matrix & Inspection */}
                  <div className="p-5 rounded-2xl border border-[#252b33] bg-[#07090e] space-y-4">
                    <div className="flex items-center justify-between">
                      <div>
                        <h4 className="text-sm font-medium text-[#f2f4f7]">параметры активных шлюзов</h4>
                        <p className="text-xs text-[#8b94a3]">vpn-шлюзы не сохраняют историю подключений, доменов и ip-адресов</p>
                      </div>
                      <Badge variant="outline" className="text-[#38bdf8] border-[#38bdf8]/30">1 гбит/с uplink</Badge>
                    </div>

                    <div className="divide-y divide-[#252b33] border-y border-[#252b33] text-xs font-mono">
                      {GATEWAYS.map((gw) => (
                        <div key={gw.code} className="py-3 flex flex-wrap items-center justify-between gap-3">
                          <div className="flex items-center gap-3">
                            <span className="text-[#8b94a3] w-6 uppercase">{gw.code}</span>
                            <span className="text-[#f2f4f7] font-sans font-medium">{gw.city}</span>
                            <Badge variant="secondary" className="text-[10px] py-0 px-2">{gw.protocol}</Badge>
                          </div>
                          <div className="flex items-center gap-6 tabular-nums">
                            <span className="text-[#8b94a3]">пинг: <span className="text-[#3fcf82]">{gw.ping} мс</span></span>
                            <span className="text-[#8b94a3]">канал: <span className="text-[#38bdf8]">{gw.speed}</span></span>
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="p-3.5 rounded-xl bg-[#161a20] border border-[#252b33] flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
                      <span className="text-[#8b94a3]">прямое подключение без установки приложений:</span>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => window.open('https://t.me/deyttbot', '_blank')}
                        className="gap-1.5 self-start sm:self-auto"
                      >
                        <ExternalLink className="w-3.5 h-3.5" />
                        получить vless/amneziawg в telegram
                      </Button>
                    </div>
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </div>
      </div>
    </div>
  );
}
