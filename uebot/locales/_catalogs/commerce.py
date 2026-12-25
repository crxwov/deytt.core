import re


COMMERCE_TRANSLATIONS = {
    "ru": {
        "btn_buy_subscription": "💳 купить подписку", "btn_bonuses": "🎁 бонусы",
        "onboarding_text": "👋 <b>добро пожаловать в deytt</b>\n\nвыберите нужный раздел в меню.",
        "onboarding_open_channel": "📢 открыть канал",
        "onboarding_confirm": "✅ я подписался",
        "onboarding_skip": "продолжить без пробного",
        "onboarding_not_subscribed": "сначала подпишитесь на канал, затем нажмите кнопку ещё раз.",
        "onboarding_check_error": "не удалось проверить подписку. попробуйте ещё раз через минуту.",
        "trial_activated_alert": "готово", "tariffs_text": "💳 <b>выберите срок подписки</b>\n\nоплата проходит через Telegram Stars. доступ включится сразу после оплаты.",
        "tariff_button": "{months} мес. · ⭐ {stars}  (⭐ {monthly}/мес.){savings_suffix}", "bonuses_text": "🎁 <b>бонусы</b>\n\nпри оплате на длительный срок цена за месяц ниже.",
        "invoice_title": "сервис на {months} мес.", "invoice_description": "доступ к подписке для устройств", "invoice_label": "подписка на {months} мес.",
        "payment_success": "✅ <b>вам успешно начислена подписка {name}</b>\n\nустройств: {devices}\nсрок: {months} мес.\n\nможете пользоваться — откройте «мои ключи», чтобы подключиться.", "payment_unavailable": "этот тариф больше недоступен.",
        "payment_support_text": "🛟 <b>поддержка по оплате</b>\n\nнапишите нам, если платёж не зачислился, нужна помощь с возвратом или возник другой вопрос по оплате.",
        "subscription_active": "💎 подписка активна до: {expires_at}", "subscription_inactive": "💎 подписка: не активна", "subscription_unlimited": "без ограничения срока",
        "subscription_active_short": "💎 подписка: активно",
        "access_open": "💎 доступ: открыт",
        "subscription_required": "🔒 <b>нужна активная подписка</b>\n\nвыберите тариф, чтобы получить ключи и подключиться.",
        "plan_button_discount": "{name} · {devices} устр. — {price}",
        "promo_discount_details": "🎟 скидка {percent}%: {rubles_line} · {stars_line}",
    },
    "en": {"btn_buy_subscription": "💳 buy subscription", "btn_bonuses": "🎁 bonuses", "onboarding_text": "👋 <b>welcome to deytt</b>\n\nchoose a section from the menu.", "onboarding_open_channel": "📢 open channel", "onboarding_confirm": "✅ continue", "onboarding_skip": "continue", "onboarding_not_subscribed": "open the main menu to continue.", "onboarding_check_error": "could not continue. try again in a minute.", "trial_activated_alert": "done", "tariffs_text": "💳 <b>choose a subscription period</b>\n\npay securely with Telegram Stars. Access starts immediately after payment.", "tariff_button": "{months} mo. · ⭐ {stars}  (⭐ {monthly}/mo.){savings_suffix}", "bonuses_text": "🎁 <b>bonuses</b>\n\nLonger plans cost less per month.", "invoice_title": "сервис for {months} months", "invoice_description": "subscription access for devices", "invoice_label": "{months}-month subscription", "payment_success": "✅ <b>payment received</b>\n\nyour {months}-month subscription is active. Open My keys to connect.", "payment_unavailable": "this plan is no longer available.", "subscription_active": "💎 active until: {expires_at}", "subscription_active_short": "💎 subscription: active", "access_open": "💎 access: open", "subscription_inactive": "💎 subscription: inactive", "subscription_unlimited": "unlimited", "subscription_required": "🔒 <b>an active subscription is required</b>\n\nchoose a plan to get your keys.", "plan_button_discount": "{name} · {devices} devices — {price}", "promo_discount_details": "🎟 {percent}% discount: {rubles_line} · {stars_line}"},
    "uk": {"btn_buy_subscription": "💳 купити підписку", "btn_bonuses": "🎁 бонуси", "onboarding_text": "👋 <b>ласкаво просимо до deytt</b>\n\nоберіть потрібний розділ у меню.", "onboarding_open_channel": "📢 відкрити канал", "onboarding_confirm": "✅ продовжити", "onboarding_skip": "продовжити", "onboarding_not_subscribed": "відкрийте головне меню, щоб продовжити.", "onboarding_check_error": "не вдалося продовжити. спробуйте за хвилину.", "trial_activated_alert": "готово", "tariffs_text": "💳 <b>оберіть термін підписки</b>\n\nоплата через Telegram Stars, доступ увімкнеться одразу.", "tariff_button": "{months} міс. — ⭐ {stars}", "bonuses_text": "🎁 <b>бонуси</b>\n\nтриваліші тарифи коштують дешевше за місяць.", "invoice_title": "сервис на {months} міс.", "invoice_description": "доступ до підписки для пристроїв", "invoice_label": "підписка на {months} міс.", "payment_success": "✅ <b>оплату отримано</b>\n\nпідписку на {months} міс. активовано.", "payment_unavailable": "цей тариф більше недоступний.", "subscription_active": "💎 активна до: {expires_at}", "subscription_active_short": "💎 підписка: активна", "access_open": "💎 доступ: відкрито", "subscription_inactive": "💎 підписка: не активна", "subscription_unlimited": "без обмеження", "subscription_required": "🔒 <b>потрібна активна підписка</b>\n\nоберіть тариф, щоб отримати ключі.", "plan_button_discount": "{name} · {devices} пристр. — {price}", "promo_discount_details": "🎟 знижка {percent}%: {rubles_line} · {stars_line}"},
    "kk": {"btn_buy_subscription": "💳 жазылым сатып алу", "btn_bonuses": "🎁 бонустар", "onboarding_text": "👋 <b>deytt қызметіне қош келдіңіз</b>\n\nмәзірден қажетті бөлімді таңдаңыз.", "onboarding_open_channel": "📢 арнаны ашу", "onboarding_confirm": "✅ жалғастыру", "onboarding_skip": "жалғастыру", "onboarding_not_subscribed": "жалғастыру үшін негізгі мәзірді ашыңыз.", "onboarding_check_error": "жалғастыру мүмкін болмады. Бір минуттан кейін қайталаңыз.", "trial_activated_alert": "дайын", "tariffs_text": "💳 <b>жазылым мерзімін таңдаңыз</b>\n\nтөлем Telegram Stars арқылы, қолжетімділік бірден ашылады.", "tariff_button": "{months} ай — ⭐ {stars}", "bonuses_text": "🎁 <b>бонустар</b>\n\nұзақ мерзімді тарифтер айына арзанырақ.", "invoice_title": "сервис {months} айға", "invoice_description": "жазылымға қолжетімділік", "invoice_label": "{months} айға жазылым", "payment_success": "✅ <b>төлем қабылданды</b>\n\n{months} айлық жазылым белсендірілді.", "payment_unavailable": "бұл тариф енді қолжетімсіз.", "subscription_active": "💎 белсенді: {expires_at} дейін", "subscription_active_short": "💎 жазылым: белсенді", "access_open": "💎 қолжетімділік: ашық", "subscription_inactive": "💎 жазылым: белсенді емес", "subscription_unlimited": "мерзімсіз", "subscription_required": "🔒 <b>белсенді жазылым қажет</b>\n\nкілттерді алу үшін тариф таңдаңыз.", "plan_button_discount": "{name} · {devices} құрылғы — {price}", "promo_discount_details": "🎟 {percent}% жеңілдік: {rubles_line} · {stars_line}"},
}

# Device-based sales flow. The fallback in locales.t keeps this readable for
# languages that have not yet received dedicated copy.
COMMERCE_TRANSLATIONS["ru"].update({
    "btn_my_subscription": "💳 моя подписка",
    "plans_text": "💳 <b>выберите тариф</b>\n\nдоступ для устройств на один месяц. тариф «pro» рекомендуем для большинства пользователей.",
    "plan_button": "{name} · {devices} устр. — {rubles} ₽/мес.",
    "manual_plan_button": "⚙️ deytt./custom — настроить",
    "custom_selector_text": "⚙️ <b>{name}</b>\n\n📱 устройств: {devices}\n♾ трафик: безлимитный\n🕒 срок: {months} мес.\n🔌 прокси-трафик: {proxy_gb} ГБ\n\nстоимость: {rubles} ₽",
    "custom_confirm": "💳 перейти к оплате",
    "custom_proxy_only": "🔌 только прокси",
    "custom_proxy_only_selector_text": "🔌 <b>только прокси</b>\n\n📊 трафик: {gb} ГБ\n🕒 срок: {months} мес.\n💰 стоимость: {rubles} ₽",
    "custom_proxy_gb_value": "📊 {gb} ГБ",
    "custom_proxy_months_value": "🕒 {months} мес.",
    "custom_proxy_confirm": "перейти к оплате прокси",
    "custom_plan_selected": "💎 <b>{name}</b>\n{devices} устр. × {months} мес.\nстоимость: {rubles} ₽",
    "payment_method_text": "💳 <b>оплата тарифа {name}</b>\n📱 устройств: {devices}{proxy_line}\n💰 сумма: {rubles} ₽\n\nцена в Stars может быть немного выше обычной: курс Stars нестабилен, также учитывается комиссия.",
    "payment_proxy_only_text": "💳 <b>оплата тарифа {name}</b>{proxy_line}\n💰 сумма: {rubles} ₽\n\nцена в Stars может быть немного выше обычной: курс Stars нестабилен, также учитывается комиссия.",
    "pay_stars": "⭐ оплатить Stars",
    "pay_cards": "💳 СБП / карта",
    "open_payment": "💳 открыть оплату",
    "payment_link_created": "💳 <b>ссылка на оплату создана</b>\n\nтариф: {name}\nустройств: {devices}\nк оплате: {rubles} ₽\n\nнажмите «открыть оплату» и завершите платёж картой, через СБП или криптой.",
    "payment_expired": "⌛ <b>время оплаты истекло</b>\n\nплатёж отменён. если подписка ещё нужна, выберите тариф и создайте новую оплату.",
    "payment_success_devices": "✅ <b>устройства добавлены</b>\n\nтеперь в вашей подписке доступно устройств: {devices}.",
    "payment_success_proxy_only": "✅ <b>оплата прокси получена</b>\n\nваш прокси-трафик активирован на {months} мес.",
    "payment_link_proxy_only_created": "💳 <b>ссылка на оплату прокси создана</b>\n\nтрафик: {gb} ГБ\nсрок: {months} мес.\nк оплате: {rubles} ₽\n\nнажмите «открыть оплату» и завершите платёж.",
    "custom_subscription_text": "<blockquote>💳 <b>моя подписка</b>\n\nтариф: {name}\nустройств: {devices}\nактивна до: {expires_at}\nтрафик: безлимитный\n\nможно изменить тариф: новые устройства подключатся сразу, а купленные месяцы добавятся к текущему сроку. Ключи сохранятся.</blockquote>",
    "custom_change_plan": "⚙️ продлить / добавить устройства",
    "custom_upgrade_text": "⚙️ <b>{name}</b>\n\nустройств: {devices} → <b>{target_devices}</b>\nтекущий срок: <b>{expires_at}</b>\nпродление: <b>+{months} мес.</b>\n\n<b>доплата: {rubles} ₽</b>\n\n<blockquote>нажимайте «+», чтобы добавить устройства или месяцы.\nдоплата пересчитается автоматически.</blockquote>",
    "custom_upgrade_devices_text": "⚙️ <b>{name}</b>\n\nустройств: {devices} → <b>{target_devices}</b>\nдействует до: <b>{expires_at}</b> · срок не меняется\nпродление: <b>+{months} мес.</b>\n\n<b>доплата: {rubles} ₽</b>\n\n<blockquote>нажимайте «+», чтобы добавить устройства или месяцы.\nдоплата пересчитается автоматически.</blockquote>",
    "custom_upgrade_selected": "💳 <b>{name}</b>\n\nновый лимит: {devices} устр.\nсрок: {months_label}\nк оплате: {rubles} ₽",
    "custom_upgrade_months_value": "+{months} мес.",
    "custom_upgrade_no_change": "без изменений",
    "custom_devices_max": "у вас уже максимальный лимит — 30 устройств.",
    "custom_add_time": "🕒 продлить срок",
    "custom_add_time_value": "🕒 {months} мес.",
    "invoice_title": "{name}: подписка на {months} мес.",
    "invoice_description": "доступ к подписке для {devices} устройств",
    "invoice_label": "{name} · {devices} устр. · {months} мес.",
})

for _lang, _copy in {
    "en": {
        "plans_text": "💳 <b>choose a plan</b>\n\naccess for your devices. Pro is recommended.", "plan_button": "{code} · {devices} devices — {rubles} ₽/mo.", "manual_plan_button": "⚙️ choose a custom plan", "custom_devices_text": "⚙️ <b>custom plan</b>\n\nchoose the number of devices:", "custom_months_text": "⚙️ devices: {devices}\n\nchoose the subscription term:", "custom_plan_selected": "your plan: {devices} devices × {months} mo.\nprice: {rubles} ₽", "payment_method_text": "💳 plan: {devices} devices\nprice: {rubles} ₽ per month\n\nchoose a payment method:", "pay_stars": "⭐ pay with Stars", "pay_cards": "💳 SBP / card", "invoice_title": "сервис: {devices} devices for {months} months", "invoice_description": "happ and amneziawg access for {devices} devices", "invoice_label": "{devices} devices · {months} months",
    },
    "uk": {
        "plans_text": "💳 <b>оберіть тариф</b>\n\nдоступ для ваших пристроїв. Рекомендуємо Pro.", "plan_button": "{code} · {devices} пристр. — {rubles} ₽/міс.", "manual_plan_button": "⚙️ обрати тариф вручну", "custom_devices_text": "⚙️ <b>ручний тариф</b>\n\nоберіть кількість пристроїв:", "custom_months_text": "⚙️ пристроїв: {devices}\n\nоберіть термін підписки:", "custom_plan_selected": "ваш тариф: {devices} пристр. × {months} міс.\nціна: {rubles} ₽",        "payment_method_text": "💳 тариф: {devices} пристр.{proxy_line}\nціна: {rubles} ₽ за місяць\n\nоберіть спосіб оплати:", "pay_stars": "⭐ оплатити Stars", "pay_cards": "💳 СБП / картка", "invoice_title": "сервис: {devices} пристроїв на {months} міс.", "invoice_description": "доступ до happ та amneziawg для {devices} пристроїв", "invoice_label": "{devices} пристроїв · {months} міс.",
    },
    "kk": {
        "plans_text": "💳 <b>тарифті таңдаңыз</b>\n\nҚұрылғыларыңызға сервис. Pro тарифі ұсынылады.", "plan_button": "{code} · {devices} құрылғы — {rubles} ₽/ай", "manual_plan_button": "⚙️ тарифті қолмен таңдау", "custom_devices_text": "⚙️ <b>қолмен тариф</b>\n\nқұрылғылар санын таңдаңыз:", "custom_months_text": "⚙️ құрылғылар: {devices}\n\nжазылым мерзімін таңдаңыз:", "custom_plan_selected": "тарифіңіз: {devices} құрылғы × {months} ай\nбағасы: {rubles} ₽",        "payment_method_text": "💳 тариф: {devices} құрылғы{proxy_line}\nбағасы: айына {rubles} ₽\n\nтөлем әдісін таңдаңыз:", "pay_stars": "⭐ Stars арқылы төлеу", "pay_cards": "💳 СБП / карта", "invoice_title": "сервис: {devices} құрылғыға {months} ай", "invoice_description": "{devices} құрылғыға happ және amneziawg қолжетімділігі", "invoice_label": "{devices} құрылғы · {months} ай",
    },
}.items():
    COMMERCE_TRANSLATIONS[_lang].update(_copy)

for _translations in COMMERCE_TRANSLATIONS.values():
    _translations.pop("custom_devices_text", None)
    _translations.pop("custom_months_text", None)
    _translations.setdefault("custom_selector_text", COMMERCE_TRANSLATIONS["ru"]["custom_selector_text"])
    _translations.setdefault("custom_confirm", COMMERCE_TRANSLATIONS["ru"]["custom_confirm"])
    _translations.setdefault("open_payment", COMMERCE_TRANSLATIONS["ru"]["open_payment"])
    _translations.setdefault("payment_link_created", COMMERCE_TRANSLATIONS["ru"]["payment_link_created"])
    _translations.setdefault("payment_expired", COMMERCE_TRANSLATIONS["ru"]["payment_expired"])
    _translations.setdefault("btn_my_subscription", COMMERCE_TRANSLATIONS["ru"]["btn_my_subscription"])
    _translations.setdefault("payment_success_devices", COMMERCE_TRANSLATIONS["ru"]["payment_success_devices"])
    _translations.setdefault("payment_support_text", COMMERCE_TRANSLATIONS["ru"]["payment_support_text"])
    _translations.setdefault("custom_subscription_text", COMMERCE_TRANSLATIONS["ru"]["custom_subscription_text"])
    _translations.setdefault("custom_change_plan", COMMERCE_TRANSLATIONS["ru"]["custom_change_plan"])
    _translations.setdefault("custom_upgrade_text", COMMERCE_TRANSLATIONS["ru"]["custom_upgrade_text"])
    _translations.setdefault("custom_upgrade_devices_text", COMMERCE_TRANSLATIONS["ru"]["custom_upgrade_devices_text"])
    _translations.setdefault("custom_upgrade_selected", COMMERCE_TRANSLATIONS["ru"]["custom_upgrade_selected"])
    _translations.setdefault("custom_upgrade_months_value", COMMERCE_TRANSLATIONS["ru"]["custom_upgrade_months_value"])
    _translations.setdefault("custom_upgrade_no_change", COMMERCE_TRANSLATIONS["ru"]["custom_upgrade_no_change"])

for _lang, _translations in COMMERCE_TRANSLATIONS.items():
    if _lang == "ru":
        continue
    _translations.update({
        "plan_button": "{name} · {devices} devices — {rubles} ₽/mo.",
        "manual_plan_button": "⚙️ deytt./custom — configure",
        "custom_selector_text": "⚙️ <b>{name}</b>\n\n📱 devices: {devices}\n♾ traffic: unlimited\n🕒 period: {months} mo.\n🔌 proxy traffic: {proxy_gb} GB\n\nprice: {rubles} ₽",
        "custom_plan_selected": "💎 <b>{name}</b>\n{devices} devices × {months} mo.\nprice: {rubles} ₽",
        "custom_proxy_only": "🔌 proxy only",
        "custom_proxy_only_selector_text": "🔌 <b>proxy only</b>\n\n📊 traffic: {gb} GB\n🕒 period: {months} mo.\n💰 price: {rubles} ₽",
        "custom_proxy_gb_value": "📊 {gb} GB",
        "custom_proxy_months_value": "🕒 {months} mo.",
        "custom_proxy_confirm": "pay for proxy",
        "payment_method_text": "💳 <b>payment for {name}</b>\n📱 devices: {devices}{proxy_line}\n💰 amount: {rubles} ₽\n\nStars price may be slightly higher: the Stars rate is unstable and a fee is included.",
        "payment_proxy_only_text": "💳 <b>payment for {name}</b>{proxy_line}\n💰 amount: {rubles} ₽\n\nStars price may be slightly higher: the Stars rate is unstable and a fee is included.",
        "payment_success_proxy_only": "✅ <b>proxy payment received</b>\n\nyour proxy traffic is active for {months} months.",
        "payment_link_proxy_only_created": "💳 <b>proxy payment link created</b>\n\ntraffic: {gb} GB\nperiod: {months} mo.\namount: {rubles} ₽\n\nopen the payment link to finish.",
        "invoice_title": "{name}: сервис for {months} months",
        "invoice_description": "subscription access for {devices} devices",
        "invoice_label": "{name} · {devices} devices · {months} months",
    })

# Every supported locale must have dedicated copy for the device-based flow.
# These keys used to be populated with Russian values by the fallback loop
# above, which made a language switch appear to work while payment screens
# silently stayed in Russian.
COMMERCE_TRANSLATIONS["en"].update({
    "tariff_button": "{months} mo. · ⭐ {stars}",
    "payment_success": "✅ <b>payment received</b>\n\n{name} subscription for {months} months is active.\n\ndevices: {devices}\n\nopen My keys to connect.",
    "btn_my_subscription": "💳 my subscription",
    "custom_confirm": "continue to payment",
    "open_payment": "💳 open payment",
    "payment_link_created": "💳 <b>payment link created</b>\n\nplan: {name}\ndevices: {devices}\ntotal: {rubles} ₽\n\ntap “open payment” and complete the payment by card, SBP, or crypto.",
    "payment_expired": "⌛ <b>payment time expired</b>\n\nthe payment was cancelled. choose a plan and create a new payment if you still need the subscription.",
    "payment_success_devices": "✅ <b>devices added</b>\n\nyour subscription now includes {devices} devices.",
    "payment_support_text": "🛟 <b>payment support</b>\n\ncontact us if your payment was not credited, you need help with a refund, or you have another payment question.",
    "custom_subscription_text": "<blockquote>💳 <b>my subscription</b>\n\nplan: {name}\ndevices: {devices}\nactive until: {expires_at}\ntraffic: unlimited\n\nyou can change the plan: new devices apply immediately and purchased months stack on top of the remaining term. Your keys stay.</blockquote>",
    "custom_change_plan": "⚙️ change plan",
    "custom_devices_max": "you already have the maximum limit of 30 devices.",
    "custom_add_time": "🕒 extend term",
    "custom_add_time_value": "🕒 {months} mo.",
    "invoice_title": "{name}: subscription for {months} months",
    "custom_upgrade_text": "⚙️ <b>{name}</b>\n\ncurrent: {devices} devices until {expires_at}\n\ndevices: +{extra_devices} (limit {target_devices})\nterm: +{months} mo.\ntotal: {rubles} ₽\n\ndevices are added to the current plan right away and months stack on top of the remaining term.",
    "custom_upgrade_selected": "💳 <b>{name}</b>\n\nnew limit: {devices} devices\nterm: {months_label}\ntotal: {rubles} ₽",
    "custom_upgrade_months_value": "+{months} mo.",
    "custom_upgrade_no_change": "no change",
})

COMMERCE_TRANSLATIONS["uk"].update({
    "tariff_button": "{months} міс. · ⭐ {stars}",
    "payment_success": "✅ <b>оплату отримано</b>\n\nпідписку «{name}» на {months} міс. активовано.\n\nпристроїв: {devices}\n\nвідкрийте «мої ключі», щоб підключитися.",
    "btn_my_subscription": "💳 моя підписка",
    "custom_confirm": "перейти до оплати",
    "open_payment": "💳 відкрити оплату",
    "payment_link_created": "💳 <b>посилання на оплату створено</b>\n\nтариф: {name}\nпристроїв: {devices}\nдо сплати: {rubles} ₽\n\nнатисніть «відкрити оплату» та завершіть платіж карткою, через СБП або криптовалютою.",
    "payment_expired": "⌛ <b>час оплати минув</b>\n\nплатіж скасовано. якщо підписка ще потрібна, оберіть тариф і створіть нову оплату.",
    "payment_success_devices": "✅ <b>пристрої додано</b>\n\nтепер у вашій підписці доступно пристроїв: {devices}.",
    "payment_support_text": "🛟 <b>підтримка щодо оплати</b>\n\nнапишіть нам, якщо платіж не зараховано, потрібна допомога з поверненням коштів або виникло інше питання щодо оплати.",
    "custom_subscription_text": "<blockquote>💳 <b>моя підписка</b>\n\nтариф: {name}\nпристроїв: {devices}\nактивна до: {expires_at}\nтрафік: безлімітний\n\nможно змінити тариф: нові пристрої підключаться одразу, а куплені місяці додадуться до поточного терміну. Ключі збережуться.</blockquote>",
    "custom_change_plan": "⚙️ змінити тариф",
    "custom_devices_max": "у вас уже максимальний ліміт — 30 пристроїв.",
    "custom_add_time": "🕒 продовжити термін",
    "custom_add_time_value": "🕒 {months} міс.",
    "invoice_title": "{name}: підписка на {months} міс.",
    "custom_upgrade_text": "⚙️ <b>{name}</b>\n\nзараз: {devices} пристр. до {expires_at}\n\nпристрої: +{extra_devices} (ліміт {target_devices})\nтермін: +{months} міс.\nдо сплати: {rubles} ₽\n\nпристрої додаються до поточної підписки одразу, а термін додається до залишку — чекати завершення не потрібно.",
    "custom_upgrade_selected": "💳 <b>{name}</b>\n\nновий ліміт: {devices} пристр.\nтермін: {months_label}\nдо сплати: {rubles} ₽",
    "custom_upgrade_months_value": "+{months} міс.",
    "custom_upgrade_no_change": "без змін",
})

COMMERCE_TRANSLATIONS["kk"].update({
    "tariff_button": "{months} ай · ⭐ {stars}",
    "payment_success": "✅ <b>төлем қабылданды</b>\n\n{months} айға «{name}» жазылымы іске қосылды.\n\nқұрылғылар: {devices}\n\nқосылу үшін «менің кілттерім» бөлімін ашыңыз.",
    "btn_my_subscription": "💳 менің жазылымым",
    "custom_confirm": "төлемге өту",
    "open_payment": "💳 төлемді ашу",
    "payment_link_created": "💳 <b>төлем сілтемесі жасалды</b>\n\nтариф: {name}\nқұрылғылар: {devices}\nтөлем сомасы: {rubles} ₽\n\n«төлемді ашу» түймесін басып, картамен, СБП немесе криптовалютамен төлеңіз.",
    "payment_expired": "⌛ <b>төлем уақыты аяқталды</b>\n\nтөлем тоқтатылды. жазылым әлі қажет болса, тариф таңдап, жаңа төлем жасаңыз.",
    "payment_success_devices": "✅ <b>құрылғылар қосылды</b>\n\nжазылымыңызда енді {devices} құрылғы қолжетімді.",
    "payment_support_text": "🛟 <b>төлем бойынша қолдау</b>\n\nтөлем есепке алынбаса, ақшаны қайтаруға көмек керек болса немесе басқа сұрағыңыз болса, бізге жазыңыз.",
    "custom_subscription_text": "<blockquote>💳 <b>менің жазылымым</b>\n\nтариф: {name}\nқұрылғылар: {devices}\n{expires_at} дейін белсенді\nтрафик: шексіз\n\nтарифті өзгертуге болады: жаңа құрылғылар бірден қосылады, сатып алынған айлар қалған мерзімге қосылады. Кілттер сақталады.</blockquote>",
    "custom_change_plan": "⚙️ тарифті өзгерту",
    "custom_devices_max": "сізде 30 құрылғыдан тұратын ең жоғары шек орнатылған.",
    "custom_add_time": "🕒 мерзімді ұзарту",
    "custom_add_time_value": "🕒 {months} ай",
    "invoice_title": "{name}: {months} айлық жазылым",
    "custom_upgrade_text": "⚙️ <b>{name}</b>\n\nқазір: {devices} құрылғы, {expires_at} дейін\n\nқұрылғылар: +{extra_devices} (шектеу {target_devices})\nмерзім: +{months} ай\nтөлем сомасы: {rubles} ₽\n\nқұрылғылар ағымдағы жазылымға бірден қосылады, мерзім қалдыққа қосылады — аяқталуын күтудің қажеті жоқ.",
    "custom_upgrade_selected": "💳 <b>{name}</b>\n\nжаңа шек: {devices} құрылғы\nмерзім: {months_label}\nтөлем сомасы: {rubles} ₽",
    "custom_upgrade_months_value": "+{months} ай",
    "custom_upgrade_no_change": "өзгеріссіз",
})

# ── Прокси-аддон и «Мой трафик» (выдача через vpn-admin) ──────────────────
COMMERCE_TRANSLATIONS["ru"].update({
    "btn_traffic": "📊 мой трафик",
    "proxy_off_button": "🔌 прокси: нет",
    "proxy_on_button": "🔌 прокси: да",
    "proxy_gb_value": "🔌 {gb} ГБ",
    "proxy_line": "🔌 прокси: {gb} ГБ на {months} мес. — +{rubles} ₽",
    "proxy_paid_text": "🔌 <b>вам создались прокси-ключи</b>\n\nдобавьте любой в Telegram: настройки → сеть → прокси:\n\n{keys}\n\n💠 общий лимит: <b>{gb} ГБ</b> на все серверы до {until}.\n📊 следить за расходом — «мой трафик» в меню.",
    "proxy_renewed_text": "🔌 <b>лимит прокси продлён</b>\n\nтеперь всего: <b>{gb} ГБ</b> до {until}.\n📊 остаток — «мой трафик» в меню.",
    "proxy_keys_none": "• ключи уже разворачиваются на серверах, чуть позже появятся в «мой трафик»",
    "awg_paid_text": "🛡 <b>ключ amneziawg создан</b>\n\n<a href=\"{link}\">добавить в приложение</a>\n\nлимит: <b>{gb} ГБ</b> до {until}. 📊 расход — «мой трафик».",
    "awg_renewed_text": "🛡 <b>лимит amneziawg продлён</b>: {gb} ГБ до {until}. действующий ключ сохраняется.",
    "proxy_grant_failed": "⚠️ не удалось создать прокси-ключи",
    "awg_grant_failed": "⚠️ не удалось создать ключ amneziawg",
    "grants_support_hint": "оплата зачислена. напишите в <a href=\"https://t.me/deytt_support\">поддержку</a> — донастроим доступ.",
    "traffic_title": "📊 <b>мой трафик</b>",
    "traffic_proxy": "📡 mtproto\n<code>{bar}</code> {used} / {quota} ГБ · {percent}% · {days} дн.",
    "traffic_proxy_key": "• <a href=\"{link}\">{server}</a> · {used} ГБ",
    "traffic_awg_key": "• {server} · {used} ГБ",
    "traffic_proxy_none": "📡 mtproto — тариф не подключён",
    "traffic_awg": "🛡️ amneziawg\n<code>{bar}</code> {used} / {quota} ГБ · {percent}% · {days} дн.",
    "traffic_awg_none": "🛡 amneziawg — квота не подключена",
    "traffic_unavailable": "⚠️ данные о трафике временно недоступны — попробуйте позже.",
})
COMMERCE_TRANSLATIONS["en"].update({
    "btn_traffic": "📊 my traffic",
    "proxy_off_button": "🔌 proxy: no",
    "proxy_on_button": "🔌 proxy: yes",
    "proxy_gb_value": "🔌 {gb} GB",
    "proxy_line": "🔌 proxy: {gb} GB for {months} mo. — +{rubles} ₽",
    "proxy_paid_text": "🔌 <b>your proxy keys are ready</b>\n\nadd any in Telegram: settings → network → proxy:\n\n{keys}\n\n💠 shared limit: <b>{gb} GB</b> across all servers until {until}.\n📊 track usage — “my traffic” in the menu.",
    "proxy_renewed_text": "🔌 <b>proxy limit extended</b>\n\ntotal now: <b>{gb} GB</b> until {until}.\n📊 balance — “my traffic” in the menu.",
    "proxy_keys_none": "• keys are still deploying, they will show up in “my traffic” shortly",
    "awg_paid_text": "🛡 <b>amneziawg key created</b>\n\n<a href=\"{link}\">add to app</a>\n\nlimit: <b>{gb} GB</b> until {until}. 📊 usage — “my traffic”.",
    "awg_renewed_text": "🛡 <b>amneziawg limit extended</b>: {gb} GB until {until}. your current key stays valid.",
    "proxy_grant_failed": "⚠️ could not create proxy keys",
    "awg_grant_failed": "⚠️ could not create the amneziawg key",
    "grants_support_hint": "payment is credited. write to <a href=\"https://t.me/deytt_support\">support</a> — we will finish the setup.",
    "traffic_title": "📊 <b>my traffic</b>",
    "traffic_proxy": "📡 mtproto\n<code>{bar}</code> {used} / {quota} GB · {percent}% · {days} d left",
    "traffic_proxy_key": "• <a href=\"{link}\">{server}</a> · {used} GB",
    "traffic_awg_key": "• {server} · {used} GB",
    "traffic_proxy_none": "📡 mtproto — no plan connected",
    "traffic_awg": "🛡️ amneziawg\n<code>{bar}</code> {used} / {quota} GB · {percent}% · {days} d left",
    "traffic_awg_none": "🛡 amneziawg — no quota yet",
    "traffic_unavailable": "⚠️ traffic data is temporarily unavailable — try again later.",
})
COMMERCE_TRANSLATIONS["uk"].update({
    "btn_traffic": "📊 мій трафік",
    "proxy_off_button": "🔌 проксі: ні",
    "proxy_on_button": "🔌 проксі: так",
    "proxy_gb_value": "🔌 {gb} ГБ",
    "proxy_line": "🔌 проксі: {gb} ГБ на {months} міс. — +{rubles} ₽",
    "proxy_paid_text": "🔌 <b>вам створено проксі-ключі</b>\n\nдодайте будь-який у Telegram: налаштування → мережа → проксі:\n\n{keys}\n\n💠 спільний ліміт: <b>{gb} ГБ</b> на всі сервери до {until}.\n📊 стежити за витратою — «мій трафік» у меню.",
    "proxy_renewed_text": "🔌 <b>ліміт проксі продовжено</b>\n\nусього: <b>{gb} ГБ</b> до {until}.\n📊 залишок — «мій трафік» у меню.",
    "proxy_keys_none": "• ключі ще розгортаються, незабаром з’являться в «мій трафік»",
    "awg_paid_text": "🛡 <b>ключ amneziawg створено</b>\n\n<a href=\"{link}\">додати в застосунок</a>\n\nліміт: <b>{gb} ГБ</b> до {until}. 📊 витрата — «мій трафік».",
    "awg_renewed_text": "🛡 <b>ліміт amneziawg продовжено</b>: {gb} ГБ до {until}. чинний ключ зберігається.",
    "proxy_grant_failed": "⚠️ не вдалося створити проксі-ключі",
    "awg_grant_failed": "⚠️ не вдалося створити ключ amneziawg",
    "grants_support_hint": "оплату зараховано. напишіть у <a href=\"https://t.me/deytt_support\">підтримку</a> — доналагодимо доступ.",
    "traffic_title": "📊 <b>мій трафік</b>",
    "traffic_proxy": "📡 mtproto\n<code>{bar}</code> {used} / {quota} ГБ · {percent}% · {days} дн.",
    "traffic_proxy_key": "• <a href=\"{link}\">{server}</a> · {used} ГБ",
    "traffic_awg_key": "• {server} · {used} ГБ",
    "traffic_proxy_none": "📡 mtproto — тариф не підключено",
    "traffic_awg": "🛡️ amneziawg\n<code>{bar}</code> {used} / {quota} ГБ · {percent}% · {days} дн.",
    "traffic_awg_none": "🛡 amneziawg — квоту не підключено",
    "traffic_unavailable": "⚠️ дані про трафік тимчасово недоступні — спробуйте пізніше.",
})
COMMERCE_TRANSLATIONS["kk"].update({
    "btn_traffic": "📊 менің трафигім",
    "proxy_off_button": "🔌 прокси: жоқ",
    "proxy_on_button": "🔌 прокси: бар",
    "proxy_gb_value": "🔌 {gb} ГБ",
    "proxy_line": "🔌 прокси: {gb} ГБ {months} ай — +{rubles} ₽",
    "proxy_paid_text": "🔌 <b>сізге прокси кілттері жасалды</b>\n\nкез келгенін Telegram-ға қосыңыз: параметтер → желі → прокси:\n\n{keys}\n\n💠 ортақ лимит: <b>{gb} ГБ</b> барлық серверге, {until} дейін.\n📊 шығынды бақылау — мәзірдегі «менің трафигім».",
    "proxy_renewed_text": "🔌 <b>прокси лимиті ұзартылды</b>\n\nбарлығы: <b>{gb} ГБ</b>, {until} дейін.\n📊 қалдығы — «менің трафигім».",
    "proxy_keys_none": "• кілттер серверлерде таратылуда, аздап өткен соң «менің трафигімде» шығады",
    "awg_paid_text": "🛡 <b>amneziawg кілті жасалды</b>\n\n<a href=\"{link}\">қосымшаға қосу</a>\n\nлимит: <b>{gb} ГБ</b>, {until} дейін. 📊 шығын — «менің трафигім».",
    "awg_renewed_text": "🛡 <b>amneziawg лимиті ұзартылды</b>: {gb} ГБ, {until} дейін. қолданыстағы кілт сақталады.",
    "proxy_grant_failed": "⚠️ прокси кілттерін жасау мүмкін болмады",
    "awg_grant_failed": "⚠️ amneziawg кілті жасалмады",
    "grants_support_hint": "төлем түсті. <a href=\"https://t.me/deytt_support\">қолдауға</a> жазыңыз — қолжетімділікті реттейміз.",
    "traffic_title": "📊 <b>менің трафигім</b>",
    "traffic_proxy": "📡 mtproto\n<code>{bar}</code> {used} / {quota} ГБ · {percent}% · {days} күн.",
    "traffic_proxy_key": "• <a href=\"{link}\">{server}</a> · {used} ГБ",
    "traffic_awg_key": "• {server} · {used} ГБ",
    "traffic_proxy_none": "📡 mtproto — тариф қосылмаған",
    "traffic_awg": "🛡️ amneziawg\n<code>{bar}</code> {used} / {quota} ГБ · {percent}% · {days} күн.",
    "traffic_awg_none": "🛡 amneziawg — квота қосылмаған",
    "traffic_unavailable": "⚠️ трафик туралы деректер уақытша қолжетімсіз — кейінірек байқап көріңіз.",
})

COMMERCE_TRANSLATIONS["ru"].update({
    "proxy_only_keys_text": "🔌 <b>подключён только тариф mtproto</b>\n\nосновные ключи в этот тариф не входят. откройте раздел «mtproto», чтобы посмотреть ссылки и расход.",
    "keys_manage_proxy": "🔌 mtproto",
    "keys_proxy_title": "📡 mtproto для Telegram",
    "keys_proxy_state": "<code>{bar}</code> {used} / {quota} ГБ · {percent}% · {days} дн.",
    "keys_proxy_key": "• <a href=\"{link}\">добавить {server}</a> — {used} ГБ",
    "keys_proxy_hint": "нажми на страну, чтобы добавить mtproto в Telegram. квота общая для всех ссылок.",
    "keys_proxy_none": "📡 mtproto ещё не подключён.\n\nнажми «подключить», чтобы создать план на 100 ГБ на 30 дней и выбрать страну в Telegram.",
    "keys_proxy_get": "🎁 подключить · 100 ГБ / 30 дней",
    "keys_proxy_refresh": "🔄 обновить ссылки",
    "traffic_region_nl": "Нидерланды",
    "traffic_region_de": "Германия",
    "traffic_region_fi": "Финляндия",
    "traffic_region_ru": "Россия",
    "traffic_region_main": "основной сервер",
    "traffic_region_other": "другой сервер",
})

COMMERCE_TRANSLATIONS["en"].update({
    "proxy_only_keys_text": "🔌 <b>only mtproto plan is active</b>\n\nmain keys are not included. Open the mtproto section to view links and usage.",
    "keys_manage_proxy": "🔌 mtproto",
    "keys_proxy_title": "📡 mtproto for Telegram",
    "keys_proxy_state": "<code>{bar}</code> {used} / {quota} GB · {percent}% · {days} d left",
    "keys_proxy_key": "• <a href=\"{link}\">add {server}</a> — {used} GB",
    "keys_proxy_hint": "tap a country to add mtproto in Telegram. one quota covers all links.",
    "keys_proxy_none": "📡 mtproto isn't connected yet.\n\ntap «connect» to create a 100 GB plan for 30 days, then choose a country in Telegram.",
    "keys_proxy_get": "🎁 connect · 100 GB / 30 days",
    "keys_proxy_refresh": "🔄 refresh links",
    "traffic_region_nl": "Netherlands",
    "traffic_region_de": "Germany",
    "traffic_region_fi": "Finland",
    "traffic_region_ru": "Russia",
    "traffic_region_main": "main server",
    "traffic_region_other": "other server",
})

COMMERCE_TRANSLATIONS["uk"].update({
    "proxy_only_keys_text": "🔌 <b>активний лише тариф mtproto</b>\n\nосновні ключі до цього тарифу не входять. відкрийте розділ «mtproto», щоб переглянути посилання та витрати.",
    "keys_manage_proxy": "🔌 mtproto",
    "keys_proxy_title": "📡 mtproto для Telegram",
    "keys_proxy_state": "<code>{bar}</code> {used} / {quota} ГБ · {percent}% · {days} дн.",
    "keys_proxy_key": "• <a href=\"{link}\">додати {server}</a> — {used} ГБ",
    "keys_proxy_hint": "натисніть на країну, щоб додати mtproto в Telegram. квота спільна для всіх посилань.",
    "keys_proxy_none": "📡 mtproto ще не підключено.\n\nнатисніть «підключити», щоб створити план на 100 ГБ на 30 днів і обрати країну в Telegram.",
    "keys_proxy_get": "🎁 підключити · 100 ГБ / 30 днів",
    "keys_proxy_refresh": "🔄 оновити посилання",
    "traffic_region_nl": "Нідерланди",
    "traffic_region_de": "Німеччина",
    "traffic_region_fi": "Фінляндія",
    "traffic_region_ru": "росія",
    "traffic_region_main": "основний сервер",
    "traffic_region_other": "інший сервер",
})

COMMERCE_TRANSLATIONS["kk"].update({
    "proxy_only_keys_text": "🔌 <b>тек mtproto тарифі белсенді</b>\n\nнегізгі кілттер бұл тарифке кірмейді. сілтемелер мен шығынды көру үшін mtproto бөліміне өтіңіз.",
    "keys_manage_proxy": "🔌 mtproto",
    "keys_proxy_title": "📡 mtproto Telegram үшін",
    "keys_proxy_state": "<code>{bar}</code> {used} / {quota} ГБ · {percent}% · {days} күн",
    "keys_proxy_key": "• <a href=\"{link}\">{server} қосу</a> — {used} ГБ",
    "keys_proxy_hint": "Telegram-ға mtproto қосу үшін елді таңдаңыз. бір квота барлық сілтемеге ортақ.",
    "keys_proxy_none": "📡 mtproto әлі қосылмаған.\n\n100 ГБ-тық 30 күндік жоспар жасап, Telegram-да елді таңдау үшін «қосу» түймесін басыңыз.",
    "keys_proxy_get": "🎁 қосу · 100 ГБ / 30 күн",
    "keys_proxy_refresh": "🔄 сілтемелерді жаңарту",
    "traffic_region_nl": "Нидерланды",
    "traffic_region_de": "Германия",
    "traffic_region_fi": "Финляндия",
    "traffic_region_ru": "Ресей",
    "traffic_region_main": "негізгі сервер",
    "traffic_region_other": "басқа сервер",
})

# Встроенная месячная квота amneziawg. Дополнительный объём выбирается на
# экране оплаты; отсутствие аддона означает включённые 30 ГБ.
COMMERCE_TRANSLATIONS["ru"].update({
    "awg_quota_off_button": "🛡 amneziawg: добавить объём",
    "awg_quota_on_button": "🛡 amneziawg: убрать добавку",
    "awg_extra_gb_value": "🛡 +{gb} ГБ",
    "awg_included_line": "🛡 amneziawg: {gb} ГБ включено",
    "awg_quota_line": "🛡 amneziawg: {gb} ГБ на {months} мес. — +{rubles} ₽",
})
COMMERCE_TRANSLATIONS["en"].update({
    "awg_quota_off_button": "🛡 amneziawg: add traffic",
    "awg_quota_on_button": "🛡 amneziawg: remove extra",
    "awg_extra_gb_value": "🛡 +{gb} GB",
    "awg_included_line": "🛡 amneziawg: {gb} GB included",
    "awg_quota_line": "🛡 amneziawg: {gb} GB for {months} mo. — +{rubles} ₽",
})
COMMERCE_TRANSLATIONS["uk"].update({
    "awg_quota_off_button": "🛡 amneziawg: додати обсяг",
    "awg_quota_on_button": "🛡 amneziawg: прибрати додаток",
    "awg_extra_gb_value": "🛡 +{gb} ГБ",
    "awg_included_line": "🛡 amneziawg: {gb} ГБ включено",
    "awg_quota_line": "🛡 amneziawg: {gb} ГБ на {months} міс. — +{rubles} ₽",
})
COMMERCE_TRANSLATIONS["kk"].update({
    "awg_quota_off_button": "🛡 amneziawg: көлем қосу",
    "awg_quota_on_button": "🛡 amneziawg: қосымшаны алып тастау",
    "awg_extra_gb_value": "🛡 +{gb} ГБ",
    "awg_included_line": "🛡 amneziawg: {gb} ГБ қосылған",
    "awg_quota_line": "🛡 amneziawg: {gb} ГБ, {months} ай — +{rubles} ₽",
})

# User-facing terminology only. Internal translation keys, callback data and
# API fields remain proxy-compatible so existing payments and subscriptions do
# not break while the bot presents the feature as mtproto.
_VISIBLE_MTPROTO_RENAMES = (
    ("прокси-трафик", "mtproto-трафик"),
    ("прокси-ключі", "mtproto-ключі"),
    ("прокси-ключи", "mtproto-ключи"),
    ("прокси-тариф", "mtproto-тариф"),
    ("проксі-ключі", "mtproto-ключі"),
    ("проксиі", "mtproto"),
    ("прокси", "mtproto"),
    ("проксі", "mtproto"),
    ("Прокси", "mtproto"),
    ("proxy", "mtproto"),
    ("Proxy", "mtproto"),
)
for _translations in COMMERCE_TRANSLATIONS.values():
    for _key, _value in list(_translations.items()):
        if isinstance(_value, str):
            _parts = re.split(r"(\{[^{}]*\})", _value)
            for _index in range(0, len(_parts), 2):
                for _old, _new in _VISIBLE_MTPROTO_RENAMES:
                    _parts[_index] = _parts[_index].replace(_old, _new)
            _value = "".join(_parts)
            _translations[_key] = _value
