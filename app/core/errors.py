import logging

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.templating import render

logger = logging.getLogger(__name__)


async def _http_exception(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        return render(
            request,
            "error.html",
            {"title": "error.not_found.title", "body": "error.not_found.body"},
            status_code=404,
        )
    return await http_exception_handler(request, exc)


async def _unhandled(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return render(
        request,
        "error.html",
        {"title": "error.server.title", "body": "error.server.body"},
        status_code=500,
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(Exception, _unhandled)
