"""Предметные repositories админки: серверы, администратор и сессии."""

import hashlib
import json
import secrets
import time
from typing import Any, Dict, Optional

import bcrypt
from fastapi import Request

from app._database.shared import logger

ADMIN_SESSION_IDLE_SECONDS = 30 * 60


def _hash_session_token(token: str) -> str:
    return "sha256$" + hashlib.sha256(token.encode("utf-8")).hexdigest()


def _hash_device_token(token: str) -> str:
    return hashlib.sha256(f"admin_device:{token}".encode("utf-8")).hexdigest()


def _parse_device_label(user_agent: str) -> str:
    ua = (user_agent or "").lower()
    os_name = "Устройство"
    if "windows" in ua:
        os_name = "Windows"
    elif "macintosh" in ua or "mac os" in ua:
        os_name = "macOS"
    elif "android" in ua:
        os_name = "Android"
    elif "iphone" in ua or "ipad" in ua:
        os_name = "iOS"
    elif "linux" in ua:
        os_name = "Linux"

    browser = "Браузер"
    if "edg/" in ua:
        browser = "Edge"
    elif "chrome/" in ua and "safari" in ua:
        browser = "Chrome"
    elif "safari/" in ua and "chrome" not in ua:
        browser = "Safari"
    elif "firefox/" in ua:
        browser = "Firefox"
    elif "opera" in ua or "opr/" in ua:
        browser = "Opera"

    return f"{browser} ({os_name})"


class ServerRepositoryMixin:
    async def get_active_server_host(self) -> Optional[str]:
        """Return host of the active control-plane server, or None if unavailable."""
        try:
            async with self._pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT host FROM servers WHERE is_active = TRUE AND role = 'control-plane' LIMIT 1"
                )
                return row['host'] if row else None
        except Exception as e:
            logger.error("[DB] get_active_server_host error: %s", e)
            return None


class AdminRepositoryMixin:
    async def _ensure_admin(self) -> None:
        """Ensure admin user exists with properly hashed password."""
        from app.config import settings

        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT id, password FROM users WHERE username=$1",
                settings.admin_username,
            )
            if not row:
                hashed = bcrypt.hashpw(
                    settings.admin_password.encode("utf-8"), bcrypt.gensalt()
                ).decode("utf-8")
                await conn.execute(
                    "INSERT INTO users (username, password, is_admin, admin_role) "
                    "VALUES ($1, $2, 1, 'owner')",
                    settings.admin_username, hashed,
                )
            else:
                await conn.execute(
                    "UPDATE users SET is_admin=1, admin_role=COALESCE(admin_role, 'owner') "
                    "WHERE id=$1",
                    row[0],
                )
            if row and isinstance(row[1], str) and not row[1].startswith("$2b$"):
                hashed = bcrypt.hashpw(
                    settings.admin_password.encode("utf-8"), bcrypt.gensalt()
                ).decode("utf-8")
                await conn.execute(
                    "UPDATE users SET password=$1 WHERE username=$2",
                    hashed, settings.admin_username,
                )

    async def ensure_pending_mfa_secret(self, user_id: int) -> str:
        """Create the encrypted TOTP secret once, under a user-row lock."""
        from app.admin_mfa import create_totp_secret, encrypt_mfa_secret
        from app.config import settings

        async with self._pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    "SELECT mfa_secret_enc FROM users WHERE id=$1 FOR UPDATE", user_id
                )
                if not row:
                    raise ValueError("admin account not found")
                if row["mfa_secret_enc"]:
                    return str(row["mfa_secret_enc"])
                encrypted = encrypt_mfa_secret(
                    create_totp_secret(), settings.admin_mfa_encryption_key
                )
                await conn.execute(
                    "UPDATE users SET mfa_secret_enc=$1, mfa_enabled=FALSE, "
                    "recovery_codes='[]' WHERE id=$2",
                    encrypted, user_id,
                )
                return encrypted

    async def enable_admin_mfa(
        self, user_id: int, recovery_codes: str, secret: str, code: str
    ) -> bool:
        from app.admin_mfa import matching_totp_counter

        counter = matching_totp_counter(secret, code)
        if counter is None:
            return False
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    "SELECT mfa_enabled FROM users WHERE id=$1 AND is_admin=1 "
                    "AND is_active=TRUE FOR UPDATE",
                    user_id,
                )
                if not row or row["mfa_enabled"]:
                    return False
                await conn.execute(
                    "UPDATE users SET mfa_enabled=TRUE, recovery_codes=$1, "
                    "mfa_last_counter=$2 WHERE id=$3",
                    recovery_codes, counter, user_id,
                )
                return True

    async def consume_admin_totp_code(
        self, user_id: int, secret: str, code: str
    ) -> bool:
        from app.admin_mfa import matching_totp_counter

        counter = matching_totp_counter(secret, code)
        if counter is None:
            return False
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    "SELECT mfa_last_counter FROM users WHERE id=$1 AND is_admin=1 "
                    "AND is_active=TRUE AND mfa_enabled=TRUE FOR UPDATE",
                    user_id,
                )
                if not row or (
                    row["mfa_last_counter"] is not None
                    and counter <= int(row["mfa_last_counter"])
                ):
                    return False
                await conn.execute(
                    "UPDATE users SET mfa_last_counter=$1 WHERE id=$2",
                    counter, user_id,
                )
                return True

    async def consume_admin_recovery_code(self, user_id: int, candidate: str) -> bool:
        from app.admin_mfa import consume_recovery_code

        async with self._pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    "SELECT recovery_codes FROM users WHERE id=$1 FOR UPDATE", user_id
                )
                if not row:
                    return False
                remaining = consume_recovery_code(row["recovery_codes"], candidate)
                if remaining is None:
                    return False
                await conn.execute(
                    "UPDATE users SET recovery_codes=$1 WHERE id=$2",
                    remaining, user_id,
                )
                return True

    async def append_admin_audit_event(
        self,
        event_type: str,
        *,
        actor_user_id: int | None = None,
        actor_role: str = "",
        method: str = "",
        route: str = "",
        status_code: int | None = None,
        client_ip: str = "",
    ) -> None:
        """Append metadata-only audit data; there is intentionally no edit path."""
        async with self._pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO admin_audit_events "
                "(event_type, actor_user_id, actor_role, method, route, status_code, client_ip) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7)",
                event_type[:48], actor_user_id, actor_role[:24], method[:8],
                route[:255], status_code, client_ip[:64],
            )

    async def create_provision_job(self, job, actor_user_id: int) -> None:
        async with self._pool.acquire() as conn:
            try:
                await conn.execute(
                    "INSERT INTO admin_jobs "
                    "(id, job_type, actor_user_id, server_id, status, step, progress, messages) "
                    "VALUES ($1, 'server_provision', $2, $3, $4, $5, $6, $7)",
                    job.id, actor_user_id, job.server_id, job.status, job.step,
                    job.progress, json.dumps(job.messages),
                )
            except Exception as exc:
                if getattr(exc, "sqlstate", "") == "23505":
                    raise ValueError("другое задание подключения сервера уже выполняется") from exc
                raise

    async def update_provision_job(self, job) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE admin_jobs SET server_id=$1, status=$2, step=$3, progress=$4, "
                "messages=$5, error=$6, result=$7, updated_at=NOW() "
                "WHERE id=$8 AND job_type='server_provision'",
                job.server_id, job.status, job.step, job.progress,
                json.dumps(job.messages), job.error[:300], json.dumps(job.result), job.id,
            )

    async def touch_provision_job(self, job_id: str) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE admin_jobs SET updated_at=NOW() WHERE id=$1 "
                "AND job_type='server_provision' AND status IN ('queued', 'running')",
                job_id,
            )

    async def reconcile_stale_provision_jobs(self) -> int:
        """Mark abandoned jobs after 15 minutes; SSH credentials are not recoverable."""
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "UPDATE admin_jobs SET status='interrupted', "
                "step='перезапустите вручную', "
                "error='задание не обновлялось 15 минут; проверьте узел и запустите заново', "
                "updated_at=NOW() WHERE job_type='server_provision' "
                "AND status IN ('queued', 'running') "
                "AND updated_at < NOW() - INTERVAL '15 minutes' RETURNING server_id"
            )
            for row in rows:
                if row["server_id"]:
                    await conn.execute(
                        "UPDATE servers SET provisioning_status='interrupted', "
                        "provisioning_step='перезапустите вручную', "
                        "last_error='предыдущее задание прервано; проверьте узел перед повтором', "
                        "updated_at=NOW() WHERE id=$1 AND provisioning_status='installing'",
                        row["server_id"],
                    )
            return len(rows)

    async def get_provision_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        await self.reconcile_stale_provision_jobs()
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT id, server_id, status, step, progress, messages, error, result "
                "FROM admin_jobs WHERE id=$1 AND job_type='server_provision'",
                job_id,
            )
        if not row:
            return None
        try:
            messages = json.loads(row["messages"] or "[]")
        except (TypeError, json.JSONDecodeError):
            messages = []
        try:
            result = json.loads(row["result"] or "{}")
        except (TypeError, json.JSONDecodeError):
            result = {}
        if not isinstance(result, dict):
            result = {}
        return {
            "id": row["id"],
            "server_id": row["server_id"],
            "status": row["status"],
            "step": row["step"],
            "progress": int(row["progress"] or 0),
            "error": row["error"] or "",
            "messages": messages,
            "result": result,
        }

    async def create_server_service_restart_job(
        self, job_id: str, server_id: int, actor_user_id: int, service_id: str
    ) -> None:
        job_type = f"server_service_restart:{server_id}"
        async with self._pool.acquire() as conn:
            try:
                await conn.execute(
                    "INSERT INTO admin_jobs "
                    "(id, job_type, actor_user_id, server_id, status, step, progress, result) "
                    "VALUES ($1, $2, $3, $4, 'queued', 'ожидание перезапуска', 0, $5)",
                    job_id, job_type, actor_user_id, server_id,
                    json.dumps({"service_id": service_id}),
                )
            except Exception as exc:
                if getattr(exc, "sqlstate", "") == "23505":
                    raise ValueError(
                        "на этом узле уже выполняется сетевое действие"
                    ) from exc
                raise

    async def update_server_service_restart_job(
        self,
        job_id: str,
        server_id: int,
        *,
        status: str,
        step: str,
        progress: int,
        error: str = "",
        result: dict | None = None,
    ) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE admin_jobs SET status=$1, step=$2, progress=$3, error=$4, "
                "result=$5, updated_at=NOW() WHERE id=$6 AND job_type=$7",
                status, step[:160], min(max(int(progress), 0), 100), error[:300],
                json.dumps(result or {}), job_id,
                f"server_service_restart:{server_id}",
            )

    async def reconcile_stale_server_service_restart_jobs(self) -> int:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "UPDATE admin_jobs SET status='interrupted', step='состояние не подтверждено', "
                "progress=100, error='перезапуск не завершён; проверьте сервис перед повтором', "
                "updated_at=NOW() WHERE split_part(job_type, ':', 1)='server_service_restart' "
                "AND status IN ('queued', 'running') "
                "AND updated_at < NOW() - INTERVAL '15 minutes' RETURNING id"
            )
        return len(rows)

    async def get_server_service_restart_job(
        self, job_id: str, server_id: int
    ) -> Optional[Dict[str, Any]]:
        job_type = f"server_service_restart:{server_id}"
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE admin_jobs SET status='interrupted', "
                "step='состояние не подтверждено', progress=100, "
                "error='перезапуск не завершён; проверьте сервис перед повтором', "
                "updated_at=NOW() WHERE id=$1 AND job_type=$2 "
                "AND status IN ('queued', 'running') "
                "AND updated_at < NOW() - INTERVAL '15 minutes'",
                job_id, job_type,
            )
            row = await conn.fetchrow(
                "SELECT id, server_id, actor_user_id, status, step, progress, error, result "
                "FROM admin_jobs WHERE id=$1 AND job_type=$2",
                job_id, job_type,
            )
        if not row:
            return None
        try:
            result = json.loads(row["result"] or "{}")
        except (TypeError, json.JSONDecodeError):
            result = {}
        if not isinstance(result, dict):
            result = {}
        return {
            "id": row["id"],
            "server_id": row["server_id"],
            "actor_user_id": row["actor_user_id"],
            "status": row["status"],
            "step": row["step"],
            "progress": int(row["progress"] or 0),
            "error": row["error"] or "",
            "service_id": str(result.get("service_id") or ""),
        }


    async def create_server_dns_job(
        self, job_id: str, server_id: int, actor_user_id: int, operation: dict
    ) -> None:
        job_type = f"server_dns:{server_id}"
        async with self._pool.acquire() as conn:
            try:
                await conn.execute(
                    "INSERT INTO admin_jobs "
                    "(id, job_type, actor_user_id, server_id, status, step, progress, result) "
                    "VALUES ($1, $2, $3, $4, 'queued', 'ожидание изменения DNS', 0, $5)",
                    job_id, job_type, actor_user_id, server_id,
                    json.dumps(operation, ensure_ascii=False),
                )
            except Exception as exc:
                if getattr(exc, "sqlstate", "") == "23505":
                    raise ValueError(
                        "на этом узле уже выполняется изменение DNS"
                    ) from exc
                raise

    async def update_server_dns_job(
        self, job_id: str, server_id: int, *, status: str, step: str,
        progress: int, error: str = "", result: dict | None = None,
    ) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE admin_jobs SET status=$1, step=$2, progress=$3, error=$4, "
                "result=$5, updated_at=NOW() WHERE id=$6 AND job_type=$7",
                status, step[:160], min(max(int(progress), 0), 100), error[:300],
                json.dumps(result or {}, ensure_ascii=False), job_id,
                f"server_dns:{server_id}",
            )

    async def _read_server_dns_job(self, row):
        if not row:
            return None
        try:
            result = json.loads(row["result"] or "{}")
        except (TypeError, json.JSONDecodeError):
            result = {}
        if not isinstance(result, dict):
            result = {}
        return {
            "id": row["id"], "server_id": row["server_id"],
            "actor_user_id": row["actor_user_id"], "status": row["status"],
            "step": row["step"], "progress": int(row["progress"] or 0),
            "error": row["error"] or "", "result": result,
        }

    async def get_server_dns_job(self, job_id: str, server_id: int):
        job_type = f"server_dns:{server_id}"
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE admin_jobs SET status='interrupted', "
                "step='нужна сверка DNS', progress=100, "
                "error='результат неизвестен; сверьте обе записи перед повтором', "
                "updated_at=NOW() WHERE id=$1 AND job_type=$2 "
                "AND status IN ('queued', 'running') "
                "AND updated_at < NOW() - INTERVAL '15 minutes'",
                job_id, job_type,
            )
            row = await conn.fetchrow(
                "SELECT id, server_id, actor_user_id, status, step, progress, error, result "
                "FROM admin_jobs WHERE id=$1 AND job_type=$2",
                job_id, job_type,
            )
        return await self._read_server_dns_job(row)

    async def get_latest_server_dns_job(self, server_id: int):
        job_type = f"server_dns:{server_id}"
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE admin_jobs SET status='interrupted', "
                "step='нужна сверка DNS', progress=100, "
                "error='результат неизвестен; сверьте обе записи перед повтором', "
                "updated_at=NOW() WHERE job_type=$1 AND status IN ('queued', 'running') "
                "AND updated_at < NOW() - INTERVAL '15 minutes'",
                job_type,
            )
            row = await conn.fetchrow(
                "SELECT id, server_id, actor_user_id, status, step, progress, error, result "
                "FROM admin_jobs WHERE job_type=$1 ORDER BY created_at DESC LIMIT 1",
                job_type,
            )
        return await self._read_server_dns_job(row)

    async def is_trusted_device(self, user_id: int, token: str) -> bool:
        if not token or len(token) < 16 or not getattr(self, "_pool", None):
            return False
        token_hash = _hash_device_token(token)
        try:
            async with self._pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT id FROM admin_trusted_devices "
                    "WHERE user_id=$1 AND device_token_hash=$2 AND is_active=TRUE "
                    "AND created_at > NOW() - INTERVAL '30 days'",
                    user_id, token_hash,
                )
                if row:
                    await conn.execute(
                        "UPDATE admin_trusted_devices SET last_used_at=NOW() WHERE id=$1",
                        row["id"],
                    )
                    return True
        except Exception as exc:
            logger.warning("[DB] is_trusted_device query failed: %s", exc)
        return False

    async def register_trusted_device(
        self, user_id: int, token: str, *, user_agent: str = "", ip: str = "", label: str = ""
    ) -> None:
        if not token or not getattr(self, "_pool", None):
            return
        token_hash = _hash_device_token(token)
        if not label:
            label = _parse_device_label(user_agent)
        try:
            async with self._pool.acquire() as conn:
                await conn.execute(
                    """INSERT INTO admin_trusted_devices
                       (user_id, device_token_hash, device_label, user_agent, last_ip, created_at, last_used_at, is_active)
                       VALUES ($1, $2, $3, $4, $5, NOW(), NOW(), TRUE)
                       ON CONFLICT (device_token_hash) DO UPDATE SET
                       last_used_at=NOW(), last_ip=EXCLUDED.last_ip, is_active=TRUE""",
                    user_id, token_hash, label[:128], (user_agent or "")[:512], (ip or "")[:64],
                )
        except Exception as exc:
            logger.warning("[DB] register_trusted_device failed: %s", exc)

    async def get_user_trusted_devices(self, user_id: int) -> list[dict]:
        if not getattr(self, "_pool", None):
            return []
        try:
            async with self._pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT id, device_label, user_agent, last_ip, created_at, last_used_at "
                    "FROM admin_trusted_devices "
                    "WHERE user_id=$1 AND is_active=TRUE "
                    "AND created_at > NOW() - INTERVAL '30 days' "
                    "ORDER BY last_used_at DESC",
                    user_id,
                )
                return [
                    {
                        "id": row["id"],
                        "label": row["device_label"] or "Неизвестное устройство",
                        "user_agent": row["user_agent"] or "",
                        "last_ip": row["last_ip"] or "",
                        "created_at": row["created_at"].strftime("%Y-%m-%d %H:%M UTC") if hasattr(row["created_at"], "strftime") else str(row["created_at"]),
                        "last_used_at": row["last_used_at"].strftime("%Y-%m-%d %H:%M UTC") if hasattr(row["last_used_at"], "strftime") else str(row["last_used_at"]),
                    }
                    for row in rows
                ]
        except Exception as exc:
            logger.warning("[DB] get_user_trusted_devices failed: %s", exc)
            return []

    async def revoke_trusted_device(self, user_id: int, device_id: int) -> bool:
        if not getattr(self, "_pool", None):
            return False
        try:
            async with self._pool.acquire() as conn:
                res = await conn.execute(
                    "UPDATE admin_trusted_devices SET is_active=FALSE WHERE id=$1 AND user_id=$2",
                    device_id, user_id,
                )
                return "UPDATE 1" in str(res) or res == 1
        except Exception as exc:
            logger.warning("[DB] revoke_trusted_device failed: %s", exc)
            return False


class SessionRepositoryMixin:
    async def _load_sessions(self) -> None:
        """Load persisted sessions from database into memory."""
        try:
            async with self._pool.acquire() as conn:
                rows = await conn.fetch("SELECT token, data FROM sessions")
                for row in rows:
                    raw_token = row["token"]
                    if not raw_token.startswith("sha256$"):
                        try:
                            await conn.execute("DELETE FROM sessions WHERE token=$1", raw_token)
                        except Exception as exc:
                            logger.warning("[SESSIONS] Failed to delete expired session: %s", type(exc).__name__)
                        continue
                    try:
                        self._sessions[raw_token] = json.loads(row["data"])
                    except Exception as e:
                        logger.warning("[SESSION LOAD ERR] token=%s...: %s", raw_token[:8], e)
        except Exception as e:
            logger.error("[SESSION LOAD ERR] %s", e)

    def get_session(self, request: Request) -> Optional[Dict[str, Any]]:
        """Retrieve and validate session from request cookies."""
        state = getattr(request, "state", None)
        if state is not None and getattr(state, "admin_session_checked", False):
            return getattr(state, "admin_session", None)
        token = request.cookies.get("session_token")
        if not token:
            return None

        # Reject digest-form tokens to prevent stored verifier replay
        if token.startswith("sha256$"):
            return None

        token_hash = _hash_session_token(token)
        sess = self._sessions.get(token_hash)
        if not sess:
            return None

        expires_at = sess.get("expires_at", 0)
        if expires_at and time.time() > expires_at:
            self._sessions.pop(token_hash, None)
            return None

        return sess

    def check_auth(self, request: Request) -> bool:
        """Allow admin surfaces only to a current administrator session."""
        session = self.get_session(request)
        return bool(
            session
            and session.get("role") in {"owner", "admin"}
            and session.get("mfa_verified")
        )

    async def resolve_session(self, token: str) -> Optional[Dict[str, Any]]:
        """Read current session and administrator role from PostgreSQL per request."""
        if not token or token.startswith("sha256$") or not self._pool:
            return None
        token_hash = _hash_session_token(token)
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT data, last_seen_at < NOW() - "
                "($2::double precision * INTERVAL '1 second') AS idle_expired "
                "FROM sessions WHERE token=$1",
                token_hash, ADMIN_SESSION_IDLE_SECONDS,
            )
            if not row:
                self._sessions.pop(token_hash, None)
                return None
            if row["idle_expired"]:
                await conn.execute("DELETE FROM sessions WHERE token=$1", token_hash)
                self._sessions.pop(token_hash, None)
                return None
            try:
                data = json.loads(row["data"])
                user_id = int(data["user_id"])
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                return None
            if data.get("expires_at") and time.time() > float(data["expires_at"]):
                await conn.execute("DELETE FROM sessions WHERE token=$1", token_hash)
                self._sessions.pop(token_hash, None)
                return None
            user = await conn.fetchrow(
                "SELECT admin_role, is_admin, is_active, mfa_enabled FROM users WHERE id=$1",
                user_id,
            )
            if (
                not user
                or not user["is_admin"]
                or not user["is_active"]
                or not user["admin_role"]
            ):
                return None
            data["role"] = user["admin_role"]
            data["mfa_verified"] = bool(data.get("mfa_verified")) and bool(
                user["mfa_enabled"]
            )
            data["mfa_enabled"] = bool(user["mfa_enabled"])
            await conn.execute(
                "UPDATE sessions SET last_seen_at=NOW() WHERE token=$1", token_hash
            )
            self._sessions[token_hash] = data
            return data

    async def create_session(
        self, user_id: int, role: str = "owner", *,
        mfa_verified: bool = False, mfa_fresh: bool = False,
        mfa_enrollment_pending: bool = False,
    ) -> str:
        """Create a session with a fresh ID, CSRF token, and 24-hour TTL."""
        from app.admin_mfa import STEP_UP_SECONDS

        token = secrets.token_urlsafe(32)
        token_hash = _hash_session_token(token)
        now = time.time()
        step_up_at = now if mfa_verified and mfa_fresh else 0
        sess_data: Dict[str, Any] = {
            "session_id": secrets.token_hex(16),
            "user_id": user_id,
            "role": role,
            "csrf": secrets.token_urlsafe(16),
            "mfa_verified": mfa_verified,
            "mfa_enrollment_pending": mfa_enrollment_pending,
            "created_at": now,
            "expires_at": now + 86400,
            "step_up_at": step_up_at,
            "step_up_until": step_up_at + STEP_UP_SECONDS if step_up_at else 0,
        }
        async with self._pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO sessions (token, data, last_seen_at) VALUES ($1, $2, NOW())
                   ON CONFLICT (token) DO UPDATE SET data = EXCLUDED.data,
                   last_seen_at = EXCLUDED.last_seen_at""",
                token_hash, json.dumps(sess_data),
            )
        self._sessions[token_hash] = sess_data
        return token

    async def set_session_step_up(self, token: str, session_id: str) -> bool:
        """Persist a short-lived sensitive-action grant after fresh MFA."""
        from app.admin_mfa import STEP_UP_SECONDS

        if not token or token.startswith("sha256$") or not self._pool:
            return False
        token_hash = _hash_session_token(token)
        now = time.time()
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    "SELECT data FROM sessions WHERE token=$1 FOR UPDATE", token_hash
                )
                if not row:
                    return False
                try:
                    data = json.loads(row["data"])
                    expires_at = float(data.get("expires_at", 0))
                except (TypeError, ValueError, json.JSONDecodeError):
                    return False
                if (
                    data.get("session_id") != session_id
                    or not data.get("mfa_verified")
                    or expires_at <= now
                ):
                    return False
                data["step_up_at"] = now
                data["step_up_until"] = now + STEP_UP_SECONDS
                await conn.execute(
                    "UPDATE sessions SET data=$1 WHERE token=$2",
                    json.dumps(data), token_hash,
                )
        self._sessions[token_hash] = data
        return True

    async def delete_session(self, token: str) -> None:
        """Remove session from memory and database."""
        if not token or token.startswith("sha256$"):
            return
        token_hash = _hash_session_token(token)
        self._sessions.pop(token_hash, None)
        async with self._pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM sessions WHERE token=$1",
                token_hash,
            )
