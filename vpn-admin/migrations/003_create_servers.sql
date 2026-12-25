-- Миграция: Таблица серверов для multi-server архитектуры
-- Заменяет захардкоженный settings.server_url на динамический выбор из БД

CREATE TABLE IF NOT EXISTS servers (
    id SERIAL PRIMARY KEY,
    host VARCHAR(255) NOT NULL,
    region VARCHAR(50) DEFAULT 'unknown',
    protocol_ports JSONB DEFAULT '{}',
    is_active BOOLEAN DEFAULT TRUE,
    role VARCHAR(20) DEFAULT 'data-plane' CHECK (role IN ('control-plane', 'data-plane')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_servers_active ON servers(is_active);
CREATE INDEX IF NOT EXISTS idx_servers_role ON servers(role);

-- Начальная запись создаётся приложением из SERVER_URL, чтобы не хранить
-- адрес конкретного сервера в миграции репозитория.
