"""Profiles responsibilities for ProtocolManager."""

from app.protocols_shared import (
    DEFAULT_AWG_PROFILES,
    DEFAULT_HYSTERIA_PROFILES,
    Dict,
    List,
    Optional,
    asyncio,
    json,
    logger,
    time,
)


class ProfilesMixin:
    async def _run_cmd(self, *args, input_data: Optional[bytes] = None) -> str:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE if input_data else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate(input=input_data)
        if proc.returncode != 0:
            raise RuntimeError(f"Cmd failed: {stderr.decode()}")
        return stdout.decode().strip()

    async def get_profiles(
        self, db, protocol: Optional[str] = None, force_refresh: bool = False
    ) -> List[Dict]:
        """Получает профили обхода из БД с кэшированием (кэш 30 сек)"""
        now = time.time()
        cache_key = protocol or "all"

        if (
            not force_refresh
            and cache_key in self._profiles_cache
            and (now - self._profiles_ts) < 30
        ):
            return self._profiles_cache[cache_key]

        try:
            query = "SELECT id, protocol, name, display_name, description, config_json, port, is_active FROM obfuscation_profiles"
            args = []
            if protocol:
                query += " WHERE protocol = ? AND is_active = true"
                args.append(protocol)
            else:
                query += " WHERE is_active = true"
            query += " ORDER BY protocol, id"

            cur = await db.execute(query, tuple(args))
            rows = await cur.fetchall()

            profiles = []
            for row in rows:
                profile = (
                    dict(row)
                    if isinstance(row, dict)
                    else {
                        "id": row[0],
                        "protocol": row[1],
                        "name": row[2],
                        "display_name": row[3],
                        "description": row[4],
                        "config_json": row[5],
                        "port": row[6],
                        "is_active": row[7],
                    }
                )
                # Парсим config_json
                try:
                    profile["config"] = json.loads(profile["config_json"])
                except (json.JSONDecodeError, TypeError):
                    profile["config"] = {}
                profiles.append(profile)

            self._profiles_cache[cache_key] = profiles
            self._profiles_ts = now
            return profiles

        except Exception as e:
            logger.warning(
                "[PROFILES] Ошибка чтения профилей: %s, используем дефолтные", e
            )
            # Fallback на дефолтные профили
            if protocol == "hysteria2":
                return DEFAULT_HYSTERIA_PROFILES.copy()
            elif protocol == "amneziawg":
                return DEFAULT_AWG_PROFILES.copy()
            return DEFAULT_HYSTERIA_PROFILES + DEFAULT_AWG_PROFILES

    async def get_profile_by_id(self, db, profile_id: int) -> Optional[Dict]:
        """Получает профиль по ID"""
        try:
            cur = await db.execute(
                "SELECT id, protocol, name, display_name, description, config_json, port, is_active FROM obfuscation_profiles WHERE id = ?",
                (profile_id,),
            )
            row = await cur.fetchone()
            if not row:
                return None

            profile = (
                dict(row)
                if isinstance(row, dict)
                else {
                    "id": row[0],
                    "protocol": row[1],
                    "name": row[2],
                    "display_name": row[3],
                    "description": row[4],
                    "config_json": row[5],
                    "port": row[6],
                    "is_active": row[7],
                }
            )
            try:
                profile["config"] = json.loads(profile["config_json"])
            except (json.JSONDecodeError, TypeError):
                profile["config"] = {}
            return profile
        except Exception as e:
            logger.warning("[PROFILES] Ошибка получения профиля %d: %s", profile_id, e)
            return None

    async def create_profile(
        self,
        db,
        protocol: str,
        name: str,
        display_name: str,
        description: str,
        config_json: str,
        port: int,
    ) -> Optional[int]:
        """Создаёт новый профиль обхода"""
        try:
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            cur = await db.execute(
                "INSERT INTO obfuscation_profiles (protocol, name, display_name, description, config_json, port, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (protocol, name, display_name, description, config_json, port, ts, ts),
            )
            self._profiles_cache.clear()  # Сброс кэша
            return cur.lastrowid
        except Exception as e:
            logger.error("[PROFILES] Ошибка создания профиля: %s", e)
            return None

    async def update_profile(self, db, profile_id: int, **kwargs) -> bool:
        """Обновляет профиль обхода"""
        try:
            update_queries = {
                "display_name": "UPDATE obfuscation_profiles SET display_name = ? WHERE id = ?",
                "description": "UPDATE obfuscation_profiles SET description = ? WHERE id = ?",
                "config_json": "UPDATE obfuscation_profiles SET config_json = ? WHERE id = ?",
                "port": "UPDATE obfuscation_profiles SET port = ? WHERE id = ?",
                "is_active": "UPDATE obfuscation_profiles SET is_active = ? WHERE id = ?",
            }
            updates = {k: v for k, v in kwargs.items() if k in update_queries}
            if not updates:
                return False

            for field, value in updates.items():
                await db.execute(update_queries[field], (value, profile_id))
            await db.execute(
                "UPDATE obfuscation_profiles SET updated_at = ? WHERE id = ?",
                (time.strftime("%Y-%m-%d %H:%M:%S"), profile_id),
            )
            self._profiles_cache.clear()
            return True
        except Exception as e:
            logger.error("[PROFILES] Ошибка обновления профиля: %s", e)
            return False

    async def delete_profile(self, db, profile_id: int) -> bool:
        """Удаляет профиль обхода"""
        try:
            await db.execute(
                "DELETE FROM obfuscation_profiles WHERE id = ?", (profile_id,)
            )
            self._profiles_cache.clear()
            return True
        except Exception as e:
            logger.error("[PROFILES] Ошибка удаления профиля: %s", e)
            return False
