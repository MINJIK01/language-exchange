import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core.db import DatabaseError
from app.core.deps import get_db

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/health")
def health(request: Request) -> JSONResponse:
    # get_db is called here, not injected, so a migration failure is reported as 503 too.
    try:
        get_db(request).execute("SELECT 1")
    except (DatabaseError, ValueError) as exc:
        logger.warning("health check failed: %s", exc)
        return JSONResponse({"status": "error"}, status_code=503)
    return JSONResponse({"status": "ok"})
