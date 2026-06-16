from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.cors import CORSMiddleware

from .config import settings
from .db import init_db
from .routers import admin, admin_media, admin_media_measurements, admin_users, api, auth
from .utils.datetime import format_app_datetime

app = FastAPI(title=settings.app_name)

# Filtro global para mostrar fechas en la zona horaria configurada.
admin.templates.env.filters["local_datetime"] = format_app_datetime
admin_media.templates.env.filters["local_datetime"] = format_app_datetime
admin_media_measurements.templates.env.filters["local_datetime"] = format_app_datetime
admin_users.templates.env.filters["local_datetime"] = format_app_datetime
auth.templates.env.filters["local_datetime"] = format_app_datetime


# CORS configurable por .env.
# No afecta la navegación normal del panel, pero permite controlar llamadas externas a la API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=settings.cors_allow_credentials,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Origin", "X-Requested-With"],
)

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    same_site="lax",
    https_only=False,
    max_age=60 * 60 * 8,
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)

    if not settings.security_headers_enabled:
        return response

    # Headers seguros que no cambian la lógica funcional del sistema.
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    response.headers.setdefault("X-XSS-Protection", "0")

    if settings.security_csp_enabled:
        # CSP compatible con el panel actual: permite CSS/JS inline para no romper templates existentes.
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'self'; "
            "img-src 'self' data: https:; "
            "font-src 'self' data: https:; "
            "style-src 'self' 'unsafe-inline' https:; "
            "script-src 'self' 'unsafe-inline' https:; "
            "connect-src 'self' https: http://127.0.0.1:* http://localhost:*;"
        )

    if settings.security_hsts_enabled:
        response.headers.setdefault(
            "Strict-Transport-Security",
            f"max-age={settings.security_hsts_max_age}; includeSubDomains",
        )

    return response
app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(auth.router)
app.include_router(admin.router)
# Importante: measurements se registra antes de admin_media porque admin_media tiene /{outlet_id}.
app.include_router(admin_media_measurements.router)
app.include_router(admin_media.router)
app.include_router(admin_users.router)
app.include_router(api.router)


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/")
def root():
    return RedirectResponse("/admin")


@app.get("/health")
def health():
    return {"ok": True, "service": settings.app_name}
