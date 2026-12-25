"""Private bounded OpenFlux controller; runs as a dedicated unprivileged user."""
from __future__ import annotations

import asyncio
import base64
import contextlib
from dataclasses import dataclass
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import signal
import time

from aiohttp import web

IDENTITY = re.compile(r"[0-9a-f]{64}\Z")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
MAX_LEASE_SECONDS = 1800
MIN_LEASE_SECONDS = 60
READY_TIMEOUT = 52
READY_LIMIT = 1024


class Unavailable(Exception):
    """No worker, credential or provider diagnostics may escape this boundary."""


def packed_rooms(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{40,512}", value):
        raise ValueError("invalid_rooms")
    decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    rooms = json.loads(decoded)
    if (not isinstance(rooms, list) or not 1 <= len(rooms) <= 4
            or any(not isinstance(room, str) or not UUID.fullmatch(room) for room in rooms)
            or len(set(rooms)) != len(rooms)
            or base64.urlsafe_b64encode(decoded).decode().rstrip("=") != value):
        raise ValueError("invalid_rooms")
    return value


def identity(value: object) -> str:
    if not isinstance(value, str) or not IDENTITY.fullmatch(value):
        raise ValueError("invalid_identity")
    return value


def atomic_private(path: Path, data: dict) -> None:
    temporary = path.with_name(path.name + "." + secrets.token_hex(8) + ".tmp")
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass
class Lease:
    device_id: str
    owner_id: str
    session_id: str
    profile: dict
    process: object = None
    task: asyncio.Task | None = None
    confirmed: bool = False
    created_at: int = 0
    revoking: bool = False

    def metadata(self) -> dict:
        return {"device_id": self.device_id, "owner_id": self.owner_id,
                "session_id": self.session_id, "expires_at": self.profile["expires_at"],
                "confirmed": self.confirmed, "created_at": self.created_at}


class Manager:
    def __init__(self, state: Path, helper: str, *, capacity: int = 2, clock=time.time,
                 spawn=asyncio.create_subprocess_exec):
        if not 1 <= capacity <= 4:
            raise ValueError("capacity_out_of_bounds")
        if not Path(helper).is_absolute():
            raise ValueError("helper_must_be_absolute")
        self.state, self.helper, self.capacity = state, helper, capacity
        self.clock, self.spawn = clock, spawn
        self.leases: dict[str, Lease] = {}
        self.lock = asyncio.Lock()

    def _persist(self, lease: Lease) -> None:
        atomic_private(self.state / (lease.device_id + ".state.json"),
                       {**lease.metadata(), "profile": lease.profile})

    async def start(self) -> None:
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.state.is_symlink():
            raise ValueError("state_must_not_be_symlink")
        os.chmod(self.state, 0o700)
        # Restart only after a freshly authorized lease request; dormant state is
        # still listed so the backend can reconcile it against current DB truth.
        for path in sorted(self.state.glob("*.state.json")):
            try:
                if path.is_symlink() or path.stat().st_size > 8192:
                    raise ValueError("invalid_state")
                data = json.loads(path.read_text(encoding="utf-8"))
                device = identity(data["device_id"])
                if path.name != device + ".state.json" or len(self.leases) >= self.capacity:
                    raise ValueError("invalid_state")
                lease = Lease(device, identity(data["owner_id"]), identity(data["session_id"]), data["profile"])
                lease.confirmed = data.get("confirmed") is True
                lease.created_at = int(data.get("created_at", 0))
                validate_profile(lease.profile, self.clock())
                self.leases[device] = lease
            except (ValueError, TypeError, KeyError, OSError):
                path.unlink(missing_ok=True)
        for path in self.state.glob("*.worker.json"):
            device = path.name.removesuffix(".worker.json")
            if IDENTITY.fullmatch(device) and device not in self.leases:
                path.unlink(missing_ok=True)

    async def _stop(self, lease: Lease) -> None:
        if lease.task and lease.task is not asyncio.current_task() and not lease.task.done():
            lease.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Unavailable):
                await lease.task
        process = lease.process
        if process and process.returncode is None:
            try:
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGTERM)
                else:
                    process.terminate()
                await asyncio.wait_for(process.wait(), 3)
            except (ProcessLookupError, asyncio.TimeoutError):
                if process.returncode is None:
                    if os.name == "posix":
                        with contextlib.suppress(ProcessLookupError):
                            os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                    await process.wait()

    async def _launch(self, lease: Lease) -> dict:
        config = self.state / (lease.device_id + ".worker.json")
        try:
            atomic_private(config, {"version": 1, **lease.profile})
            lease.process = await self.spawn(
                self.helper, "--config", str(config),
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, limit=READY_LIMIT,
                start_new_session=(os.name == "posix"),
                env={"PATH": os.defpath, "LANG": "C.UTF-8", "HOME": str(self.state),
                     "GOMEMLIMIT": "160MiB", "GOGC": "50"},
            )
            line = await asyncio.wait_for(lease.process.stdout.readline(), READY_TIMEOUT)
            event = json.loads(line)
            if (len(line) > READY_LIMIT or not isinstance(event, dict)
                    or set(event) != {"ready", "rooms_url"} or event["ready"] is not True
                    or lease.process.returncode is not None):
                raise ValueError("invalid_ready")
            lease.profile["transports"][0]["url"] = packed_rooms(event["rooms_url"])
            room_ids = self._room_ids(lease.profile["transports"][0]["url"])
            for other in self.leases.values():
                packed = other.profile["transports"][0]["url"]
                if other is not lease and packed and room_ids.intersection(self._room_ids(packed)):
                    raise ValueError("shared_rooms_refused")
            validate_profile(lease.profile, self.clock())
            self._persist(lease)
            # Drain with bounded buffers, never log provider/helper stdout.
            asyncio.create_task(self._drain(lease.process.stdout))
            return lease.profile
        except BaseException as exc:
            await self._stop(lease)
            async with self.lock:
                if self.leases.get(lease.device_id) is lease:
                    self.leases.pop(lease.device_id)
                    self._remove_files(lease.device_id)
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise Unavailable("worker_unavailable") from None

    @staticmethod
    async def _drain(stream):
        while await stream.read(1024):
            pass

    @staticmethod
    def _room_ids(value):
        return set(json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))))

    def _remove_files(self, device: str) -> None:
        for suffix in (".state.json", ".worker.json"):
            (self.state / (device + suffix)).unlink(missing_ok=True)

    async def lease(self, body: dict) -> dict:
        if not isinstance(body, dict) or set(body) != {"device_id", "owner_id", "session_id", "expires_at"}:
            raise ValueError("invalid_lease")
        device, owner, session = (identity(body[key]) for key in ("device_id", "owner_id", "session_id"))
        expiry, now = body["expires_at"], int(self.clock())
        if type(expiry) is not int or not now + MIN_LEASE_SECONDS <= expiry <= now + MAX_LEASE_SECONDS:
            raise ValueError("invalid_expiry")
        await self.sweep()
        previous = self.leases.get(device)
        if previous and previous.owner_id == owner and previous.session_id != session:
            # A freshly authorized login for the same installation invalidates
            # its former session's cryptographic channel before replacement.
            await self.revoke(device_id=device)
        async with self.lock:
            current = self.leases.get(device)
            if current and current.revoking:
                raise Unavailable("revocation_in_progress")
            if current and (current.owner_id != owner or current.session_id != session):
                raise Unavailable("identity_conflict")
            if current and current.process and current.process.returncode is not None:
                self.leases.pop(device)
                self._remove_files(device)
                current = None
            if current is None:
                if len(self.leases) >= self.capacity:
                    raise Unavailable("capacity")
                current = Lease(device, owner, session, {
                    "id": "openflux:DE", "country": "DE", "label": "германия", "expires_at": expiry,
                    "secret": secrets.token_urlsafe(32), "context": "deytt-openflux-v1:" + secrets.token_hex(24),
                    "transports": [{"type": "cupsonline", "name": "cupsonline", "url": "", "priority": 100}],
                })
                current.created_at = now
                self.leases[device] = current
            else:
                # Manager, rather than the child, owns the renewable expiry timer.
                current.profile["expires_at"] = expiry
                self._persist(current)
            if current.task is None or (current.task.done() and current.process is None):
                current.task = asyncio.create_task(self._launch(current))
            task = current.task
        try:
            return dict(await asyncio.shield(task))
        except asyncio.CancelledError:
            if task.cancelled():
                raise Unavailable("revoked_during_creation") from None
            raise

    async def revoke(self, *, device_id=None, owner_id=None, session_id=None) -> int:
        for value in (device_id, owner_id, session_id):
            if value is not None:
                identity(value)
        if device_id is None and owner_id is None:
            raise ValueError("revoke_identity_required")
        async with self.lock:
            selected = [lease for lease in self.leases.values()
                        if (device_id is None or lease.device_id == device_id)
                        and (owner_id is None or lease.owner_id == owner_id)
                        and (session_id is None or lease.session_id == session_id)]
            for lease in selected:
                lease.revoking = True
        for lease in selected:
            await self._stop(lease)
            async with self.lock:
                if self.leases.get(lease.device_id) is lease:
                    self.leases.pop(lease.device_id)
                    self._remove_files(lease.device_id)
        return len(selected)

    async def confirm(self, body: dict) -> None:
        if not isinstance(body, dict) or set(body) != {"device_id", "owner_id", "session_id"}:
            raise ValueError("invalid_confirmation")
        for value in body.values():
            identity(value)
        async with self.lock:
            lease = self.leases.get(body["device_id"])
            if (lease is None or lease.revoking or lease.owner_id != body["owner_id"] or lease.session_id != body["session_id"]
                    or lease.task is None or not lease.task.done() or lease.process.returncode is not None):
                raise Unavailable("confirmation_failed")
            lease.confirmed = True
            self._persist(lease)

    async def sweep(self) -> None:
        expired = [lease.device_id for lease in list(self.leases.values())
                   if lease.profile["expires_at"] <= self.clock()
                   or (not lease.confirmed and lease.created_at + 90 <= self.clock())
                   or (lease.process is not None and lease.process.returncode is not None)]
        for device in expired:
            await self.revoke(device_id=device)

    async def close(self) -> None:
        # Preserve state for authorized restart, but stop every child now.
        for lease in list(self.leases.values()):
            await self._stop(lease)


def validate_profile(profile: object, now: float) -> dict:
    if (not isinstance(profile, dict) or profile.get("id") != "openflux:DE"
            or profile.get("country") != "DE" or type(profile.get("expires_at")) is not int
            or not now < profile["expires_at"] <= now + MAX_LEASE_SECONDS
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", str(profile.get("secret", "")))
            or not re.fullmatch(r"deytt-openflux-v1:[0-9a-f]{48}", str(profile.get("context", "")))):
        raise ValueError("invalid_profile")
    transports = profile.get("transports")
    if (not isinstance(transports, list) or len(transports) != 1 or not isinstance(transports[0], dict)
            or transports[0].get("type") != "cupsonline" or transports[0].get("name") != "cupsonline"
            or transports[0].get("priority") != 100):
        raise ValueError("invalid_transport")
    packed_rooms(transports[0].get("url"))
    return profile


def create_app(manager: Manager, token: str) -> web.Application:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", token):
        raise ValueError("invalid_controller_token")

    @web.middleware
    async def guard(request, handler):
        supplied = request.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(supplied, ("Bearer " + token).encode()):
            return web.json_response({"error": "unauthorized"}, status=401, headers={"Cache-Control": "no-store"})
        try:
            response = await handler(request)
        except (ValueError, KeyError, TypeError):
            response = web.json_response({"error": "invalid_request"}, status=400)
        except Unavailable:
            response = web.json_response({"error": "openflux_unavailable"}, status=503)
        response.headers["Cache-Control"] = "no-store"
        return response

    app = web.Application(middlewares=[guard], client_max_size=4096)

    async def issue(request):
        return web.json_response({"version": 1, "profiles": [await manager.lease(await request.json())]})

    async def listing(request):
        await manager.sweep()
        return web.json_response({"leases": [lease.metadata() for lease in manager.leases.values()]})

    async def revoke(request):
        body = await request.json()
        if not isinstance(body, dict) or set(body) - {"device_id", "owner_id", "session_id"}:
            raise ValueError("invalid_revoke")
        return web.json_response({"revoked": await manager.revoke(**body)})

    async def confirm(request):
        await manager.confirm(await request.json())
        return web.json_response({"ok": True})

    app.router.add_post("/internal/openflux/v1/lease", issue)
    app.router.add_get("/internal/openflux/v1/leases", listing)
    app.router.add_post("/internal/openflux/v1/revoke", revoke)
    app.router.add_post("/internal/openflux/v1/confirm", confirm)

    async def lifecycle(app):
        await manager.start()
        async def sweep_loop():
            while True:
                await asyncio.sleep(1)
                await manager.sweep()
        task = asyncio.create_task(sweep_loop())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            await manager.close()
    app.cleanup_ctx.append(lifecycle)
    return app


if __name__ == "__main__":
    os.umask(0o077)
    controller = Manager(Path(os.environ.get("OPENFLUX_STATE_DIR", "/var/lib/deytt-openflux")),
                         os.environ.get("OPENFLUX_HELPER", "/opt/deytt-openflux/openflux-exit"),
                         capacity=int(os.environ.get("OPENFLUX_MAX_WORKERS", "2")))
    web.run_app(create_app(controller, os.environ["OPENFLUX_MANAGER_TOKEN"]),
                host="127.0.0.1", port=18790, access_log=None, print=None)
