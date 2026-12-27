from app.routers.shared import (
    HTMLResponse,
    JSONResponse,
    ProvisioningError,
    RETRYABLE_PROVISIONING_STATUSES,
    RedirectResponse,
    Request,
    StarletteResponse,
    _admin_api_guard,
    _provision_tasks,
    asyncio,
    db,
    json,
    logger,
    probe_fingerprint,
    provisioning_manager,
    re,
    settings,
    templates,
    validate_request,
)
import uuid

from .common import (
    _server_control_record,
    _server_record,
    inspect_services,
    restart_service,
    service_catalog,
)
from app.routers._shared.admin import _admin_page_allowed, is_owner_role
from app.server_provisioning import CloudflareDNS, DNSChangeError

_server_restart_tasks: set[asyncio.Task] = set()
_server_dns_tasks: set[asyncio.Task] = set()


def _server_dns_names(server: dict) -> dict | None:
    if (
        not server or server.get("status") != "ready"
        or server.get("role") != "data-plane"
    ):
        return None
    edge_suffix = settings.edge_domain_suffix.strip(".").lower()
    trojan_suffix = settings.trojan_domain_suffix.strip(".").lower()
    valid_label = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
    if not all(valid_label.fullmatch(label) for label in (edge_suffix + "." + trojan_suffix).split(".")):
        return None
    domain = str(server.get("domain") or "").lower().rstrip(".")
    ending = "." + edge_suffix
    if not domain.endswith(ending):
        return None
    slug = domain[:-len(ending)]
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?", slug):
        return None
    trojan_name = f"tr-{slug}.{trojan_suffix}"
    if len(domain) > 253 or len(trojan_name) > 253:
        return None
    return {"edge": domain, "trojan": trojan_name}


def _cloudflare_dns() -> CloudflareDNS:
    if not settings.cloudflare_api_token or not settings.cloudflare_zone_id:
        raise ProvisioningError("Cloudflare DNS не настроен")
    return CloudflareDNS(settings.cloudflare_api_token, settings.cloudflare_zone_id)


async def _finish_server_dns_job(
    job_id: str, server_id: int, names: dict, address: str, revision: str,
    before: dict,
) -> None:
    operation = {
        "edge_name": names["edge"], "trojan_name": names["trojan"],
        "address": address, "revision": revision, "before": before,
    }
    try:
        await db.update_server_dns_job(
            job_id, server_id, status="running", step="повторная проверка DNS",
            progress=20, result=operation,
        )
        changed = await asyncio.to_thread(
            _cloudflare_dns().update_a_pair,
            names["edge"], names["trojan"], address, revision,
        )
        operation["after"] = changed["records"]
        await db.update_server_dns_job(
            job_id, server_id, status="ready", step="обе DNS-записи подтверждены",
            progress=100, result=operation,
        )
    except asyncio.CancelledError:
        raise
    except DNSChangeError as exc:
        status = "failed" if exc.rollback_verified else "verification_required"
        step = "исходные DNS-записи восстановлены" if exc.rollback_verified else "нужна сверка DNS"
        message = str(exc)
        try:
            await db.update_server_dns_job(
                job_id, server_id, status=status, step=step, progress=100,
                error=message, result=operation,
            )
        except Exception as persist_exc:
            logger.error(
                "[SERVERS] Could not persist DNS failure: %s",
                type(persist_exc).__name__,
            )
    except Exception as exc:
        logger.warning(
            "[SERVERS] DNS update failed server_id=%s: %s",
            server_id, type(exc).__name__,
        )
        message = str(exc) if isinstance(exc, ProvisioningError) else "не удалось проверить DNS"
        try:
            await db.update_server_dns_job(
                job_id, server_id, status="failed", step="изменение DNS не завершено",
                progress=100, error=message, result=operation,
            )
        except Exception as persist_exc:
            logger.error(
                "[SERVERS] Could not persist DNS job failure: %s",
                type(persist_exc).__name__,
            )


async def _provision_job_heartbeat(job_id: str) -> None:
    while True:
        try:
            await db.touch_provision_job(job_id)
        except Exception as exc:
            logger.warning(
                "[SERVERS] Could not refresh provisioning job %s: %s",
                job_id,
                type(exc).__name__,
            )
        await asyncio.sleep(60)


async def _finish_server_service_restart(
    job_id: str, server: dict, service_id: str
) -> None:
    result = {"service_id": service_id}
    try:
        await db.update_server_service_restart_job(
            job_id, server["id"], status="running", step="перезапуск сервиса",
            progress=25, result=result,
        )
        await asyncio.to_thread(restart_service, server, service_id)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning(
            "[SERVERS] Service restart job failed server_id=%s service=%s: %s",
            server["id"], service_id, type(exc).__name__,
        )
        try:
            await db.update_server_service_restart_job(
                job_id, server["id"], status="failed", step="перезапуск не подтверждён",
                progress=100, error="сервис не подтвердил перезапуск", result=result,
            )
        except Exception as persist_exc:
            logger.error(
                "[SERVERS] Could not persist restart job failure: %s",
                type(persist_exc).__name__,
            )
        return

    try:
        await db.update_server_service_restart_job(
            job_id, server["id"], status="ready", step="сервис работает",
            progress=100, result=result,
        )
    except Exception as exc:
        logger.error(
            "[SERVERS] Could not persist restart job result: %s",
            type(exc).__name__,
        )


def register(app):
    @app.get("/servers", response_class=HTMLResponse)
    async def servers_page(r: Request):
        """Мастер подключения и состояние data-plane серверов."""
        sess = db.get_session(r)
        if not sess or not _admin_page_allowed(r):
            return RedirectResponse(url="/", status_code=302)
        if sess.get("role") not in {"owner", "admin", "network_operator"}:
            return StarletteResponse("нужны права администратора", status_code=403)
        await db.reconcile_stale_provision_jobs()
        await db.reconcile_stale_server_service_restart_jobs()
        async with db.connect() as d:
            rows = await (
                await d.execute(
                    "SELECT id, COALESCE(name, region, host), host, domain, region, "
                    "provisioning_status, provisioning_step, last_error, provisioned_at, "
                    "ssh_user, ssh_port, role, ssh_fingerprint FROM servers ORDER BY created_at DESC"
                )
            ).fetchall()
        servers = [
            {
                "id": row[0],
                "name": row[1],
                "host": row[2],
                "domain": row[3],
                "region": row[4],
                "status": row[5] or "ready",
                "step": row[6] or "",
                "error": row[7] or "",
                "provisioned_at": row[8],
                "ssh_user": row[9] or "root",
                "ssh_port": row[10] or 22,
                "role": row[11] or "data-plane",
                "ssh_fingerprint": row[12] or "",
            }
            for row in rows
        ]
        for server in servers:
            server["dns_pair"] = _server_dns_names(server)
        return templates.TemplateResponse(
            r,
            "servers.html",
            {
                "request": r,
                "servers": servers,
                "can_provision": is_owner_role(sess.get("role", "")),
                "can_manage_dns": is_owner_role(sess.get("role", "")) and bool(
                    settings.cloudflare_api_token and settings.cloudflare_zone_id
                ),
                "csrf_token": sess.get("csrf", ""),
                "service_catalog": service_catalog(),
                "dns_ready": bool(
                    settings.cloudflare_api_token and settings.cloudflare_zone_id
                ),
                "domain_suffix": settings.edge_domain_suffix,
                "auto_pick_host": settings.happ_auto_pick_host,
            },
        )

    @app.get("/api/servers/{server_id}/services")
    async def server_services(server_id: int, r: Request):
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        server = _server_control_record(await _server_record(server_id))
        if not server:
            return JSONResponse({"error": "сервер не найден"}, status_code=404)
        return JSONResponse(inspect_services(server))

    @app.post("/api/servers/{server_id}/services/{service_id}/restart")
    async def restart_server_service(server_id: int, service_id: str, r: Request):
        session, error = _admin_api_guard(r)
        if error:
            return error
        server = _server_control_record(await _server_record(server_id))
        if not server:
            return JSONResponse({"error": "сервер не найден"}, status_code=404)
        if server["status"] != "ready":
            return JSONResponse(
                {"error": "состояние узла не готово к операции"}, status_code=409
            )
        if service_id not in {item["id"] for item in service_catalog()}:
            return JSONResponse({"error": "неизвестный сервис"}, status_code=400)
        try:
            preflight = await asyncio.wait_for(
                asyncio.to_thread(inspect_services, server),
                timeout=30,
            )
        except asyncio.TimeoutError:
            return JSONResponse({"error": "узел не ответил на предварительную проверку"}, status_code=409)
        except Exception as exc:
            logger.warning(
                "[SERVERS] Service preflight failed server_id=%s service=%s: %s",
                server_id,
                service_id,
                type(exc).__name__,
            )
            return JSONResponse(
                {"error": "предварительная проверка не выполнена"}, status_code=409
            )
        services = preflight.get("services") if isinstance(preflight, dict) else None
        service = next(
            (
                item for item in services
                if isinstance(item, dict) and item.get("id") == service_id
            ),
            None,
        ) if isinstance(services, list) else None
        if (
            not isinstance(preflight, dict)
            or preflight.get("mode") != "ssh"
            or not service
            or service.get("status") not in {"active", "inactive", "failed"}
        ):
            return JSONResponse(
                {"error": "состояние сервиса не удалось проверить"},
                status_code=409,
            )
        job_id = uuid.uuid4().hex
        try:
            await db.create_server_service_restart_job(
                job_id, server_id, int(session["user_id"]), service_id
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)
        except Exception as exc:
            logger.error(
                "[SERVERS] Could not persist service restart job: %s",
                type(exc).__name__,
            )
            return JSONResponse({"error": "не удалось сохранить задание"}, status_code=503)

        task = asyncio.create_task(
            _finish_server_service_restart(job_id, server, service_id),
            name=f"restart-server-service-{job_id}",
        )
        _server_restart_tasks.add(task)
        task.add_done_callback(_server_restart_tasks.discard)
        return JSONResponse({"job_id": job_id}, status_code=202)

    @app.get("/api/servers/{server_id}/operations/{job_id}")
    async def server_operation_status(server_id: int, job_id: str, r: Request):
        session, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        try:
            job = await db.get_server_service_restart_job(job_id, server_id)
        except Exception as exc:
            logger.warning(
                "[SERVERS] Could not read service restart job %s: %s",
                job_id, type(exc).__name__,
            )
            return JSONResponse(
                {"error": "не удалось проверить состояние задания"}, status_code=503
            )
        if (
            not job
            or (
                not is_owner_role(session.get("role", ""))
                and job["actor_user_id"] != int(session["user_id"])
            )
        ):
            return JSONResponse({"error": "задание не найдено"}, status_code=404)
        return JSONResponse({
            "id": job["id"], "server_id": job["server_id"],
            "service_id": job["service_id"], "status": job["status"],
            "step": job["step"], "progress": job["progress"],
            "error": job["error"],
        })

    @app.get("/api/servers/{server_id}/dns")
    async def server_dns_status(server_id: int, r: Request):
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        server = _server_control_record(await _server_record(server_id))
        names = _server_dns_names(server)
        if not names:
            return JSONResponse({"error": "готовый edge-узел не найден"}, status_code=404)
        try:
            dns = _cloudflare_dns()
            snapshot = await asyncio.to_thread(
                dns.inspect_a_pair, names["edge"], names["trojan"]
            )
            latest_job = await db.get_latest_server_dns_job(server_id)
        except Exception as exc:
            logger.warning(
                "[SERVERS] DNS status unavailable server_id=%s: %s",
                server_id, type(exc).__name__,
            )
            return JSONResponse({"error": "не удалось проверить DNS"}, status_code=503)
        return JSONResponse({
            "edge_name": names["edge"], "trojan_name": names["trojan"],
            "records": snapshot["records"], "revision": snapshot["revision"],
            "last_job": ({
                "id": latest_job["id"], "status": latest_job["status"],
                "step": latest_job["step"], "error": latest_job["error"],
            } if latest_job else None),
        })

    @app.post("/api/servers/{server_id}/dns")
    async def update_server_dns(server_id: int, r: Request):
        session, error = _admin_api_guard(r)
        if error:
            return error
        server = _server_control_record(await _server_record(server_id))
        names = _server_dns_names(server)
        if not names:
            return JSONResponse({"error": "готовый edge-узел не найден"}, status_code=404)
        try:
            body = await r.json()
            if not isinstance(body, dict):
                raise ValueError("неверный запрос")
            address = CloudflareDNS.validate_public_ipv4(body.get("address", ""))
            revision = str(body.get("revision") or "")
            if not re.fullmatch(r"[a-f0-9]{64}", revision):
                raise ValueError("обновите состояние DNS перед изменением")
            dns = _cloudflare_dns()
            snapshot = await asyncio.to_thread(
                dns.inspect_a_pair, names["edge"], names["trojan"]
            )
            CloudflareDNS.validate_a_pair(snapshot)
            if snapshot["revision"] != revision:
                return JSONResponse(
                    {"error": "DNS-записи изменились; обновите состояние"},
                    status_code=409,
                )
        except (ValueError, ProvisioningError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        except Exception as exc:
            logger.warning(
                "[SERVERS] DNS preflight failed server_id=%s: %s",
                server_id, type(exc).__name__,
            )
            return JSONResponse({"error": "не удалось проверить DNS"}, status_code=503)
        job_id = uuid.uuid4().hex
        operation = {
            "edge_name": names["edge"], "trojan_name": names["trojan"],
            "address": address, "revision": revision, "before": snapshot["records"],
        }
        try:
            await db.create_server_dns_job(
                job_id, server_id, int(session["user_id"]), operation
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)
        except Exception as exc:
            logger.error(
                "[SERVERS] Could not persist DNS job: %s", type(exc).__name__
            )
            return JSONResponse({"error": "не удалось сохранить задание"}, status_code=503)
        task = asyncio.create_task(
            _finish_server_dns_job(
                job_id, server_id, names, address, revision, snapshot["records"]
            ),
            name=f"update-server-dns-{job_id}",
        )
        _server_dns_tasks.add(task)
        task.add_done_callback(_server_dns_tasks.discard)
        return JSONResponse({"job_id": job_id}, status_code=202)

    @app.get("/api/servers/{server_id}/dns/jobs/{job_id}")
    async def server_dns_job_status(server_id: int, job_id: str, r: Request):
        session, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        try:
            job = await db.get_server_dns_job(job_id, server_id)
        except Exception as exc:
            logger.warning(
                "[SERVERS] Could not read DNS job %s: %s", job_id, type(exc).__name__
            )
            return JSONResponse({"error": "не удалось проверить задание"}, status_code=503)
        if not job or (
            not is_owner_role(session.get("role", ""))
            and job["actor_user_id"] != int(session["user_id"])
        ):
            return JSONResponse({"error": "задание не найдено"}, status_code=404)
        return JSONResponse({
            "id": job["id"], "status": job["status"], "step": job["step"],
            "progress": job["progress"], "error": job["error"],
        })

    @app.post("/api/servers/fingerprint")
    async def server_fingerprint(r: Request):
        _, error = _admin_api_guard(r)
        if error:
            return error
        try:
            body = await r.json()
            host = str(body.get("ssh_host", "")).strip().lower()
            port = int(body.get("ssh_port", 22))
            if not 1 <= port <= 65535:
                raise ValueError("SSH-порт вне диапазона")
            result = await asyncio.wait_for(
                asyncio.to_thread(probe_fingerprint, host, port),
                timeout=15,
            )
            return JSONResponse(result)
        except (ValueError, OSError, asyncio.TimeoutError, Exception) as exc:
            logger.warning(
                "[SERVERS] SSH fingerprint probe failed: %s", type(exc).__name__
            )
            message = (
                str(exc)
                if isinstance(exc, ValueError)
                else "не удалось получить SSH fingerprint"
            )
            return JSONResponse({"error": message}, status_code=400)

    async def finish_server_provision(job, provision_request) -> None:
        heartbeat = asyncio.create_task(_provision_job_heartbeat(job.id))
        try:
            node = await asyncio.to_thread(
                provisioning_manager.run, job, provision_request
            )
            job.result = {
                "domain": node["domain"],
                "trojan_host": node["trojan_host"],
            }
            async with db.connect() as d:
                await d.execute(
                    "UPDATE servers SET provisioning_status='ready', provisioning_step='готов', "
                    "last_error=NULL, is_active=TRUE, provisioned_at=NOW(), last_checked_at=NOW(), "
                    "updated_at=NOW() WHERE id=?",
                    (job.server_id,),
                )
                await d.commit()
            await db.update_provision_job(job)
        except Exception as exc:
            logger.error(
                "[SERVERS] Provisioning job %s failed: %s", job.id, type(exc).__name__
            )
            if job.status == "ready":
                job.status = "verification_required"
                job.step = "требуется сверка состояния"
                job.error = (
                    "установка завершилась, но состояние узла не подтверждено; "
                    "проверьте его перед повторным запуском"
                )
            else:
                job.status = "failed"
                job.step = "ошибка"
                job.error = job.error or "установка не завершена"
                try:
                    async with db.connect() as d:
                        await d.execute(
                            "UPDATE servers SET provisioning_status='failed', provisioning_step='ошибка', "
                            "last_error=?, is_active=FALSE, updated_at=NOW() WHERE id=?",
                            (job.error, job.server_id),
                        )
                        await d.commit()
                except Exception as state_exc:
                    logger.error(
                        "[SERVERS] Could not persist failed server status: %s",
                        type(state_exc).__name__,
                    )
            try:
                await db.update_provision_job(job)
            except Exception as state_exc:
                logger.error(
                    "[SERVERS] Could not persist final job status: %s",
                    type(state_exc).__name__,
                )
        finally:
            heartbeat.cancel()
            try:
                await heartbeat
            except asyncio.CancelledError:
                pass
            provisioning_manager.on_update = None
            provisioning_manager.discard(job.id)

    @app.post("/api/servers/provision")
    async def provision_server(r: Request):
        session, error = _admin_api_guard(r)
        if error:
            return error
        if not (settings.cloudflare_api_token and settings.cloudflare_zone_id):
            return JSONResponse(
                {
                    "error": "на основном сервере не настроена автоматизация Cloudflare DNS",
                },
                status_code=503,
            )
        if not settings.edge_le_email or not settings.hysteria_auth_url:
            return JSONResponse(
                {
                    "error": "задайте EDGE_LE_EMAIL и HYSTERIA_AUTH_URL на основном сервере",
                },
                status_code=503,
            )
        body = await r.json()
        job = None
        server_id = None
        try:
            provision_request = validate_request(body)
            body["password"] = ""
            # Резервируем единственный provisioning-слот до первого await с БД.
            job = provisioning_manager.create(0)
            await db.reconcile_stale_provision_jobs()
            await db.create_provision_job(job, int(session["user_id"]))
            async with db.connect() as d:
                existing = await (
                    await d.execute(
                        "SELECT id, provisioning_status FROM servers WHERE domain=?",
                        (provision_request.domain,),
                    )
                ).fetchone()
                if existing and existing[1] not in RETRYABLE_PROVISIONING_STATUSES:
                    raise ProvisioningError("сервер с таким доменом уже существует")
                values = (
                    provision_request.name,
                    provision_request.ssh_host,
                    provision_request.label,
                    json.dumps({"hysteria": [8443, 8445, 8447], "xray": [20443]}),
                    provision_request.ssh_host,
                    provision_request.ssh_user,
                    provision_request.ssh_port,
                    provision_request.expected_fingerprint,
                )
                if existing:
                    await d.execute(
                        "UPDATE servers SET name=?, host=?, region=?, protocol_ports=?, "
                        "ssh_host=?, ssh_user=?, ssh_port=?, ssh_fingerprint=?, "
                        "provisioning_status='installing', provisioning_step='ожидание', "
                        "last_error=NULL, updated_at=NOW() WHERE id=?",
                        (*values, existing[0]),
                    )
                    server_id = int(existing[0])
                else:
                    row = await (
                        await d.execute(
                            "INSERT INTO servers (name, host, domain, region, protocol_ports, is_active, role, "
                            "ssh_host, ssh_user, ssh_port, ssh_fingerprint, provisioning_status, provisioning_step) "
                            "VALUES (?, ?, ?, ?, ?, FALSE, 'data-plane', ?, ?, ?, ?, 'installing', 'ожидание') "
                            "RETURNING id",
                            (
                                provision_request.name,
                                provision_request.ssh_host,
                                provision_request.domain,
                                provision_request.label,
                                values[3],
                                provision_request.ssh_host,
                                provision_request.ssh_user,
                                provision_request.ssh_port,
                                provision_request.expected_fingerprint,
                            ),
                        )
                    ).fetchone()
                    server_id = int(row[0])
                await d.commit()
            job.server_id = server_id
            await db.update_provision_job(job)
            loop = asyncio.get_running_loop()

            def persist_progress(current_job):
                future = asyncio.run_coroutine_threadsafe(
                    db.update_provision_job(current_job), loop
                )
                try:
                    future.result(timeout=20)
                except Exception as persist_exc:
                    future.cancel()
                    raise ProvisioningError(
                        "не удалось сохранить состояние задания"
                    ) from persist_exc

            provisioning_manager.on_update = persist_progress
            task = asyncio.create_task(
                finish_server_provision(job, provision_request),
                name=f"provision-edge-{job.id}",
            )
            _provision_tasks.add(task)
            task.add_done_callback(_provision_tasks.discard)
            logger.info(
                "[SERVERS] Provisioning started server_id=%s job=%s", server_id, job.id
            )
            return JSONResponse(
                {"job_id": job.id, "server_id": server_id}, status_code=202
            )
        except (ValueError, ProvisioningError) as exc:
            body["password"] = ""
            if job is not None:
                job.status, job.step, job.error = "failed", "не начато", str(exc)[:300]
                if server_id:
                    try:
                        async with db.connect() as d:
                            await d.execute(
                                "UPDATE servers SET provisioning_status='failed', "
                                "provisioning_step='не начато', last_error=?, "
                                "is_active=FALSE, updated_at=NOW() WHERE id=?",
                                (job.error, server_id),
                            )
                            await d.commit()
                    except Exception:
                        pass
                try:
                    await db.update_provision_job(job)
                except Exception as exc:
                    logger.warning("[SERVERS] Could not persist provision job state: %s", type(exc).__name__)
                provisioning_manager.on_update = None
                provisioning_manager.discard(job.id)
            return JSONResponse({"error": str(exc)}, status_code=400)
        except Exception as exc:
            body["password"] = ""
            if job is not None:
                job.status, job.step, job.error = "failed", "не начато", "не удалось создать задание"
                try:
                    await db.update_provision_job(job)
                except Exception as exc:
                    logger.warning("[SERVERS] Could not persist provision job state: %s", type(exc).__name__)
                provisioning_manager.on_update = None
                provisioning_manager.discard(job.id)
            logger.error(
                "[SERVERS] Could not create provisioning job: %s", type(exc).__name__
            )
            return JSONResponse(
                {"error": "не удалось создать задание установки"}, status_code=500
            )

    @app.get("/api/servers/jobs/{job_id}")
    async def server_job(job_id: str, r: Request):
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        job = await db.get_provision_job(job_id)
        if not job:
            return JSONResponse({"error": "задание не найдено"}, status_code=404)
        return JSONResponse(job)
