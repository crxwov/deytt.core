import React, { useState } from 'react';
import { Check, ArrowRight, QrCode, CreditCard, Sparkles, ShieldCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Table, TableHeader, TableBody, TableHead, TableRow, TableCell } from '@/components/ui/table';
import { Separator } from '@/components/ui/separator';
import PageHero from '../components/PageHero';
import { CANONICAL_TARIFFS } from '../data/siteData';
import { computePlanTotal, isRenewalPricingActive } from '../lib/tariffs';

const PAYMENT_RAILS = [
  { name: 'сбп по qr-коду', badge: 'через platega', desc: 'оплата по qr-коду в приложении вашего банка', icon: QrCode },
  { name: 'банковские карты', badge: 'через platega', desc: 'оплата картой мир и поддерживаемыми банковскими картами', icon: CreditCard },
  { name: 'telegram stars', badge: 'в telegram', desc: 'оплата stars внутри telegram для привязанного аккаунта', icon: Sparkles }
];

export default function TariffsPage({ onOpenCheckout, onNavigate, plans = CANONICAL_TARIFFS }) {
  const [billingPeriod, setBillingPeriod] = useState('month');
  const renewalActive = isRenewalPricingActive();

  return (
    <div>
      <PageHero
        scene="ring"
        title="тарифы без скрытых ограничений"
        description="безлимитный трафик на скорости до 1 гбит/с, доступ ко всем протоколам и выделенный mtproto для telegram на каждом тарифе"
      />

      <div className="max-w-[1200px] mx-auto px-4 sm:px-6 py-10 sm:py-20 space-y-14 sm:space-y-24">
        {/* Period Switcher & Pricing Cards */}
        <section className="space-y-6 sm:space-y-12">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
            <div className="space-y-1">
              <span className="text-xs font-mono text-[#8b94a3]">период оплаты</span>
              <p className="text-sm text-[#8b94a3]">выберите срок действия подписки</p>
            </div>

            <Tabs value={billingPeriod} onValueChange={setBillingPeriod}>
              <TabsList className="mobile-tabs">
                <TabsTrigger value="month">1 месяц</TabsTrigger>
                <TabsTrigger value="quarter">3 месяца</TabsTrigger>
                {renewalActive ? (
                  <TabsTrigger value="year">1 год</TabsTrigger>
                ) : (
                  <TabsTrigger value="half_year">6 месяцев</TabsTrigger>
                )}
              </TabsList>
            </Tabs>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {plans.map((plan) => {
              const displayPrice = plan.priceRubMonth;
              const months = billingPeriod === 'year' ? 12 : billingPeriod === 'half_year' ? 6 : billingPeriod === 'quarter' ? 3 : 1;
              const totals = computePlanTotal({ devices: plan.devices, months, firstMonthEligible: true });
              const totalPrice = totals.rubles;
              const totalStars = totals.stars;

              return (
                <Card
                  key={plan.code}
                  className={`p-4 sm:p-6 flex flex-col justify-between ${
                    plan.isFeatured
                      ? 'border-[#38bdf8]/40 bg-[#1c222c] shadow-[0_4px_30px_rgba(56,189,248,0.08)]'
                      : 'border-[#252b33] bg-[#1a1e24]'
                  }`}
                >
                  <div>
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium text-[#f2f4f7]">{plan.name}</span>
                      {plan.isFeatured && <Badge variant="cyan">основной</Badge>}
                    </div>

                    <div className="mt-5 flex items-baseline gap-1.5 tabular-nums">
                      <span className="text-[32px] font-medium tracking-tight text-[#f2f4f7] leading-none">
                        {displayPrice} ₽
                      </span>
                      <span className="text-xs text-[#8b94a3]">
                        {renewalActive ? '/ первый мес' : '/ месяц'}
                      </span>
                    </div>

                    {renewalActive && (
                      <p className="text-xs text-[#8b94a3] mt-1.5 tabular-nums">
                        далее {plan.renewalRubMonth} ₽ / мес
                      </p>
                    )}

                    <p className="text-xs font-mono text-[#8b94a3] mt-1.5 min-h-4 tabular-nums">
                      {billingPeriod !== 'month'
                        ? `${totalPrice} ₽ · ${totalStars} ⋆ за ${months} мес.`
                        : `${plan.devices} ${plan.devices === 1 ? 'устройство' : 'устройств'} · ${plan.priceStarsMonth} ⋆ / мес.`}
                    </p>

                    <Separator className="my-5 bg-[#252b33]" />

                    <ul className="space-y-2.5">
                      {plan.features.map((feat, idx) => (
                        <li key={idx} className="flex items-start gap-2.5 text-xs text-[#8b94a3]">
                          <Check className="w-3.5 h-3.5 text-[#3fcf82] shrink-0 mt-0.5" strokeWidth={1.75} />
                          <span>{feat}</span>
                        </li>
                      ))}
                    </ul>
                  </div>

                  <div className="pt-6">
                    <Button
                      variant={plan.isFeatured ? 'default' : 'outline'}
                      className="w-full max-sm:h-11"
                      onClick={() => onOpenCheckout(plan)}
                    >
                      выбрать тариф
                    </Button>
                  </div>
                </Card>
              );
            })}
          </div>
        </section>

        {/* Brand Insert 1: Instant Payment Rails Showcase */}
        <section className="space-y-6 cv-auto">
          <div className="max-w-2xl space-y-2">
            <h2 className="font-sans text-[24px] sm:text-[28px] font-medium tracking-tight text-[#f2f4f7] lowercase leading-[1.18]">
              мгновенная оплата без комиссии
            </h2>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {PAYMENT_RAILS.map((rail, idx) => {
              const Icon = rail.icon;
              return (
                <div
                  key={idx}
                  className="p-4 rounded-2xl bg-[#1a1e24] border border-[#252b33] flex flex-col justify-between gap-3 shadow-sm"
                >
                  <div className="flex items-center justify-between">
                    <Icon className="w-4 h-4 text-[#38bdf8]" strokeWidth={1.5} />
                    <span className="text-[10px] font-mono text-[#3fcf82] uppercase tracking-wider">{rail.badge}</span>
                  </div>
                  <div>
                    <h3 className="text-xs font-medium text-[#f2f4f7]">{rail.name}</h3>
                    <p className="text-[11px] text-[#8b94a3] mt-1 leading-snug">{rail.desc}</p>
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* Brand Insert 2: Full Plan Comparison Matrix */}
        <section className="space-y-6 cv-auto">
          <div className="max-w-2xl space-y-2">
            <h2 className="font-sans text-[24px] sm:text-[28px] font-medium tracking-tight text-[#f2f4f7] lowercase leading-[1.18]">
              подробная таблица тарифов
            </h2>
          </div>

          <div className="overflow-x-auto">
            <Table className="mobile-comparison plan-comparison">
              <TableHeader>
                <TableRow>
                  <TableHead className="w-[24%]">параметр</TableHead>
                  {plans.map((plan) => <TableHead key={plan.code} className={plan.isFeatured ? 'text-[#38bdf8]' : ''}>{plan.code}</TableHead>)}
                </TableRow>
              </TableHeader>
              <TableBody>
                {[
                  { param: 'одновременных устройств', value: (plan) => String(plan.devices) },
                  { param: 'объём трафика', value: () => 'безлимитно' },
                  { param: 'скорость канала', value: () => 'до 1 гбит/с' },
                  { param: 'раздельная маршрутизация (сплит)', value: (plan) => plan.devices === 1 ? '—' : 'да' },
                  { param: 'протоколы (vless, hysteria 2, awg)', value: () => 'да' },
                  { param: 'выделенный mtproto для telegram', value: () => 'да' },
                  { param: 'клиенты windows и android', value: () => 'да' },
                ].map((row) => (
                  <TableRow key={row.param} className="tabular-nums">
                    <TableCell className="font-medium text-[#f2f4f7]">{row.param}</TableCell>
                    {plans.map((plan) => (
                      <TableCell data-label={plan.code} key={plan.code} className={`text-xs font-mono ${plan.isFeatured ? 'text-[#38bdf8] font-medium' : 'text-[#8b94a3]'}`}>
                        {row.value(plan)}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </section>

        {/* Transparent Payment & Account Summary */}
        <Card className="p-6 md:p-8 flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div className="space-y-2 max-w-2xl">
            <h2 className="text-lg font-medium text-[#f2f4f7]">мгновенная активация и перенос устройств</h2>
            <p className="text-sm text-[#8b94a3] leading-relaxed">
              после оплаты подписка активируется в личном кабинете. доступны сбп и банковские карты через platega, а также telegram stars.
            </p>
          </div>
          <Button variant="outline" onClick={() => onNavigate('/faq')} className="shrink-0">
            частые вопросы <ArrowRight className="w-4 h-4 ml-1.5" strokeWidth={1.5} />
          </Button>
        </Card>
      </div>
    </div>
  );
}
