import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from app.subjects import members, service
from app.tasks.recurrence_dates import amount_for

ROOT = Path(__file__).resolve().parents[2]
JS = ROOT / "app/core/static/repeat_amount.js"


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    owner = login_as("가온")
    login_as("나래")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    # 2026-11-04 is a Wednesday; the target is 14 days later (15 dates from 11-04 to 11-18)
    db.execute(
        "INSERT INTO subject_goals (subject_id, text, target_date, total, unit, created_by,"
        " created_at) VALUES (?, '책', '2026-11-17', 90, '쪽', ?, ?)",
        (sid, uid(db, "가온"), fixed_clock.now().isoformat()),
    )
    return owner, sid


def _post(client, sid, **kw):
    data = {
        "title": "읽기",
        "repeat": "1",
        "weekdays": [str(d) for d in range(7)],
        "start_date": "2026-11-04",
        "per_amount": "9",
        "per_amount_initial": "9",
    }
    data.update(kw)
    return client.post(f"/subjects/{sid}/tasks/new", data=data, follow_redirects=False)


def _saved(db):
    return db.execute("SELECT * FROM task_recurrences ORDER BY id DESC").rows[0]


def test_form_fills_amount_and_hidden_initial(world):
    owner, sid = world
    page = owner.get(f"/subjects/{sid}/tasks/new").text
    # 90 pages over 14 days (11-04 to 11-17), every day: 7 each
    assert 'name="per_amount" value="7"' in page
    assert 'name="per_amount_initial" value="7"' in page
    assert 'data-remaining="90"' in page and 'data-target="2026-11-17"' in page
    assert "/static/repeat_amount.js" in page
    assert "한 번에 7쪽이에요" in page


def test_all_days_untouched_keeps_amount(world, db):
    owner, sid = world
    assert _post(owner, sid, per_amount="7", per_amount_initial="7").status_code == 303
    assert _saved(db)["per_amount"] == 7


def test_fewer_days_untouched_is_recalculated(world, db):
    owner, sid = world
    r = _post(owner, sid, weekdays=["0", "2", "4"], per_amount="7", per_amount_initial="7")
    assert r.status_code == 303
    # Mon, Wed, Fri between 11-04 and 11-17: 11-04, 06, 09, 11, 13, 16 = 6 dates -> 15 each
    assert _saved(db)["per_amount"] == 15


def test_person_edited_amount_is_kept(world, db):
    owner, sid = world
    _post(owner, sid, weekdays=["0", "2", "4"], per_amount="4", per_amount_initial="7")
    assert _saved(db)["per_amount"] == 4


def test_cleared_amount_stays_empty(world, db):
    owner, sid = world
    _post(owner, sid, weekdays=["0", "2", "4"], per_amount="", per_amount_initial="7")
    assert _saved(db)["per_amount"] is None


def test_end_before_target_uses_end(world, db):
    owner, sid = world
    _post(owner, sid, weekdays=["0", "2", "4"], end_date="2026-11-10", per_amount="7",
          per_amount_initial="7")  # fmt: skip
    # 11-04, 06, 09 = 3 dates -> 30 each
    assert _saved(db)["per_amount"] == 30


def test_end_after_target_uses_target(world, db):
    owner, sid = world
    _post(owner, sid, weekdays=["0", "2", "4"], end_date="2026-12-31", per_amount="7",
          per_amount_initial="7")  # fmt: skip
    assert _saved(db)["per_amount"] == 15


def test_error_page_keeps_recalculated_amount_untouched(world, db):
    owner, sid = world
    r = _post(
        owner, sid, title="", weekdays=["0", "2", "4"], per_amount="7", per_amount_initial="7"
    )
    assert r.status_code == 400
    assert 'name="per_amount" value="15"' in r.text
    assert 'name="per_amount_initial" value="15"' in r.text


def test_hint_text_is_joined_in_korean_and_spaced_in_english():
    ko = (ROOT / "app/core/i18n/ko.toml").read_text()
    en = (ROOT / "app/core/i18n/en.toml").read_text()
    assert "{amount}{unit}이에요" in ko
    assert "{amount} {unit} each time" in en


CASES = [
    (90, [0, 1, 2, 3, 4, 5, 6], "2026-11-04", None, "2026-11-17"),
    (90, [0, 2, 4], "2026-11-04", None, "2026-11-17"),
    (90, [0, 2, 4], "2026-11-04", "2026-11-10", "2026-11-17"),
    (90, [0, 2, 4], "2026-11-04", "2026-12-31", "2026-11-17"),
    (100, [5], "2026-11-04", None, "2026-11-30"),
    (7, [0, 1, 2, 3, 4, 5, 6], "2026-12-30", None, "2027-01-02"),
    (50, [3], "2026-11-04", "2026-11-04", "2026-11-17"),
]


def test_script_matches_server():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    code = (
        "const fs = require('fs'); global.window = {};"
        f"require('vm').runInThisContext(fs.readFileSync({json.dumps(str(JS))}, 'utf8'));"
        "const cases = JSON.parse(process.argv[1]);"
        "console.log(JSON.stringify(cases.map(c => window.repeatAmount(...c))));"
    )
    out = subprocess.run(
        [node, "-e", code, json.dumps(CASES)], capture_output=True, text=True, check=True
    )
    got = json.loads(out.stdout)
    want = [
        amount_for(
            n, set(days), date.fromisoformat(s), date.fromisoformat(e) if e else None,
            date.fromisoformat(t),
        )
        for n, days, s, e, t in CASES
    ]  # fmt: skip
    assert got == want
    assert want[1] == 15 and want[2] == 30


def test_script_is_served_and_local():
    text = JS.read_text()
    assert "http" not in text
