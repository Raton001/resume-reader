import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes import auth, candidates, dashboard, duplicates, emails, exports, organization, uploads, users
from app.bootstrap import bootstrap_admin
from app.core.config import settings
from app.core.db import SessionLocal
from app.core.logging import configure_logging

configure_logging()
log = logging.getLogger("app")
MB = 1024 * 1024


@asynccontextmanager
async def lifespan(_: FastAPI):
    with SessionLocal() as db:
        try:
            bootstrap_admin(db)
        except Exception:  # database may not be migrated yet
            log.exception("Admin bootstrap skipped")
    yield


app = FastAPI(
    title="ResumeExtractor API",
    version="1.0.0",
    description="Bulk resume extraction & candidate management API. Authenticate with the session cookie "
                "(browser, CSRF header required) or `Authorization: Bearer <token>` from `POST /api/auth/token`.",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-CSRF-Token", "Authorization"],
)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    # Reject oversized request bodies before they are spooled to disk.
    if request.method in ("POST", "PUT", "PATCH"):
        length = request.headers.get("content-length")
        is_upload = request.url.path.startswith("/api/uploads")
        if is_upload:
            limit = (settings.MAX_UPLOAD_FILE_SIZE_MB * 2 + settings.MAX_FILES_PER_REQUEST * settings.MAX_RESUME_FILE_SIZE_MB) * MB
        elif request.url.path.startswith("/api/email/"):  # spreadsheet uploads (recipients, SMTP accounts)
            limit = (settings.EMAIL_MAX_SPREADSHEET_MB + 1) * MB
        else:
            limit = 5 * MB
        if length is None and is_upload and request.headers.get("transfer-encoding"):
            return JSONResponse({"detail": "Content-Length is required for uploads"}, status_code=411)
        if length is not None and (not length.isdigit() or int(length) > limit):
            return JSONResponse({"detail": "Request body too large"}, status_code=413)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if not request.url.path.startswith("/api/docs") and not request.url.path.startswith("/api/redoc"):
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    if request.url.path.startswith("/api/") and "cache-control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"
    if settings.COOKIE_SECURE:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.exception_handler(StarletteHTTPException)
async def http_error(_: Request, exc: StarletteHTTPException):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    errors = [{"loc": list(e.get("loc", [])), "msg": e.get("msg")} for e in exc.errors()]
    first = errors[0]["msg"] if errors else "Invalid request"
    return JSONResponse({"detail": first, "errors": errors}, status_code=422)


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    log.exception("Unhandled error", exc_info=exc)
    return JSONResponse({"detail": "Internal server error"}, status_code=500)


@app.get("/api/health", tags=["health"])
def health():
    with SessionLocal() as db:
        db.execute(text("SELECT 1"))
    return {"status": "ok"}


for r in (auth, uploads, candidates, duplicates, exports, dashboard, users, organization, emails):
    app.include_router(r.router, prefix="/api")
