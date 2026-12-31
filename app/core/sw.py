import json
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.core.i18n import LANGS

router = APIRouter()

_SOURCE = (Path(__file__).parent / "sw.js").read_text("utf-8")


@router.get("/sw.js", include_in_schema=False)
def service_worker(request: Request) -> Response:
    translator = request.app.state.translator
    body = {lang: translator.t(lang, "push.default.body") for lang in LANGS}
    script = _SOURCE.replace("__DEFAULT_BODY__", json.dumps(body, ensure_ascii=False))
    return Response(
        script,
        media_type="text/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )
