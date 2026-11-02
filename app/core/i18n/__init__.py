import tomllib
from pathlib import Path

LANGS = ("ko", "zh")
MESSAGES_DIR = Path(__file__).parent


def _flatten(table: dict, prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in table.items():
        full = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(_flatten(value, f"{full}."))
        else:
            flat[full] = value
    return flat


def load_messages(directory: Path) -> dict[str, dict[str, str]]:
    return {
        lang: _flatten(tomllib.loads((directory / f"{lang}.toml").read_text("utf-8")))
        for lang in LANGS
    }


def pick_language(accept_language: str | None) -> str:
    """Pick ko or zh from an Accept-Language header; ko when neither is asked for."""
    if not accept_language:
        return "ko"
    candidates: list[tuple[float, str]] = []
    for part in accept_language.split(","):
        tag, *params = (p.strip() for p in part.split(";"))
        q = 1.0
        for param in params:
            if param.lower().startswith("q="):
                try:
                    q = float(param[2:])
                except ValueError:
                    q = 0.0
        primary = tag.lower().split("-")[0]
        if q > 0 and primary in LANGS:
            candidates.append((q, primary))
    if not candidates:
        return "ko"
    # max() keeps the first of equal q, which is the one listed first in the header
    return max(candidates, key=lambda c: c[0])[1]


class Translator:
    def __init__(self, messages: dict[str, dict[str, str]]):
        self.messages = messages

    def t(self, lang: str, key: str, **kwargs) -> str:
        return self.messages[lang][key].format(**kwargs)
