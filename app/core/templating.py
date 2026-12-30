from datetime import date
from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.core.i18n import Ref, pick_language

_APP_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIRS: list[Path] = sorted(_APP_DIR.glob("*/templates"))


def make_templates(dirs: list[Path]) -> Jinja2Templates:
    return Jinja2Templates(directory=dirs)


def render(
    request: Request,
    name: str,
    context: dict | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    lang = getattr(request.state, "lang", None) or pick_language(
        request.headers.get("accept-language")
    )
    translator = request.app.state.translator

    def t(key: str, **kwargs) -> str:
        return translator.t(lang, key, **kwargs)

    def month_day(value: date) -> str:
        return t("date.month_day", month=Ref(f"date.month.m{value.month}"), day=value.day)

    return request.app.state.templates.TemplateResponse(
        request,
        name,
        {**(context or {}), "lang": lang, "t": t, "month_day": month_day},
        status_code=status_code,
    )
