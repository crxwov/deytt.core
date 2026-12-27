"""Мути-генерация подключений и общая валидация хостов."""

import ipaddress

from app.protocols_shared import (
    Dict,
    Optional,
    logger,
    re,
    settings,
)


class MultiMixin:
    @staticmethod
    def _require_tls_hostname(field: str, value: str) -> str:
        """Reject IP literals: TLS/SNI endpoints must use a certified DNS name."""
        host = value.rstrip(".")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise ValueError(f"{field} должен быть DNS-именем, а не IP-адресом")

        labels = host.split(".")
        if (
            len(labels) < 2
            or any(
                not label
                or len(label) > 63
                or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", label)
                for label in labels
            )
        ):
            raise ValueError(f"{field} должен быть корректным DNS-именем")
        return host
    async def generate_multi(self, name: str, server_host: str, db, awg_profile_id: Optional[int] = None) -> Dict:
        """Генерирует МУЛЬТИ-подписку: Hysteria (подписка через токен) + AmneziaWG в одном клиенте.
        Возвращает dict с ключами: sub_token, hysteria_sub_url, amneziawg_config, pubkey, ip"""
        import secrets

        result = {"sub_token": "", "hysteria_sub_url": "", "amneziawg_config": "", "pubkey": "", "ip": ""}

        # 1. Генерируем уникальный токен подписки для Hysteria
        sub_token = secrets.token_urlsafe(32)
        result["sub_token"] = sub_token
        # Сохраняем совместимость с прежними подписками Happ/Hiddify.
        subscription_host = (
            getattr(settings, "happ_subscription_host", "").strip()
            or settings.happ_auto_pick_host.strip()
            or server_host
        )
        result["hysteria_sub_url"] = (
            f"https://{subscription_host}/sub/token/{sub_token}?format=hysteria"
        )

        # 2. Генерируем AmneziaWG конфиг
        try:
            cfg, pub, ip = await self.generate_amneziawg(name, db, profile_id=awg_profile_id)
            result["amneziawg_config"] = cfg
            result["pubkey"] = pub
            result["ip"] = ip

            # Добавляем пира в AWG интерфейс
            awg_port = 51820
            if awg_profile_id:
                profile = await self.get_profile_by_id(db, awg_profile_id)
                if profile:
                    awg_port = profile.get("port", 51820)
            await self.add_awg_peer(pub, ip, port=awg_port)
        except Exception as e:
            logger.error("[MULTI] AWG generation failed: %s", e)

        return result

