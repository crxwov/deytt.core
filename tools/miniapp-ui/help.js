const SUPPORT_URL = "https://t.me/deytt_support";
const COPY = {
  ru: {
    title: "справка",
    topics: [
      {
        title: "🛡️ amneziawg",
        body: "🛡️ <b>что такое amneziawg?</b>\n\nзащищённое подключение для приложения amnezia.\n\nв разделе управления можно открыть инструкцию, добавить текущую конфигурацию в приложение или перевыпустить ключ.",
      },
      {
        title: "🚀 happ",
        body: "🚀 <b>что такое happ?</b>\n\nссылка подписки для happ.\n\nоткройте «мои ключи», выберите happ и вставьте ссылку в happ.",
      },
      {
        title: "🤔 выбор протокола",
        body: "🤔 <b>как выбрать протокол?</b>\n\nначните с happ в happ.\n\nесли не подключается или скорость нестабильная, попробуйте amneziawg в приложении amnezia.",
      },
      {
        title: "⚠️ частые проблемы",
        body: "⚠️ <b>частые проблемы:</b>\n\n• не подключается — перевыпустите ключ и добавьте его заново\n• медленно — смените протокол\n• приложение не принимает ключ — обновите happ или amnezia\n• не помогло — откройте техподдержку",
      },
      {
        title: "📲 подключение",
        body: "📲 <b>как подключиться?</b>\n\n<b>для happ:</b>\n1. скачайте happ (ios/android)\n2. скопируйте ссылку подписки из «мои ключи»\n3. вставьте в happ → «добавить подписку»\n4. подключитесь\n\n<b>для amneziawg:</b>\n1. скачайте amnezia\n2. скачайте .conf файл из «мои ключи»\n3. импортируйте в приложение\n4. подключитесь\n\nподробные инструкции: кнопка «как использовать ключ» в разделе «мои ключи»",
      },
      {
        title: "🚀 инструкция happ",
        body: "🚀 <b>как использовать ключ happ:</b>\n\n1️⃣ скачайте приложение happ:\n   • ios: https://apps.apple.com/app/happ-proxy-utility/id6504287215\n   • android: https://github.com/Happ-proxy/happ-android/releases/latest/download/Happ.apk\n   • windows/linux: https://happ.su\n\n2️⃣ откройте приложение happ\n\n3️⃣ нажмите «добавить подписку»\n\n4️⃣ вставьте ссылку на подписку из раздела «мои ключи»\n\n5️⃣ нажмите «подключиться»\n\n✅ готово! подключение работает",
      },
      {
        title: "🛡️ инструкция amneziawg",
        body: "🛡️ <b>как использовать конфиг amneziawg:</b>\n\n1️⃣ скачайте приложение amnezia:\n   • ios: https://apps.apple.com/app/amneziavpn/id1600529900\n   • android: https://play.google.com/store/apps/details?id=org.amnezia.vpn\n   • windows/linux: https://github.com/amnezia-vpn/amnezia-client/releases\n\n2️⃣ вернитесь в «мои ключи» → «управление amneziawg»\n\n3️⃣ нажмите «добавить конфигурацию»\n\n4️⃣ подтвердите добавление в amnezia\n\n5️⃣ нажмите «подключиться»\n\n✅ готово! подключение работает",
      },
    ],
    connect: "подключить устройство",
    support: "поддержка",
    about: "о сервисе",
  },
  en: {
    title: "help",
    topics: [
      {
        title: "🛡️ amneziawg",
        body: "🛡️ <b>what is amneziawg?</b>\n\namneziawg is our flagship protocol based on wireguard.\n\nit provides a reliable and stable connection in our service.\n\n<b>one standard connection mode:</b>\n• 🟡 standard — stable amneziawg connection",
      },
      {
        title: "🚀 happ",
        body: "🚀 <b>what is happ?</b>\n\nhapp is a high-performance protocol based on quic.\n\na good and fast protocol, great for streaming and gaming.",
      },
      {
        title: "🤔 choosing a protocol",
        body: "🤔 <b>how to choose a protocol?</b>\n\n• for maximum reliability → 🛡️ amneziawg\n• for a stable connection → 🛡️ amneziawg\n• for speed → 🚀 happ\n• if one doesn't work → try another\n• we recommend starting with amneziawg",
      },
      {
        title: "⚠️ common problems",
        body: "⚠️ <b>common problems:</b>\n\n• no connection → check that the key is active in 'my keys'\n• slow speed → try changing the protocol or connection profile\n• certificate error → reset keys and create new ones\n• not working after update → reinstall the app",
      },
      {
        title: "📲 connecting",
        body: "open your key, choose the app for your protocol, and follow the instructions",
      },
      {
        title: "🚀 happ instructions",
        body: "open happ under my keys, view the instructions, or add the configuration directly",
      },
      {
        title: "🛡️ amneziawg instructions",
        body: "open amneziawg under my keys, view the instructions, or add the configuration directly",
      },
    ],
    connect: "connect a device",
    support: "support",
    about: "about",
  },
};

function sanitizeHelpHtml(value, esc) {
  const input = String(value == null ? "" : value);
  const tagPattern = /<[^>]*>/g;
  let output = "";
  let cursor = 0;
  let match;

  function safeText(text) {
    return esc(text).replace(/(https:\/\/[^\s<]+)/g, function (url) {
      const cleanUrl = url.replace(/[),.;!?]+$/g, "");
      const tail = url.slice(cleanUrl.length);
      let parsed;
      try { parsed = new URL(cleanUrl); } catch (error) { return esc(url); }
      if (parsed.protocol !== "https:") return esc(url);
      return '<a href="' + esc(cleanUrl) + '" target="_blank" rel="noopener noreferrer">' + esc(cleanUrl) + "</a>" + esc(tail);
    });
  }

  while ((match = tagPattern.exec(input))) {
    output += safeText(input.slice(cursor, match.index));
    const rawTag = match[0];
    const parsedTag = /^<\s*(\/?)\s*([a-z]+)\b([^>]*)>$/i.exec(rawTag);
    if (!parsedTag) {
      output += esc(rawTag);
      cursor = tagPattern.lastIndex;
      continue;
    }
    const closing = Boolean(parsedTag[1]);
    const name = parsedTag[2].toLowerCase();
    const attributes = parsedTag[3];
    if (["b", "strong", "i", "em", "code"].includes(name)) {
      output += closing ? "</" + name + ">" : "<" + name + ">";
    } else if (name === "br") {
      if (!closing) output += "<br>";
    } else if (name === "a") {
      if (closing) {
        output += "</a>";
      } else {
        const hrefMatch = /\bhref\s*=\s*(["'])(https:\/\/[^"'\s<>]+)\1/i.exec(attributes);
        let safeHref = "";
        if (hrefMatch) {
          try {
            const parsed = new URL(hrefMatch[2]);
            if (parsed.protocol === "https:") safeHref = parsed.href;
          } catch (error) {}
        }
        output += safeHref
          ? '<a href="' + esc(safeHref) + '" target="_blank" rel="noopener noreferrer">'
          : "";
      }
    } else {
      output += esc(rawTag);
    }
    cursor = tagPattern.lastIndex;
  }
  output += safeText(input.slice(cursor));
  return output.replace(/\n/g, "<br>");
}

export function renderHelpView({ panel, esc, ru, openUrl, onConnect, onSupport, onAbout }) {
  if (!panel || !panel.isConnected) return;
  const copy = COPY[ru ? "ru" : "en"];
  const cards = copy.topics.map(function (topic, index) {
    return '<details class="cabin-card help-topic"><summary aria-controls="help-topic-' + index + '">' + esc(topic.title) +
      '</summary><div class="help-topic-copy" id="help-topic-' + index + '">' + sanitizeHelpHtml(topic.body, esc) + "</div></details>";
  }).join("");

  panel.innerHTML = '<section class="cabin-view is-active help-view" aria-labelledby="help-title">' +
    '<div class="cabin-card"><p class="card-label">' + esc(copy.title) + '</p><h2 id="help-title">' + esc(copy.title) + '</h2></div>' +
    '<div class="help-topics">' + cards + '</div>' +
    '<div class="cabin-card help-actions">' +
    '<button type="button" class="tg-button primary" data-help-connect>' + esc(copy.connect) + '</button>' +
    '<button type="button" class="tg-button quiet" data-help-support>' + esc(copy.support) + '</button>' +
    '<button type="button" class="tg-button quiet" data-help-about>' + esc(copy.about) + '</button>' +
    '</div></section>';

  function bind(selector, callback) {
    const button = panel.querySelector(selector);
    if (!button) return;
    button.addEventListener("click", function () {
      if (!panel.isConnected || typeof callback !== "function") return;
      callback();
    });
  }

  bind("[data-help-connect]", onConnect);
  bind("[data-help-support]", onSupport || function () { if (typeof openUrl === "function") openUrl(SUPPORT_URL); });
  bind("[data-help-about]", onAbout);
}
