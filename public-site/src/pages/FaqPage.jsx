import React, { useState } from 'react';
import { Search, ExternalLink, Terminal, Copy, Check } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Accordion, AccordionItem, AccordionTrigger, AccordionContent } from '@/components/ui/accordion';
import PageHero from '../components/PageHero';
import DiagnosticsWidget from '../components/DiagnosticsWidget';
import { FAQ_ITEMS } from '../data/siteData';

const CATEGORIES = ['все', 'подключение', 'банки и сплит', 'безопасность', 'оплата'];

export default function FaqPage() {
  const [faqSearch, setFaqSearch] = useState('');
  const [category, setCategory] = useState('все');
  const [copiedCmd, setCopiedCmd] = useState(null);

  const filteredFaq = FAQ_ITEMS.filter((item) => {
    const matchesCat = category === 'все' || item.cat === category;
    if (!matchesCat) return false;
    if (!faqSearch.trim()) return true;
    const q = faqSearch.toLowerCase().trim();
    return item.q.includes(q) || item.a.includes(q);
  });

  const handleCopyCommand = (cmd, id) => {
    navigator.clipboard.writeText(cmd);
    setCopiedCmd(id);
    setTimeout(() => setCopiedCmd(null), 2000);
  };

  return (
    <div>
      <PageHero
        compact
        scene="diagnostics"
        title="вопросы и инструкции"
        description="ответы о запуске клиента ./connect, раздельной маршрутизации банков, политике без логов и оплате"
      />

      <div className="max-w-[920px] mx-auto px-4 sm:px-6 py-9 sm:py-16 space-y-10 sm:space-y-12">
        {/* Brand Insert: Interactive Connection Diagnostics */}
        <section className="space-y-3">
          <DiagnosticsWidget />
        </section>

        {/* Search & Categories */}
        <section className="space-y-6">
          <div className="flex flex-col gap-4">
            <div className="relative">
              <Search className="absolute left-3.5 top-3 h-4 w-4 text-[#8b94a3] pointer-events-none" strokeWidth={1.5} />
              <Input
                type="text"
                placeholder="поиск по вопросам" aria-label="поиск по вопросам"
                value={faqSearch}
                onChange={(e) => setFaqSearch(e.target.value)}
                className="pl-10 pr-20 max-sm:h-11 max-sm:text-base"
              />
              {faqSearch && (
                <button
                  onClick={() => setFaqSearch('')}
                  className="absolute right-3 top-2.5 text-xs text-[#8b94a3] hover:text-[#f2f4f7]"
                >
                  сбросить
                </button>
              )}
            </div>

            <Tabs value={category} onValueChange={setCategory}>
              <TabsList className="flex-wrap h-auto max-sm:w-full max-sm:[&>button]:min-h-10 max-sm:[&>button]:grow">
                {CATEGORIES.map((cat) => (
                  <TabsTrigger key={cat} value={cat}>
                    {cat}
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>
          </div>

          <Card className="px-4 sm:px-6 py-2">
            <Accordion type="single" collapsible defaultValue="item-0">
              {filteredFaq.map((item, idx) => (
                <AccordionItem key={item.q} value={`item-${idx}`}>
                  <AccordionTrigger>{item.q}</AccordionTrigger>
                  <AccordionContent>{item.a}</AccordionContent>
                </AccordionItem>
              ))}
            </Accordion>
            {filteredFaq.length === 0 && (
              <p className="py-6 text-sm text-[#8b94a3]">по заданному фильтру ничего не найдено</p>
            )}
          </Card>
        </section>

        {/* Brand Insert: Terminal Quick-Fix Snippets */}
        <section className="p-6 rounded-2xl border border-[#252b33] bg-[#1a1e24] space-y-4 shadow-sm cv-auto">
          <div className="flex items-center gap-2 text-xs font-mono text-[#8b94a3]">
            <Terminal className="w-4 h-4 text-[#38bdf8]" strokeWidth={1.5} />
            <span>полезные команды терминала (windows cmd / powershell)</span>
          </div>

          <div className="space-y-2">
            {[
              { id: 'dns', label: 'очистка кэша dns после смены провайдера', cmd: 'ipconfig /flushdns' },
              { id: 'ping', label: 'проверка прямого отклика до европейского шлюза', cmd: 'ping nl.deytt.space' },
            ].map((item) => (
              <div
                key={item.id}
                className="p-3.5 rounded-xl bg-[#232830] border border-[#252b33] flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs font-mono"
              >
                <div className="space-y-0.5 min-w-0">
                  <span className="text-[11px] text-[#8b94a3] block">{item.label}</span>
                  <span className="text-[#f2f4f7]">{item.cmd}</span>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => handleCopyCommand(item.cmd, item.id)}
                  className="text-xs shrink-0 self-start sm:self-auto"
                >
                  {copiedCmd === item.id ? <Check className="w-3.5 h-3.5 mr-1 text-[#3fcf82]" /> : <Copy className="w-3.5 h-3.5 mr-1" />}
                  {copiedCmd === item.id ? 'скопировано' : 'скопировать'}
                </Button>
              </div>
            ))}
          </div>
        </section>

        {/* Telegram Support Action */}
        <Card className="p-4 sm:p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="space-y-1">
            <h3 className="text-sm font-medium text-[#f2f4f7]">нужна помощь с настройкой?</h3>
            <p className="text-xs text-[#8b94a3]">напишите напрямую в официальную службу поддержки</p>
          </div>
          <Button variant="outline" onClick={() => window.open('https://t.me/deytt_support', '_blank', 'noopener,noreferrer')}>
            @deytt_support <ExternalLink className="w-3.5 h-3.5 ml-1.5" strokeWidth={1.5} />
          </Button>
        </Card>
      </div>
    </div>
  );
}
