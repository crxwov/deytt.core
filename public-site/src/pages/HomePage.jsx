import React, { useState } from 'react';
import { ArrowRight, Download, ShieldCheck, Globe, Send, Check, Sparkles, CreditCard, ChevronRight, Code2, ExternalLink } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import SignalArt from '../components/SignalArt';
import PageHero from '../components/PageHero';
import { CANONICAL_TARIFFS } from '../data/siteData';
import { computePlanTotal, isRenewalPricingActive } from '../lib/tariffs';

const PROTOCOLS = [
  { name: 'vless reality', transport: 'tls 1.3', desc: 'маскировка под обычный веб-трафик без собственного сертификата' },
  { name: 'vless xhttp', transport: 'http/2 · http/3', desc: 'транспорт поверх http для сетей с жёсткой фильтрацией' },
  { name: 'hysteria 2', transport: 'udp · quic', desc: 'быстрый канал для видео и загрузок при потерях пакетов' },
  { name: 'trojan', transport: 'tls', desc: 'лёгкий резервный протокол с минимальной нагрузкой' },
  { name: 'tuic', transport: 'quic', desc: 'мультиплексирование потоков с низким откликом' },
  { name: 'anytls', transport: 'tls', desc: 'современный транспорт с защитой от анализа длин пакетов' },
];

const OPEN_SOURCE_REPOS = [
  {
    name: 'crxwov/deytt.core',
    url: 'https://github.com/crxwov/deytt.core',
    desc: 'бэкенд, telegram-бот, сайт, генерация подписок и серверная инфраструктура',
  },
  {
    name: 'crxwov/deytt.connect',
    url: 'https://github.com/crxwov/deytt.connect',
    desc: 'нативные клиенты для windows, android и linux',
  },
];

export default function HomePage({
  heroPlatform,
  setHeroPlatform,
  onPrimaryDownload,
  onNavigate,
  user,
  onOpenAuth,
  onOpenCheckout,
  plans = CANONICAL_TARIFFS,
}) {
  const [billingPeriod, setBillingPeriod] = useState('month'); // 'month' | 'quarter' | 'half_year' | 'year'
  const renewalActive = isRenewalPricingActive();

  const getPlanPrice = (plan, period) => {
    const months = period === 'year' ? 12 : period === 'half_year' ? 6 : period === 'quarter' ? 3 : 1;
    const totals = computePlanTotal({ devices: plan.devices, months, firstMonthEligible: true });
    return {
      perMonth: plan.priceRubMonth,
      total: totals.rubles,
      label: `${totals.rubles} ₽ за ${months} мес.`,
    };
  };

  return (
    <div>
      <PageHero
        scene="prism"
        title="интернет без замедлений и компромиссов"
        mobileDescription="deytt./connect направляет банки и госуслуги напрямую, а медиа и ai-сервисы — через vpn."
        description="клиент deytt./connect для windows и android с умным разделением трафика: российские банки идут напрямую, медиа и ai-сервисы — через шифрованный шлюз"
      >
        <div className="flex flex-col-reverse gap-3 sm:flex-col sm:gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <Button size="xl" onClick={onPrimaryDownload} className="gap-2 max-sm:w-full">
              <Download className="w-4 h-4" strokeWidth={1.75} />
              <span>
                {heroPlatform === 'windows'
                  ? 'скачать для windows'
                  : heroPlatform === 'android'
                  ? 'скачать apk для android'
                  : heroPlatform === 'ios'
                  ? 'подключить на ios'
                  : 'инструкции для macos'}
              </span>
            </Button>

            <Button
              variant="outline"
              className="max-sm:hidden"
              size="xl"
              onClick={() => (user ? onNavigate('/cabinet') : onOpenAuth())}
            >
              {user ? 'личный кабинет' : 'войти в кабинет'}
            </Button>
          </div>

          <div className="flex items-center sm:flex-wrap sm:gap-1.5 sm:pt-1 max-sm:bg-[#1a1e24] max-sm:p-1 max-sm:rounded-xl">
            {[
              { id: 'windows', label: 'windows msi', short: 'windows' },
              { id: 'android', label: 'android apk', short: 'android' },
              { id: 'ios', label: 'ios' },
              { id: 'macos', label: 'macos / linux', short: 'другие' },
            ].map((p) => (
              <button
                key={p.id}
                onClick={() => setHeroPlatform(p.id)}
                aria-pressed={heroPlatform === p.id}
                className={`max-sm:flex-1 max-sm:min-h-10 max-sm:rounded-lg sm:px-3 py-1 sm:rounded-full text-xs sm:font-mono transition-colors duration-150 ${
                  heroPlatform === p.id
                    ? 'bg-[#232830] text-[#f2f4f7] border border-[#252b33]'
                    : 'text-[#8b94a3] hover:text-[#f2f4f7] border border-transparent'
                }`}
              >
                <span className="sm:hidden">{p.short || p.label}</span>
                <span className="hidden sm:inline">{p.label}</span>
              </button>
            ))}
          </div>
        </div>
      </PageHero>

      <div className="max-w-[1200px] mx-auto px-4 sm:px-6 py-10 sm:py-20 space-y-14 sm:space-y-24">
        {/* Upfront Pricing / Tariffs Section */}
        <section className="space-y-6">
          <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
            <div className="max-w-2xl space-y-2">
              <h2 className="font-sans text-[clamp(22px,6.1vw,26px)] max-sm:text-balance sm:text-[32px] font-medium tracking-tight text-[#f2f4f7] lowercase leading-[1.18]">
                прозрачные цены без скрытых подписок
              </h2>
              <p className="text-[15px] text-[#8b94a3] leading-relaxed">
                выберите период и оформите подписку за 30 секунд. оплата сбп и банковскими картами через platega или telegram stars.
              </p>
            </div>

            {/* Period Switcher Pills */}
            <div className="flex max-sm:w-full max-sm:[&>button]:flex-1 max-sm:[&>button]:min-h-10 max-sm:[&>button]:px-1 items-center p-1 rounded-xl bg-[#1a1e24] border border-[#252b33] self-start md:self-auto">
              {[
                { id: 'month', label: '1 месяц' },
                { id: 'quarter', label: '3 месяца' },
                renewalActive ? { id: 'year', label: '1 год' } : { id: 'half_year', label: '6 месяцев' },
              ].map((period) => (
                <button
                  key={period.id}
                  onClick={() => setBillingPeriod(period.id)}
                  className={`px-3.5 py-1.5 rounded-lg text-xs font-medium transition-all duration-150 ${
                    billingPeriod === period.id
                      ? 'bg-[#232830] text-[#f2f4f7] shadow-sm'
                      : 'text-[#8b94a3] hover:text-[#f2f4f7]'
                  }`}
                >
                  {period.label}
                </button>
              ))}
            </div>
          </div>

          {/* 4 Soft Minimalist Pricing Cards (tanaka.host inspired) */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {plans.map((plan) => {
              const priceInfo = getPlanPrice(plan, billingPeriod);
              const isPopular = plan.isFeatured || plan.code === 'plus';

              return (
                <div
                  key={plan.code}
                  className={`p-4 sm:p-6 rounded-2xl flex flex-col justify-between space-y-6 transition-all duration-200 ${
                    isPopular
                      ? 'bg-[#1c222c] border-2 border-[#38bdf8]/40 shadow-[0_12px_32px_rgba(56,189,248,0.08)] relative'
                      : 'bg-[#1a1e24] border border-[#252b33] hover:border-[#38bdf8]/30 shadow-sm'
                  }`}
                >
                  {isPopular && (
                    <div className="absolute -top-3 right-6">
                      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-mono bg-[#38bdf8] text-[#0d1015] font-semibold">
                        <Sparkles className="w-3 h-3" /> основной
                      </span>
                    </div>
                  )}

                  <div className="space-y-3 sm:space-y-4">
                    <div>
                      <div className="hidden sm:block text-xs font-mono text-[#8b94a3]">
                        {billingPeriod === 'year'
                          ? 'годовая подписка'
                          : billingPeriod === 'half_year'
                          ? '6 месяцев'
                          : billingPeriod === 'quarter'
                          ? '3 месяца'
                          : 'ежемесячно'}
                      </div>
                      <h3 className="text-lg font-medium text-[#f2f4f7] lowercase mt-0.5">{plan.name}</h3>
                      <p className="text-xs text-[#8b94a3] mt-1 leading-relaxed">
                        {plan.devices === 1 ? '1 устройство одновременно' : `до ${plan.devices} устройств одновременно`}
                      </p>
                    </div>

                    {/* Price display */}
                    <div className="pt-2 border-t border-[#252b33]">
                      <div className="flex items-baseline gap-1.5">
                        <span className="font-sans text-3xl font-semibold tracking-tight text-[#f2f4f7] tabular-nums">
                          {priceInfo.perMonth} ₽
                        </span>
                        <span className="text-xs text-[#8b94a3]">
                          {renewalActive ? '/ первый мес' : '/ мес'}
                        </span>
                      </div>
                      {renewalActive && (
                        <div className="text-xs text-[#8b94a3] mt-1 tabular-nums">
                          далее {plan.renewalRubMonth} ₽ / мес
                        </div>
                      )}
                      {billingPeriod !== 'month' && (
                        <div className="text-[11px] font-mono text-[#38bdf8] mt-1 tabular-nums">
                          {priceInfo.label}
                        </div>
                      )}
                    </div>

                    {/* Feature list */}
                    <ul className="space-y-2.5 pt-2 text-xs text-[#8b94a3]">
                      {plan.features.map((feat, idx) => (
                        <li key={idx} className="flex items-start gap-2.5">
                          <Check className="w-3.5 h-3.5 text-[#3fcf82] shrink-0 mt-0.5" strokeWidth={2} />
                          <span className={idx === 0 ? "text-[#f2f4f7] font-medium" : ""}>{feat}</span>
                        </li>
                      ))}
                    </ul>
                  </div>

                  <Button
                    size="default"
                    variant={isPopular ? 'default' : 'outline'}
                    onClick={() => (onOpenCheckout ? onOpenCheckout(plan) : onNavigate('/tariffs'))}
                    className="w-full max-sm:h-11 text-sm sm:text-xs font-medium"
                  >
                    выбрать тариф
                  </Button>
                </div>
              );
            })}
          </div>

          {/* Payment Methods & Full Comparison link */}
          <div className="p-4 rounded-2xl bg-[#161a20] border border-[#252b33] flex flex-col sm:flex-row items-center justify-between gap-4 text-xs">
            <div className="flex flex-wrap items-center gap-2 text-[#8b94a3]">
              <span className="text-[#f2f4f7] font-medium flex items-center gap-1.5">
                <CreditCard className="w-3.5 h-3.5 text-[#38bdf8]" /> способы оплаты:
              </span>
              <span className="px-2 py-0.5 rounded-md bg-[#232830] text-[#f2f4f7]">сбп 0%</span>
              <span className="px-2 py-0.5 rounded-md bg-[#232830] text-[#f2f4f7]">карты мир</span>
              <span className="px-2 py-0.5 rounded-md bg-[#232830] text-[#f2f4f7]">tinkoff pay</span>
              <span className="px-2 py-0.5 rounded-md bg-[#232830] text-[#f2f4f7]">telegram stars</span>
            </div>

            <button
              onClick={() => onNavigate('/tariffs')}
              className="text-[#38bdf8] hover:underline inline-flex items-center gap-1 shrink-0 font-medium"
            >
              подробная таблица тарифов <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </section>

        {/* Multi-protocol Stack */}
        <section className="space-y-6 cv-auto">
          <div className="max-w-2xl space-y-2">
            <h2 className="font-sans text-[clamp(22px,6.1vw,26px)] max-sm:text-balance sm:text-[32px] font-medium tracking-tight text-[#f2f4f7] lowercase leading-[1.18]">
              устойчивость за счёт выбора протоколов
            </h2>
            <p className="text-[15px] text-[#8b94a3] leading-relaxed">
              если провайдер режет один транспорт, трафик переходит на другой — в одной подписке сразу 6 протоколов без доплат.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {PROTOCOLS.map((proto) => (
              <div
                key={proto.name}
                className="p-4 rounded-2xl bg-[#1a1e24] border border-[#252b33] space-y-2"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-[#f2f4f7]">{proto.name}</span>
                  <span className="text-[11px] font-mono text-[#38bdf8]">{proto.transport}</span>
                </div>
                <p className="text-xs text-[#8b94a3] leading-relaxed">{proto.desc}</p>
              </div>
            ))}
          </div>

          <p className="text-xs font-mono text-[#8b94a3] leading-relaxed">
            подписка работает в deytt./connect, happ, flclash / clash (mihomo yaml), sing-box и v2rayn · для telegram включён встроенный mtproto
          </p>
        </section>

        {/* Open Source */}
        <section className="space-y-6 cv-auto">
          <div className="max-w-2xl space-y-2">
            <h2 className="font-sans text-[clamp(22px,6.1vw,26px)] max-sm:text-balance sm:text-[32px] font-medium tracking-tight text-[#f2f4f7] lowercase leading-[1.18]">
              полностью открытый исходный код
            </h2>
            <p className="text-[15px] text-[#8b94a3] leading-relaxed">
              весь стек deytt. опубликован на github — можно проверить код клиента, бота, сайта и серверных конфигов или собрать приложение самостоятельно.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {OPEN_SOURCE_REPOS.map((repo) => (
              <a
                key={repo.name}
                href={repo.url}
                target="_blank"
                rel="noopener noreferrer"
                className="p-5 rounded-2xl bg-[#1a1e24] border border-[#252b33] hover:border-[#38bdf8]/40 transition-colors flex flex-col justify-between gap-3 group"
              >
                <div className="flex items-center justify-between gap-3">
                  <span className="inline-flex items-center gap-2 text-sm font-mono font-medium text-[#f2f4f7] group-hover:text-[#38bdf8] transition-colors">
                    <Code2 className="w-4 h-4 text-[#38bdf8]" strokeWidth={1.75} />
                    {repo.name}
                  </span>
                  <ExternalLink className="w-4 h-4 text-[#8b94a3] group-hover:text-[#38bdf8] transition-colors shrink-0" strokeWidth={1.5} />
                </div>
                <p className="text-xs text-[#8b94a3] leading-relaxed">{repo.desc}</p>
              </a>
            ))}
          </div>
        </section>

        {/* Three Dedicated Section Cards */}
        <section className="space-y-8 cv-auto">
          <div className="max-w-2xl space-y-2">
            <h2 className="font-sans text-[clamp(22px,6.1vw,26px)] max-sm:text-balance sm:text-[32px] font-medium tracking-tight text-[#f2f4f7] lowercase leading-[1.18]">
              инструменты для свободной и быстрой сети
            </h2>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
            <Card className="p-4 sm:p-6 flex flex-col justify-between space-y-6 hover:border-[#38bdf8]/30">
              <SignalArt scene="atlas" small />
              <div className="space-y-3">
                <span className="text-xs font-mono text-[#8b94a3]">01 · приложения</span>
                <h3 className="text-lg font-medium text-[#f2f4f7]">клиент deytt./connect</h3>
                <p className="text-sm text-[#8b94a3] leading-relaxed">
                  нативные сборки для windows (.msi / portable) и android (apk) с открытым исходным кодом и раздельным туннелированием.
                </p>
              </div>
              <button
                onClick={() => onNavigate('/connect')}
                className="inline-flex items-center gap-2 text-sm font-medium text-[#f2f4f7] hover:text-[#38bdf8] transition-colors"
              >
                <span>перейти к загрузке</span>
                <ArrowRight className="w-4 h-4" strokeWidth={1.5} />
              </button>
            </Card>

            <Card className="p-4 sm:p-6 flex flex-col justify-between space-y-6 hover:border-[#38bdf8]/30">
              <SignalArt scene="waveguide" small />
              <div className="space-y-3">
                <span className="text-xs font-mono text-[#8b94a3]">02 · маршрутизация</span>
                <h3 className="text-lg font-medium text-[#f2f4f7]">протоколы и сплит-туннель</h3>
                <p className="text-sm text-[#8b94a3] leading-relaxed">
                  vless reality/xhttp, hysteria 2, trojan, tuic и anytls в одной подписке. российские банки идут напрямую без капч.
                </p>
              </div>
              <button
                onClick={() => onNavigate('/network')}
                className="inline-flex items-center gap-2 text-sm font-medium text-[#f2f4f7] hover:text-[#38bdf8] transition-colors"
              >
                <span>изучить архитектуру</span>
                <ArrowRight className="w-4 h-4" strokeWidth={1.5} />
              </button>
            </Card>

            <Card className="p-4 sm:p-6 flex flex-col justify-between space-y-6 hover:border-[#38bdf8]/30">
              <SignalArt scene="ring" small />
              <div className="space-y-3">
                <span className="text-xs font-mono text-[#8b94a3]">03 · подписка</span>
                <h3 className="text-lg font-medium text-[#f2f4f7]">тарифы от 59 ₽ в месяц</h3>
                <p className="text-sm text-[#8b94a3] leading-relaxed">
                  до 30 устройств, безлимитный трафик, выделенный mtproto для telegram и оплата по сбп, картам или telegram stars.
                </p>
              </div>
              <button
                onClick={() => onNavigate('/tariffs')}
                className="inline-flex items-center gap-2 text-sm font-medium text-[#f2f4f7] hover:text-[#38bdf8] transition-colors"
              >
                <span>выбрать тариф</span>
                <ArrowRight className="w-4 h-4" strokeWidth={1.5} />
              </button>
            </Card>
          </div>
        </section>

        {/* Soft 3-Point Engineering Principles */}
        <section className="border-t border-[#252b33] pt-14 grid grid-cols-1 md:grid-cols-3 gap-8 cv-auto">
          <div className="space-y-2.5">
            <ShieldCheck className="w-4 h-4 text-[#3fcf82]" strokeWidth={1.5} />
            <h3 className="text-sm font-medium text-[#f2f4f7]">без логов подключений и ip</h3>
            <p className="text-xs text-[#8b94a3] leading-relaxed">
              vpn-шлюзы не ведут журналы подключений, посещений и ip-адресов. для лимитов учитываются только суммарные байты трафика.
            </p>
          </div>
          <div className="space-y-2.5">
            <Globe className="w-4 h-4 text-[#38bdf8]" strokeWidth={1.5} />
            <h3 className="text-sm font-medium text-[#f2f4f7]">прямые банки и госуслуги</h3>
            <p className="text-xs text-[#8b94a3] leading-relaxed">
              разделение трафика на уровне приложения: российские сайты не теряют скорость и не требуют отключать защиту.
            </p>
          </div>
          <div className="space-y-2.5">
            <Send className="w-4 h-4 text-[#8b94a3]" strokeWidth={1.5} />
            <h3 className="text-sm font-medium text-[#f2f4f7]">встроенный mtproto для telegram</h3>
            <p className="text-xs text-[#8b94a3] leading-relaxed">
              персональная ссылка tg://proxy генерируется автоматически и работает 24/7 отдельно от основного туннеля.
            </p>
          </div>
        </section>
      </div>
    </div>
  );
}
