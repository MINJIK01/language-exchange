from dataclasses import dataclass
from zoneinfo import ZoneInfo, available_timezones

from app.core.clock import Clock

# (IANA name, i18n key under me.timezone.city)
COMMON = (
    ("Asia/Seoul", "seoul"),
    ("Asia/Shanghai", "beijing_shanghai"),
    ("Asia/Tokyo", "tokyo"),
    ("Asia/Hong_Kong", "hong_kong"),
    ("Asia/Taipei", "taipei"),
    ("Asia/Singapore", "singapore"),
    ("Asia/Bangkok", "bangkok"),
    ("Asia/Ho_Chi_Minh", "hanoi"),
    ("Australia/Sydney", "sydney"),
    ("Europe/London", "london"),
    ("Europe/Paris", "paris"),
    ("America/New_York", "new_york"),
    ("America/Los_Angeles", "los_angeles"),
)

REGIONS = (
    "Africa",
    "America",
    "Antarctica",
    "Arctic",
    "Asia",
    "Atlantic",
    "Australia",
    "Europe",
    "Indian",
    "Pacific",
)


@dataclass(frozen=True)
class Option:
    value: str
    name: str  # shown as is, unless name_key is set
    name_key: str | None
    time: str
    selected: bool


@dataclass(frozen=True)
class Group:
    label: str  # shown as is, unless label_key is set
    label_key: str | None
    options: list[Option]


def _other_names() -> dict[str, list[str]]:
    common = {name for name, _ in COMMON}
    by_region: dict[str, list[str]] = {region: [] for region in REGIONS}
    for name in sorted(available_timezones()):
        region = name.split("/", 1)[0]
        if "/" in name and region in by_region and name not in common:
            by_region[region].append(name)
    return {region: names for region, names in by_region.items() if names}


def timezone_groups(clock: Clock, current: str) -> list[Group]:
    now = clock.now()

    def time_of(name: str) -> str:
        return now.astimezone(ZoneInfo(name)).strftime("%H:%M")

    others = _other_names()
    known = {name for name, _ in COMMON} | {n for names in others.values() for n in names}
    groups: list[Group] = []
    if current not in known:
        try:
            shown = time_of(current)
        except (ValueError, OSError, KeyError):
            shown = ""
        if shown:
            groups.append(Group(current, None, [Option(current, current, None, shown, True)]))
    groups.append(
        Group(
            "",
            "me.timezone.common",
            [Option(n, n, f"me.timezone.city.{k}", time_of(n), n == current) for n, k in COMMON],
        )
    )
    for region, names in others.items():
        options = [
            Option(n, n.split("/", 1)[1].replace("_", " "), None, time_of(n), n == current)
            for n in names
        ]
        groups.append(Group(region, None, options))
    return groups
