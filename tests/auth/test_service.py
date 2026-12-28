import unicodedata

import pytest

from app.auth.service import (
    DuplicateName,
    InvalidName,
    InvalidPassword,
    create_user,
    get_user,
    get_user_by_name,
    verify_password,
)

PW = "password1"


def test_tables_exist(db):
    names = {
        r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").rows
    }
    assert {"users", "login_attempts"} <= names


def test_nfd_and_nfc_names_are_duplicates(db, fixed_clock):
    nfc = unicodedata.normalize("NFC", "한글")
    nfd = unicodedata.normalize("NFD", "한글")
    assert nfc != nfd
    create_user(db, fixed_clock, nfd, PW)
    with pytest.raises(DuplicateName):
        create_user(db, fixed_clock, nfc, PW)


def test_case_only_difference_is_duplicate(db, fixed_clock):
    create_user(db, fixed_clock, "Amy", PW)
    with pytest.raises(DuplicateName):
        create_user(db, fixed_clock, "amy", PW)


@pytest.mark.parametrize("name", ["", "   ", "a" * 21])
def test_bad_names_rejected(db, fixed_clock, name):
    with pytest.raises(InvalidName):
        create_user(db, fixed_clock, name, PW)


def test_hangul_and_hanzi_names_stored(db, fixed_clock):
    a = create_user(db, fixed_clock, " 가온 ", PW)
    b = create_user(db, fixed_clock, "小明", PW)
    assert a["name"] == "가온"
    assert get_user(db, b["id"])["name"] == "小明"
    assert get_user_by_name(db, "가온")["id"] == a["id"]
    assert get_user_by_name(db, "없음") is None


def test_short_password_rejected(db, fixed_clock):
    with pytest.raises(InvalidPassword):
        create_user(db, fixed_clock, "Amy", "short12")
    assert get_user_by_name(db, "Amy") is None


def test_password_is_hashed_with_argon2id(db, fixed_clock):
    user = create_user(db, fixed_clock, "Amy", PW)
    assert user["password_hash"].startswith("$argon2id$")
    dump = str(db.execute("SELECT * FROM users").rows)
    assert PW not in dump
    assert verify_password(user["password_hash"], PW)
    assert not verify_password(user["password_hash"], "wrong-password")


# --- login attempt counting ---

from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from datetime import timedelta  # noqa: E402

from app.auth import service  # noqa: E402


def _locked_until(db, name):
    rows = db.execute(
        "SELECT failed_count, locked_until FROM login_attempts WHERE name_key = ?",
        (service.name_key(name),),
    ).rows
    return rows[0] if rows else None


@pytest.mark.parametrize("exists", [True, False])
def test_concurrent_logins_verify_at_most_five_times(db, fixed_clock, monkeypatch, exists):
    if exists:
        create_user(db, fixed_clock, "가온", PW)
    calls = []
    monkeypatch.setattr(service, "verify_password", lambda h, p: calls.append(1) or False)
    with ThreadPoolExecutor(30) as pool:
        results = list(
            pool.map(
                lambda _: service.authenticate(db, fixed_clock, "가온", "wrong-pass"), range(30)
            )
        )
    assert len(calls) <= service.MAX_FAILED_LOGINS
    assert all(user is None for user, _ in results)
    assert sum(1 for _, locked in results if not locked) <= 4


def test_fifth_failure_locks_and_blocks_correct_password(db, fixed_clock):
    create_user(db, fixed_clock, "가온", PW)
    results = [service.authenticate(db, fixed_clock, "가온", "wrong-pass") for _ in range(5)]
    assert results == [(None, False)] * 4 + [(None, True)]
    assert service.authenticate(db, fixed_clock, "가온", PW) == (None, True)


def test_lock_expires_and_count_restarts(db, fixed_clock):
    create_user(db, fixed_clock, "가온", PW)
    for _ in range(5):
        service.authenticate(db, fixed_clock, "가온", "wrong-pass")
    fixed_clock.advance(service.LOCK_DURATION + timedelta(seconds=1))
    assert service.authenticate(db, fixed_clock, "가온", "wrong-pass") == (None, False)
    assert _locked_until(db, "가온") == {"failed_count": 1, "locked_until": None}
    user, locked = service.authenticate(db, fixed_clock, "가온", PW)
    assert user is not None and not locked


def test_requests_while_locked_keep_locked_until(db, fixed_clock):
    create_user(db, fixed_clock, "가온", PW)
    for _ in range(5):
        service.authenticate(db, fixed_clock, "가온", "wrong-pass")
    before = _locked_until(db, "가온")["locked_until"]
    fixed_clock.advance(timedelta(minutes=5))
    assert service.authenticate(db, fixed_clock, "가온", "wrong-pass") == (None, True)
    assert _locked_until(db, "가온")["locked_until"] == before


def test_success_clears_attempts(db, fixed_clock):
    create_user(db, fixed_clock, "가온", PW)
    service.authenticate(db, fixed_clock, "가온", "wrong-pass")
    assert _locked_until(db, "가온") is not None
    user, locked = service.authenticate(db, fixed_clock, "가온", PW)
    assert user is not None and not locked
    assert _locked_until(db, "가온") is None


def test_crash_on_fifth_attempt_still_unlocks_after_lock_duration(db, fixed_clock, monkeypatch):
    create_user(db, fixed_clock, "가온", PW)
    for _ in range(4):
        service.authenticate(db, fixed_clock, "가온", "wrong-pass")

    def boom(*_):
        raise RuntimeError("interrupted")

    with monkeypatch.context() as m:
        m.setattr(service, "verify_password", boom)
        with pytest.raises(RuntimeError):
            service.authenticate(db, fixed_clock, "가온", "wrong-pass")
    assert _locked_until(db, "가온")["locked_until"] is not None
    assert service.authenticate(db, fixed_clock, "가온", PW) == (None, True)
    fixed_clock.advance(service.LOCK_DURATION + timedelta(seconds=1))
    user, locked = service.authenticate(db, fixed_clock, "가온", PW)
    assert user is not None and not locked


def test_stale_row_without_locked_until_becomes_timed_lock(db, fixed_clock):
    create_user(db, fixed_clock, "가온", PW)
    db.execute(
        "INSERT INTO login_attempts (name_key, failed_count, locked_until) VALUES (?, 8, NULL)",
        (service.name_key("가온"),),
    )
    assert service.authenticate(db, fixed_clock, "가온", PW) == (None, True)
    assert _locked_until(db, "가온")["locked_until"] is not None
    fixed_clock.advance(service.LOCK_DURATION + timedelta(seconds=1))
    user, locked = service.authenticate(db, fixed_clock, "가온", PW)
    assert user is not None and not locked


def test_correct_password_on_fifth_attempt_logs_in(db, fixed_clock):
    create_user(db, fixed_clock, "가온", PW)
    for _ in range(4):
        service.authenticate(db, fixed_clock, "가온", "wrong-pass")
    user, locked = service.authenticate(db, fixed_clock, "가온", PW)
    assert user is not None and not locked
    assert _locked_until(db, "가온") is None
