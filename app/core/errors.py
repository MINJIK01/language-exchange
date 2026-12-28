import logging

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth.session import optional_user
from app.core.deps import get_clock, get_db, get_settings
from app.core.templating import render

logger = logging.getLogger(__name__)


def loggable_path(path: str) -> str:
    """The path for logs: an invite link's token is a secret and never logged."""
    return "/invite/<token>" if path.startswith("/invite/") else path


class RedactInviteTokens(logging.Filter):
    """Hide invite tokens in the server's access log lines."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) > 2 and isinstance(args[2], str):
            record.args = (*args[:2], loggable_path(args[2]), *args[3:])
        return True


def _lookup_user_lang(request: Request) -> None:
    optional_user(request, get_db(request), get_clock(request), get_settings(request))


async def _ensure_lang(request: Request) -> None:
    """Use the logged-in user's language when no dependency has resolved it (e.g. no route)."""
    if getattr(request.state, "lang", None):
        return
    try:
        await run_in_threadpool(_lookup_user_lang, request)
    except Exception:
        logger.warning("Could not look up the user's language for an error page", exc_info=True)


async def _http_exception(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        await _ensure_lang(request)
        return render(
            request,
            "error.html",
            {"title": "error.not_found.title", "body": "error.not_found.body"},
            status_code=404,
        )
    if exc.status_code == 409:
        await _ensure_lang(request)
        return render(
            request,
            "error.html",
            {"title": "error.conflict.title", "body": "error.conflict.body"},
            status_code=409,
        )
    return await http_exception_handler(request, exc)


async def _unhandled(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, loggable_path(request.url.path))
    return render(
        request,
        "error.html",
        {"title": "error.server.title", "body": "error.server.body"},
        status_code=500,
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(Exception, _unhandled)
    access_log = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactInviteTokens) for f in access_log.filters):
        access_log.addFilter(RedactInviteTokens())
