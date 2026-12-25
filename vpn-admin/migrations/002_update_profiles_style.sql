-- Миграция: Обновление стилей display_name и оптимизация профилей
-- Дата: 2026-07-26 (исправлена 2026-07-30)
-- Описание:
--   1. Создаёт недостающие профили (yandex_proxy)
--   2. Оставляет 3 активных профиля: apple + yandex + google
--   3. Деактивирует остальные существующие профили (microsoft, cloudflare)
--   4. Обновляет display_name всех профилей
-- Примечание: идемпотентная миграция, безопасна для повторного запуска

BEGIN;

-- === 0. Создаём недостающие профили ===

-- yandex_proxy не создавался в миграции 001 — добавляем
INSERT INTO obfuscation_profiles (protocol, name, display_name, description, config_json, port, is_active)
VALUES ('hysteria2', 'yandex_proxy', 'русский', 'Маскировка под Yandex (salamander obfs)',
 '{"masquerade_type": "proxy", "masquerade_url": "https://ya.ru", "sni": "ya.ru", "rewrite_host": true}',
 8447, TRUE)
ON CONFLICT (name) DO NOTHING;

-- === 1. Активные профили (3 штуки) ===

UPDATE obfuscation_profiles 
SET display_name = 'зарубежный', is_active = TRUE, updated_at = NOW()
WHERE name = 'apple_proxy' AND protocol = 'hysteria2';

UPDATE obfuscation_profiles 
SET display_name = 'русский', is_active = TRUE, updated_at = NOW()
WHERE name = 'yandex_proxy' AND protocol = 'hysteria2';

UPDATE obfuscation_profiles 
SET display_name = 'запасной', is_active = TRUE, updated_at = NOW()
WHERE name = 'google_proxy' AND protocol = 'hysteria2';

-- === 2. Деактивируем остальные СУЩЕСТВУЮЩИЕ профили ===
-- (только те, что реально есть в БД — microsoft и cloudflare из миграции 001)

UPDATE obfuscation_profiles 
SET is_active = FALSE, updated_at = NOW()
WHERE name IN ('microsoft_proxy', 'cloudflare_proxy')
AND protocol = 'hysteria2';

-- === 3. Обновляем display_name деактивированных профилей ===

UPDATE obfuscation_profiles SET display_name = 'microsoft', updated_at = NOW() 
WHERE name = 'microsoft_proxy' AND protocol = 'hysteria2';

UPDATE obfuscation_profiles SET display_name = 'cloudflare', updated_at = NOW() 
WHERE name = 'cloudflare_proxy' AND protocol = 'hysteria2';

-- === 4. Обновляем AWG профили ===

UPDATE obfuscation_profiles 
SET display_name = 'основной', updated_at = NOW()
WHERE name = 'default' AND protocol = 'amneziawg';

UPDATE obfuscation_profiles 
SET display_name = 'агрессивный', updated_at = NOW()
WHERE name = 'aggressive' AND protocol = 'amneziawg';

UPDATE obfuscation_profiles 
SET display_name = 'лёгкий', updated_at = NOW()
WHERE name = 'light' AND protocol = 'amneziawg';

COMMIT;
