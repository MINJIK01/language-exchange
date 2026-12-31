"""Readings of a card front: pinyin for Han characters, the Revised Romanization for Hangul.

Pure functions; nothing here knows the database or the clock.
"""

import re

_HAN_RUN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003134f]+")
_HANGUL_RUN = re.compile(r"[가-힣]+")

_INITIALS = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_FINALS = ["", *"ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"]
_VOWELS = (
    "a ae ya yae eo e yeo ye o wa wae oe yo u wo we wi yu eu ui i".split(),
    "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ",
)
_INITIAL_ROMAN = dict(
    zip(
        _INITIALS,
        "g kk n d tt r m b pp s ss  j jj ch k t p h".split(" "),
        strict=True,
    )
)
_FINAL_ROMAN = {"ㄱ": "k", "ㄴ": "n", "ㄷ": "t", "ㄹ": "l", "ㅁ": "m", "ㅂ": "p", "ㅇ": "ng"}

# A compound final: the part that stays, the part that moves to a following vowel.
_COMPOUND = {
    "ㄳ": ("ㄱ", "ㅅ"),
    "ㄵ": ("ㄴ", "ㅈ"),
    "ㄶ": ("ㄴ", "ㅎ"),
    "ㄺ": ("ㄹ", "ㄱ"),
    "ㄻ": ("ㄹ", "ㅁ"),
    "ㄼ": ("ㄹ", "ㅂ"),
    "ㄽ": ("ㄹ", "ㅅ"),
    "ㄾ": ("ㄹ", "ㅌ"),
    "ㄿ": ("ㄹ", "ㅍ"),
    "ㅀ": ("ㄹ", "ㅎ"),
    "ㅄ": ("ㅂ", "ㅅ"),
}
# What a final sounds like before a consonant or at the end.
_SOUNDS = {
    **dict.fromkeys("ㄱㄲㅋㄳㄺ", "ㄱ"),
    **dict.fromkeys("ㄷㅅㅆㅈㅊㅌㅎ", "ㄷ"),
    **dict.fromkeys("ㅂㅍㅄㄿㄼㄽㄾㅀ", "ㅂ"),
    "ㄴ": "ㄴ",
    "ㄵ": "ㄴ",
    "ㄶ": "ㄴ",
    "ㄹ": "ㄹ",
    "ㅁ": "ㅁ",
    "ㄻ": "ㅁ",
    "ㅇ": "ㅇ",
}
_SOUNDS.update({"ㄼ": "ㄹ", "ㄽ": "ㄹ", "ㄾ": "ㄹ", "ㅀ": "ㄹ"})
_NASAL = {"ㄱ": "ㅇ", "ㄷ": "ㄴ", "ㅂ": "ㅁ"}
_ASPIRATED = {"ㄱ": "ㅋ", "ㄷ": "ㅌ", "ㅈ": "ㅊ"}
# What a stop becomes when ㅎ follows; every other one gives ㅌ.
_HEARD_WITH_H = {"ㄱ": "ㅋ", "ㄲ": "ㅋ", "ㅋ": "ㅋ", "ㅂ": "ㅍ", "ㅍ": "ㅍ", "ㅈ": "ㅊ", "ㅊ": "ㅊ"}
_I = "ㅣ"


class _Syllable:
    def __init__(self, char: str) -> None:
        code = ord(char) - 0xAC00
        self.initial = _INITIALS[code // 588]
        self.vowel = _VOWELS[1][code % 588 // 28]
        self.final = _FINALS[code % 28]


def _join(a: _Syllable, b: _Syllable) -> None:
    """Change the final of `a` and the initial of `b` the way they are said together."""
    if not a.final:
        return
    keep, move = _COMPOUND.get(a.final, ("", a.final))
    if b.initial == "ㅎ" and move in "ㄱㄲㅋㄷㅅㅆㅈㅊㅌㅂㅍ":
        # Stop + ㅎ: one aspirated sound (잡혀 japyeo, 닫히다 dachida).
        if b.vowel == _I and move in "ㄷㅌ":
            b.initial = "ㅊ"
        else:
            b.initial = _HEARD_WITH_H.get(move, "ㅌ")
        a.final = keep
        return
    if move == "ㅎ":
        # ㅎ in a final: aspirates ㄱ ㄷ ㅈ, is silent before a vowel, otherwise drops.
        a.final = keep
        if b.initial == "ㅇ":
            # ㅎ is silent and what is left of the final moves over (싫어 sireo).
            b.initial = keep or "ㅇ"
            a.final = ""
            return
        if b.initial in _ASPIRATED:
            b.initial = _ASPIRATED[b.initial]
        elif b.initial == "ㄴ" and not keep:
            # ㅎ before ㄴ is said as ㄴ (좋네 jonne).
            a.final = "ㄴ"
        if not a.final:
            return
    elif b.initial == "ㅇ" and a.final != "ㅇ":
        # The final moves over to the empty initial (같이 → 가치).
        a.final = keep
        if b.vowel == _I and move in "ㄷㅌ":
            move = "ㅈ" if move == "ㄷ" else "ㅊ"
        b.initial = move
        return
    a.final = _SOUNDS.get(a.final, a.final)
    if b.initial == "ㄹ":
        if a.final in "ㄴㄹ":
            a.final = "ㄹ"
        elif a.final in "ㅁㅇ":
            b.initial = "ㄴ"
        else:
            b.initial = "ㄴ"
            a.final = _NASAL[a.final]
    elif b.initial in "ㄴㅁ":
        if a.final in _NASAL:
            a.final = _NASAL[a.final]
        elif a.final == "ㄹ" and b.initial == "ㄴ":
            b.initial = "ㄹ"


def _romanize_run(run: str) -> str:
    syllables = [_Syllable(c) for c in run]
    for a, b in zip(syllables, syllables[1:], strict=False):
        _join(a, b)
    out: list[str] = []
    previous_final = ""
    for s in syllables:
        initial = "l" if s.initial == "ㄹ" and previous_final == "ㄹ" else _INITIAL_ROMAN[s.initial]
        final = _SOUNDS.get(s.final, s.final)
        out.append(initial + _VOWELS[0][_VOWELS[1].index(s.vowel)] + _FINAL_ROMAN.get(final, ""))
        previous_final = final
    return "".join(out)


def romanize(text: str) -> str:
    """The Revised Romanization of the Hangul in `text`; words are kept apart by a space.

    Sounds that need a dictionary (like the ㄴ added in 학여울) are not handled.
    """
    return " ".join(_romanize_run(run) for run in _HANGUL_RUN.findall(text))


def pinyin(text: str) -> str:
    """Pinyin with tone marks for the Han characters in `text`, other characters left out."""
    from pypinyin import Style
    from pypinyin import pinyin as to_pinyin

    runs = _HAN_RUN.findall(text)
    return " ".join(
        p[0] for run in runs for p in to_pinyin(run, style=Style.TONE, errors=lambda _: [])
    )


def make_reading(kind: str | None, front: str) -> str:
    """The automatic reading of `front` for a subject's setting ('pinyin', 'romaja' or none)."""
    if kind == "pinyin":
        made = pinyin(front)
    elif kind == "romaja":
        made = romanize(front)
    else:
        return ""
    return _fit(made)


def _fit(reading: str, limit: int = 200) -> str:
    """Cut at a word boundary when possible so the reading stays editable."""
    if len(reading) <= limit:
        return reading
    cut = reading[:limit]
    head, space, _ = cut.rpartition(" ")
    return head if space and head else cut
