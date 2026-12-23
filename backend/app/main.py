"""FastAPI application entry point."""
from __future__ import annotations

import logging
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .config import get_settings
from .db import SessionLocal
from .routers import analysis, auth_admin, core, excel, simple

log = logging.getLogger("hanaky")
settings = get_settings()

app = FastAPI(title="Al Hanaky Portfolio Engine", version="1.0.0",
              description="Preferred Square — portfolio report extraction, standardization, analytics and reporting.")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = response.headers.get("Cache-Control", "no-store")
    response.headers["X-Response-Time-ms"] = f"{(time.perf_counter() - start) * 1000:.0f}"
    return response


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error. The error has been logged."})


for r in (auth_admin.router, core.router, excel.router, analysis.router, simple.router):
    app.include_router(r)


@app.get("/health")
def health():
    status = {"api": "ok"}
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        status["database"] = "ok"
    except Exception as exc:  # pragma: no cover
        status["database"] = f"error: {exc.__class__.__name__}"
    return status
