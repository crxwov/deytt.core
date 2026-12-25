const copy = {
  ru: {
    title: "Подписка готова",
    description: "Нажмите кнопку, чтобы добавить её в приложение.",
    launch: "Добавить в deytt.connect",
    hint: "Приложение должно быть установлено на этом устройстве.",
    error: "Не удалось прочитать ссылку. Вернитесь в бот и нажмите кнопку ещё раз.",
  },
  en: {
    title: "Subscription ready",
    description: "Tap the button to add it to the app.",
    launch: "Add to deytt.connect",
    hint: "The app must be installed on this device.",
    error: "The link could not be read. Return to the bot and tap the button again.",
  },
  kk: {
    title: "Жазылым дайын",
    description: "Оны қолданбаға қосу үшін батырманы басыңыз.",
    launch: "deytt.connect қолданбасына қосу",
    hint: "Қолданба осы құрылғыда орнатылған болуы керек.",
    error: "Сілтемені оқу мүмкін болмады. Ботқа оралып, батырманы қайта басыңыз.",
  },
  uk: {
    title: "Підписка готова",
    description: "Натисніть кнопку, щоб додати її в застосунок.",
    launch: "Додати в deytt.connect",
    hint: "Застосунок має бути встановлений на цьому пристрої.",
    error: "Не вдалося прочитати посилання. Поверніться в бот і натисніть кнопку ще раз.",
  },
};

const params = new URLSearchParams(window.location.search);
const lang = params.get("lang");
const language = Object.prototype.hasOwnProperty.call(copy, lang) ? lang : "ru";
const strings = copy[language];
document.documentElement.lang = language;
document.title = strings.title + " — deytt.connect";
document.getElementById("title").textContent = strings.title;
document.getElementById("description").textContent = strings.description;
document.getElementById("launch").textContent = strings.launch;
document.getElementById("hint").textContent = strings.hint;

const subscriptionValue = new URLSearchParams(window.location.hash.slice(1)).get("url");
if (!subscriptionValue) {
  window.location.replace("/connect");
}
// The subscription secret stays in the URL fragment and is never sent to nginx.
window.history.replaceState(null, "", window.location.pathname + window.location.search);

try {
  const subscriptionUrl = new URL(subscriptionValue || "");
  if (
    subscriptionUrl.protocol !== "https:" ||
    subscriptionUrl.hostname !== "deytt.space" ||
    subscriptionUrl.port !== "" ||
    subscriptionUrl.username !== "" ||
    subscriptionUrl.password !== "" ||
    !/^\/sub\/token(?:\/|$)/.test(subscriptionUrl.pathname)
  ) {
    throw new TypeError("Invalid subscription link");
  }

  document.getElementById("launch").href =
    "deytt.connect://import?url=" + encodeURIComponent(subscriptionUrl.href);
  document.getElementById("launch").hidden = false;
} catch {
  const error = document.getElementById("error");
  error.textContent = strings.error;
  error.hidden = false;
  document.getElementById("description").hidden = true;
  document.getElementById("hint").hidden = true;
}
