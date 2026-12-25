from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from contextlib import asynccontextmanager
from pathlib import Path
from app.database import db
from app.routers import register_routes
from app.security import (
    AdminPathPrefixMiddleware,
    AdminSessionMiddleware,
    SecurityHeadersMiddleware,
)
from app.logging_config import setup_logging, get_logger
from app.usage_tracker import usage_tracker
from app.vpn_diagnostics import VpnDiagnosticsMiddleware
from app import mtproxy
from app import openflux
from app.speed_measurement import router as speed_measurement_router

# Настраиваем логирование ДО всего остального
setup_logging()
logger = get_logger("main")

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting up...")
    await db.init()
    logger.info("Database initialized")
    await usage_tracker.start()
    await mtproxy.start_monitor(db)
    await openflux.start()
    try:
        yield
    finally:
        logger.info("Shutting down...")
        await openflux.stop()
        await mtproxy.stop_monitor()
        await usage_tracker.stop()

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(
    title="deyt. | vpn admin",
    lifespan=lifespan,
    # The application owns `/admin`; the proxy keeps this path unchanged.
    # Скрываем документацию в production
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

# Middleware безопасности (добавляется первым)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
app.add_middleware(AdminPathPrefixMiddleware)
app.add_middleware(AdminSessionMiddleware)
app.add_middleware(VpnDiagnosticsMiddleware)

# Статика
# Administrative resources are not published at the root of the site.
app.mount("/admin/static", StaticFiles(directory=BASE_DIR / "static"), name="admin-static")


# Health check
@app.get("/health")
async def health_check():
    return {"status": "ok"}

# Роуты
register_routes(app)
app.include_router(speed_measurement_router)

if __name__ == "__main__":
    import uvicorn
    from app.config import settings

    logger.info(f"Starting server on {settings.host}:{settings.port}")
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        # Скрываем версию сервера в заголовках
        server_header=False,
        # Уровень логов uvicorn
        log_level="info",
    )
