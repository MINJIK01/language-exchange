from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles

from app.auth import join as join_routes
from app.auth import routes as auth_routes
from app.auth.session import refresh_session_middleware
from app.cards import homework_routes as card_homework_routes
from app.cards import routes as cards_routes
from app.core import health, sw
from app.core.clock import Clock, SystemClock
from app.core.config import VAPID_SUBJECT, Settings
from app.core.db import open_database
from app.core.errors import register_error_handlers
from app.core.i18n import MESSAGES_DIR, Translator, load_messages
from app.core.migrate import MIGRATIONS_DIR
from app.core.templating import TEMPLATE_DIRS, make_templates
from app.goals import routes as goals_routes
from app.home import routes as home_routes
from app.me import routes as me_routes
from app.push import routes as push_routes
from app.push.sender import PywebpushSender
from app.subjects import invite_routes
from app.subjects import manage_routes as subject_manage_routes
from app.subjects import routes as subjects_routes
from app.tasks import list_routes as task_list_routes
from app.tasks import repeat_routes as repeat_routes
from app.tasks import routes as tasks_routes

_STATIC_DIR = Path(__file__).resolve().parent / "core" / "static"


def create_app(
    settings: Settings,
    *,
    clock: Clock | None = None,
    http_client: httpx.Client | None = None,
    migrations_dir: Path = MIGRATIONS_DIR,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.clock = clock or SystemClock()
    app.state.db = open_database(settings, client=http_client)
    app.state.translator = Translator(load_messages(MESSAGES_DIR))
    app.state.templates = make_templates(TEMPLATE_DIRS)
    app.state.migrations_dir = migrations_dir
    app.state.push_sender = (
        PywebpushSender(settings.vapid_private_key, VAPID_SUBJECT)
        if settings.vapid_private_key
        else None
    )
    app.state.migrated = False

    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")
    app.include_router(health.router)
    app.include_router(sw.router)
    # Feature routers are added here with include_router, starting with G1.
    app.include_router(auth_routes.router)
    app.include_router(join_routes.router)
    app.include_router(home_routes.router)
    app.include_router(me_routes.router)
    app.include_router(push_routes.router)
    app.include_router(push_routes.jobs_router)
    app.add_exception_handler(RequestValidationError, push_routes.validation_error)
    app.include_router(subjects_routes.router)
    app.include_router(subject_manage_routes.router)
    app.include_router(goals_routes.router)
    app.include_router(card_homework_routes.router)  # before /cards/{card_id}
    app.include_router(cards_routes.router)
    app.include_router(invite_routes.router)
    app.include_router(task_list_routes.router)
    app.include_router(tasks_routes.router)
    app.include_router(repeat_routes.router)
    app.middleware("http")(refresh_session_middleware)
    register_error_handlers(app)
    return app
