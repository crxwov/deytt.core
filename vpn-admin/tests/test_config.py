"""Тесты для валидации конфигурации vpn-admin."""

import os
import pytest


@pytest.fixture(autouse=True)
def isolate_env_file(monkeypatch, tmp_path):
    """Не читать локальный production .env во время тестов."""
    monkeypatch.chdir(tmp_path)


class TestSettingsValidation:
    """Тесты валидации настроек."""

    def test_admin_password_required(self):
        """Тест обязательности ADMIN_PASSWORD."""
        from pydantic import ValidationError
        from app.config import Settings
        
        os.environ["ADMIN_PASSWORD"] = ""
        
        with pytest.raises(ValidationError) as exc_info:
            Settings()
        assert "ADMIN_PASSWORD is required" in str(exc_info.value)

    def test_admin_password_complexity(self):
        """Тест сложности пароля администратора."""
        from pydantic import ValidationError
        from app.config import Settings
        
        os.environ["ADMIN_PASSWORD"] = "weak"
        os.environ["HYSTERIA_PASSWORD"] = "HysteriaPass123!@#"  # Добавляем валидный пароль
        
        with pytest.raises(ValidationError) as exc_info:
            Settings()
        assert "ADMIN_PASSWORD must be at least 12 characters" in str(exc_info.value)
        
        # Пароль без спецсимволов
        os.environ["ADMIN_PASSWORD"] = "WeakPassword123"
        with pytest.raises(ValidationError) as exc_info:
            Settings()
        assert "special character" in str(exc_info.value)
        
        # Валидный пароль
        os.environ["ADMIN_PASSWORD"] = "StrongPass123!@#"
        settings = Settings(_env_file=None)
        assert settings.admin_password == "StrongPass123!@#"

    def test_hysteria_password_required(self):
        """Тест обязательности HYSTERIA_PASSWORD."""
        from pydantic import ValidationError
        from app.config import Settings
        
        os.environ["ADMIN_PASSWORD"] = "StrongPass123!@#"
        os.environ["HYSTERIA_PASSWORD"] = ""
        
        with pytest.raises(ValidationError) as exc_info:
            Settings()
        assert "HYSTERIA_PASSWORD is required" in str(exc_info.value)

    def test_hysteria_password_length(self):
        """Тест длины пароля Hysteria."""
        from pydantic import ValidationError
        from app.config import Settings
        
        os.environ["ADMIN_PASSWORD"] = "StrongPass123!@#"
        os.environ["HYSTERIA_PASSWORD"] = "short"
        
        with pytest.raises(ValidationError) as exc_info:
            Settings()
        assert "HYSTERIA_PASSWORD must be at least 16 characters" in str(exc_info.value)

    def test_pg_dsn_masked(self):
        """Тест маскировки пароля в PostgreSQL DSN."""
        from app.config import Settings
        
        os.environ["ADMIN_PASSWORD"] = "StrongPass123!@#"
        os.environ["HYSTERIA_PASSWORD"] = "HysteriaPass123!@#"
        os.environ["PG_USER"] = "vpn_user"
        os.environ["PG_PASS"] = "DbSecret123!"
        os.environ["PG_HOST"] = "localhost"
        os.environ["PG_PORT"] = "5544"
        os.environ["PG_DB"] = "vpn_db"
        
        settings = Settings()
        assert settings.use_postgresql is True
        assert "DbSecret123!" not in settings.pg_dsn_masked
        assert "***" in settings.pg_dsn_masked
        assert ":5544/vpn_db" in settings.pg_dsn

    def test_server_url_property(self):
        """Тест свойства server_url."""
        from app.config import Settings
        
        os.environ["ADMIN_PASSWORD"] = "StrongPass123!@#"
        os.environ["HYSTERIA_PASSWORD"] = "HysteriaPass123!@#"
        os.environ["SERVER_URL"] = "https://example.com"
        
        settings = Settings()
        assert settings.server_url == "https://example.com"
