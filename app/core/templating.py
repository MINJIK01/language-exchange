from datetime import date
from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.core.i18n import Ref, pick_language

_APP_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIRS: list[Path] = sorted(_APP_DIR.glob("*/templates"))


def subject_particle(name: str) -> str:
    """The Korean subject particle after a name: 이 after a final consonant, 가 after a vowel."""
    last = name.strip()[-1:]
    if "가" <= last <= "힣":
        return "이" if (ord(last) - ord("가")) % 28 else "가"
    return "이(가)"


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

    def month_day(value: date | str) -> str:
        if isinstance(value, str):
            value = date.fromisoformat(value[:10])
        return t("date.month_day", month=Ref(f"date.month.m{value.month}"), day=value.day)

    def month_day_weekday(value: date) -> str:
        return t(
            "date.month_day_weekday",
            month=Ref(f"date.month.m{value.month}"),
            day=value.day,
            weekday=Ref(f"date.weekday_short.w{value.weekday()}"),
        )

    def with_ga(name: str) -> str:
        """The name followed by its Korean subject particle; the bare name in other languages."""
        return f"{name}{subject_particle(name)}" if lang == "ko" else name

    return request.app.state.templates.TemplateResponse(
        request,
        name,
        {
            **(context or {}),
            "lang": lang,
            "t": t,
            "month_day": month_day,
            "month_day_weekday": month_day_weekday,
            "with_ga": with_ga,
        },
        status_code=status_code,
    )
