-- Миграция: Таблица профилей обхода для Hysteria2 и AmneziaWG
-- Создаёт таблицу для хранения различных моделей обхода блокировок

CREATE TABLE IF NOT EXISTS obfuscation_profiles (
    id SERIAL PRIMARY KEY,
    protocol VARCHAR(20) NOT NULL CHECK (protocol IN ('hysteria2', 'amneziawg')),
    name VARCHAR(50) NOT NULL UNIQUE,
    display_name VARCHAR(100) NOT NULL,
    description TEXT DEFAULT '',
    config_json TEXT NOT NULL,
    port INTEGER NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Индекс для быстрого поиска по протоколу
CREATE INDEX IF NOT EXISTS idx_obf_profiles_protocol ON obfuscation_profiles(protocol);
CREATE INDEX IF NOT EXISTS idx_obf_profiles_active ON obfuscation_profiles(is_active);

-- ============================================
-- Предзаполненные профили Hysteria2
-- ============================================

INSERT INTO obfuscation_profiles (protocol, name, display_name, description, config_json, port) VALUES
('hysteria2', 'apple_proxy', 'Avito Proxy', 'Маскировка под Avito',
 '{"masquerade_type": "proxy", "masquerade_url": "https://www.avito.ru", "sni": "deytt.space", "obfs": "salamander", "rewrite_host": true}',
 8443),

('hysteria2', 'microsoft_proxy', 'Microsoft Proxy', 'Маскировка под Microsoft',
 '{"masquerade_type": "proxy", "masquerade_url": "https://www.microsoft.com", "sni": "www.microsoft.com", "rewrite_host": true}',
 8444),

('hysteria2', 'google_proxy', 'Google Proxy', 'Маскировка под Google',
 '{"masquerade_type": "proxy", "masquerade_url": "https://www.google.com", "sni": "www.google.com", "rewrite_host": true}',
 8445),

('hysteria2', 'cloudflare_proxy', 'Cloudflare Proxy', 'Маскировка под Cloudflare',
 '{"masquerade_type": "proxy", "masquerade_url": "https://www.cloudflare.com", "sni": "www.cloudflare.com", "rewrite_host": true}',
 8446)

ON CONFLICT (name) DO NOTHING;

-- ============================================
-- Предзаполненные профили AmneziaWG
-- ============================================

INSERT INTO obfuscation_profiles (protocol, name, display_name, description, config_json, port) VALUES
('amneziawg', 'default', 'AWG 1.5', 'Стандартный контур AmneziaWG 1.5',
 '{"awg_params": "Jc = 4\\nJmin = 40\\nJmax = 70\\nS1 = 17\\nS2 = 11\\nS3 = 0\\nS4 = 0\\nH1 = 1\\nH2 = 2\\nH3 = 3\\nH4 = 4\\nI1 = 3"}',
 51820)

ON CONFLICT (name) DO NOTHING;
