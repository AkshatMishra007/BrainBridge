"""BrainBridge API (FastAPI). Mirrors the original contract: JSON bodies, {"error": "..."} on failure,
201 for POST creations, session in the HttpOnly `bb_session` cookie."""
from __future__ import annotations

import logging

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .common import HttpError
from .db import ensure_ready
from .security import ConfigurationError, is_production

log = logging.getLogger("brainbridge")



def _show_docs() -> bool:
    try:
        return not is_production()
    except Exception:  # an unreadable DATABASE_URL; starting up reports it
        return False


# The list of endpoints is a help for developers and is not published in production.
app = FastAPI(
    title="BrainBridge API", version="1.0.0", redoc_url=None,
    docs_url="/api/docs" if _show_docs() else None, openapi_url="/api/openapi.json" if _show_docs() else None,
)


@app.exception_handler(HttpError)
async def http_error(_req: Request, exc: HttpError):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def validation_error(_req: Request, exc: RequestValidationError):
    return JSONResponse({"error": "Invalid request body."}, status_code=400)


@app.exception_handler(psycopg.DataError)
async def data_error(_req: Request, exc: psycopg.DataError):
    """For example a NUL character, which PostgreSQL cannot store. The value itself is not logged."""
    log.warning("Rejected input the database cannot store: %s", type(exc).__name__)
    return JSONResponse({"error": "The request contains characters or values that cannot be stored."}, status_code=400)


@app.exception_handler(ConfigurationError)
async def configuration_error(_req: Request, exc: ConfigurationError):
    log.error("%s", exc)
    return JSONResponse({"error": "The server is not set up correctly. Its log names the setting to change."}, status_code=503)


@app.exception_handler(Exception)
async def unhandled(_req: Request, exc: Exception):
    log.exception("Unhandled error", exc_info=exc)
    return JSONResponse({"error": "Something went wrong on the server. Please try again."}, status_code=500)


@app.on_event("startup")
def _startup() -> None:
    ensure_ready()


from .routers import account, auth, signup, org, knowledge, interviews, documents, risk, transfers, assistant, dashboard, handover  # noqa: E402

for r in (auth, signup, account, org, knowledge, interviews, documents, risk, transfers, assistant, dashboard, handover):
    app.include_router(r.router)
