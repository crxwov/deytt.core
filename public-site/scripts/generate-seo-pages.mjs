import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const distDir = path.join(rootDir, 'dist');

const esc = (str) => str.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

const pages = [
  {
    file: 'deytt-connect.html',
    url: 'https://deytt.space/connect',
    title: 'скачать deytt./connect — vpn-клиент deytt для windows и android',
    description: 'официальный открытый vpn-клиент deytt./connect для windows (msi) и android (apk): выбор маршрута, split-tunneling, vless reality, hysteria 2, trojan и amneziawg.',
    heading: 'скачать deytt./connect для windows и android',
    body: [
      'deytt./connect — официальный открытый vpn-клиент экосистемы deytt (deytt.space) для windows и android.',
      'приложение поддерживает умное разделение трафика (split-tunneling) и протоколы vless reality, hysteria 2, trojan, tuic и amneziawg. исходный код доступен на github.'
    ],
    schema: {
      '@context': 'https://schema.org',
      '@type': 'SoftwareApplication',
      name: 'deytt./connect',
      alternateName: 'deytt connect',
      applicationCategory: 'UtilitiesApplication',
      operatingSystem: 'Windows, Android',
      url: 'https://deytt.space/connect',
      codeRepository: 'https://github.com/crxwov/deytt.connect',
      description: 'открытый vpn-клиент deytt./connect для windows и android с умным разделением трафика.',
      offers: { '@type': 'Offer', price: '0', priceCurrency: 'RUB' }
    }
  },
  {
    file: 'deytt-network.html',
    url: 'https://deytt.space/network',
    title: 'сеть и протоколы deytt — vless reality, hysteria 2, trojan, amneziawg',
    description: 'архитектура сети deytt./vpn: протоколы vless reality, hysteria 2, trojan и amneziawg, умное разделение трафика и встроенный mtproto-прокси для telegram.',
    heading: 'сеть и протоколы deytt./vpn',
    body: [
      'инфраструктура deytt (deytt./core) построена на протоколах vless reality, hysteria 2, trojan и amneziawg для устойчивой работы в сложных сетях.',
      'российские банки и госуслуги идут напрямую, а зарубежные медиа и ai-сервисы — через шифрованный шлюз. для telegram предусмотрен встроенный mtproto-прокси.'
    ],
    schema: null
  },
  {
    file: 'deytt-tariffs.html',
    url: 'https://deytt.space/tariffs/',
    title: 'тарифы deytt — подписка deytt./vpn от 59 ₽/мес',
    description: 'подписка deytt./vpn от 59 ₽/мес: клиент deytt./connect, безлимитный трафик, гибкий выбор устройств и оплата через сбп, карту или telegram stars.',
    heading: 'тарифы подписки deytt./vpn',
    body: [
      'подписка deytt./vpn начинается от 59 ₽ в месяц и включает доступ к клиенту deytt./connect для windows и android, а также конфигурации для happ и amnezia.',
      'доступны готовые варианты и настраиваемый срок подписки с оплатой через сбп, банковскую карту, криптовалюту или telegram stars в @deyttbot.'
    ],
    schema: {
      '@context': 'https://schema.org',
      '@type': 'Service',
      name: 'deytt./vpn',
      serviceType: 'VPN subscription service',
      url: 'https://deytt.space/tariffs/',
      offers: {
        '@type': 'AggregateOffer',
        lowPrice: '59',
        highPrice: '299',
        priceCurrency: 'RUB',
        availability: 'https://schema.org/InStock'
      }
    }
  },
  {
    file: 'deytt-faq.html',
    url: 'https://deytt.space/faq',
    title: 'вопросы и инструкции deytt — настройка deytt./connect и политика без логов',
    description: 'ответы о запуске deytt./connect, раздельной маршрутизации банков, политике без логов подключений, удалении данных и оплате подписки deytt./vpn.',
    heading: 'вопросы и инструкции deytt',
    body: [
      'здесь собраны ответы о запуске клиента deytt./connect, настройке раздельной маршрутизации для банков и госуслуг, а также правилах сервиса и удалении профиля.',
      'deytt не ведёт логов посещаемых сайтов и dns-запросов; для управления подпиской и поддержки используется официальный telegram-бот @deyttbot.'
    ],
    schema: {
      '@context': 'https://schema.org',
      '@type': 'FAQPage',
      mainEntity: [
        {
          '@type': 'Question',
          name: 'что такое deytt?',
          acceptedAnswer: {
            '@type': 'Answer',
            text: 'deytt (deytt.space) — vpn-сервис deytt./vpn с открытым клиентом deytt./connect для windows и android и управлением подпиской через telegram-бот @deyttbot.'
          }
        },
        {
          '@type': 'Question',
          name: 'какие протоколы поддерживает deytt./vpn?',
          acceptedAnswer: {
            '@type': 'Answer',
            text: 'поддерживаются vless reality, hysteria 2, trojan, amneziawg и встроенный mtproto-прокси для telegram.'
          }
        },
        {
          '@type': 'Question',
          name: 'как скачать deytt./connect?',
          acceptedAnswer: {
            '@type': 'Answer',
            text: 'официальные сборки apk для android и msi для windows доступны на https://deytt.space/connect и в репозитории github.com/crxwov/deytt.connect.'
          }
        }
      ]
    }
  }
];

const renderFallback = (page) => `
    <main>
      <h1>${esc(page.heading)}</h1>
      ${page.body.map((p) => `<p>${esc(p)}</p>`).join('\n      ')}
      <nav aria-label="разделы deytt">
        <a href="/">главная deytt</a>
        <a href="/connect">скачать deytt./connect</a>
        <a href="/network">сеть и протоколы</a>
        <a href="/tariffs">тарифы</a>
        <a href="/faq">вопросы и инструкции</a>
        <a href="https://github.com/crxwov/deytt.connect">github: deytt.connect</a>
        <a href="https://github.com/crxwov/deytt.core">github: deytt.core</a>
        <a href="https://t.me/deyttbot">telegram-бот @deyttbot</a>
      </nav>
    </main>
  `;

const isDirectRun = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);

export function generateSeoPages() {
  const template = fs.readFileSync(path.join(distDir, 'index.html'), 'utf8');
  for (const page of pages) {
    let html = template;
    html = html.replace(/<title>[\s\S]*?<\/title>/, `<title>${esc(page.title)}</title>`);
    html = html.replace(/<meta name="description" content="[^"]*">/, `<meta name="description" content="${esc(page.description)}">`);
    html = html.replace(/<link rel="canonical" href="[^"]*">/, `<link rel="canonical" href="${page.url}">`);
    html = html.replace(/<meta property="og:url" content="[^"]*">/, `<meta property="og:url" content="${page.url}">`);
    html = html.replace(/<meta property="og:title" content="[^"]*">/, `<meta property="og:title" content="${esc(page.title)}">`);
    html = html.replace(/<meta property="og:description" content="[^"]*">/, `<meta property="og:description" content="${esc(page.description)}">`);
    html = html.replace(/<meta name="twitter:title" content="[^"]*">/, `<meta name="twitter:title" content="${esc(page.title)}">`);
    html = html.replace(/<meta name="twitter:description" content="[^"]*">/, `<meta name="twitter:description" content="${esc(page.description)}">`);
    if (page.schema) {
      html = html.replace(
        /<script type="application\/ld\+json">[\s\S]*?<\/script>/,
        `<script type="application/ld+json">\n${JSON.stringify(page.schema, null, 2)}\n  </script>`
      );
    }
    html = html.replace(/<div id="root">[\s\S]*?<\/div>/, `<div id="root">${renderFallback(page)}</div>`);
    fs.writeFileSync(path.join(distDir, page.file), html, 'utf8');
  }

  for (const staticFile of ['robots.txt', 'sitemap.xml']) {
    fs.copyFileSync(path.join(rootDir, staticFile), path.join(distDir, staticFile));
  }

  console.log(`Generated ${pages.length} SEO route shells and copied robots.txt, sitemap.xml`);
}

if (isDirectRun) {
  generateSeoPages();
}
