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
    a = create_user(db, fixed_clock, " 민지 ", PW)
    b = create_user(db, fixed_clock, "小明", PW)
    assert a["name"] == "민지"
    assert get_user(db, b["id"])["name"] == "小明"
    assert get_user_by_name(db, "민지")["id"] == a["id"]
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
