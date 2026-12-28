import pytest

from app.auth import service
from app.auth.reset_password import main
from app.auth.session import COOKIE_NAME


def feed(monkeypatch, *answers):
    it = iter(answers)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(it))


def run(app, db, fixed_clock, name, monkeypatch, *answers):
    feed(monkeypatch, *answers)
    return main([name], clock=fixed_clock, db=db)


def login(client, name, password):
    return client.post("/login", data={"name": name, "password": password}, follow_redirects=False)


def test_resets_password(app, client, db, fixed_clock, monkeypatch):
    service.create_user(db, fixed_clock, "가온", "password1")
    assert run(app, db, fixed_clock, "가온", monkeypatch, "newpass12", "newpass12") == 0
    assert COOKIE_NAME not in login(client, "가온", "password1").cookies
    assert COOKIE_NAME in login(client, "가온", "newpass12").cookies


def test_unlocks_locked_user(app, client, db, fixed_clock, monkeypatch):
    service.create_user(db, fixed_clock, "가온", "password1")
    for _ in range(service.MAX_FAILED_LOGINS):
        login(client, "가온", "wrong-pass")
    assert service.is_locked(db, fixed_clock, "가온")
    assert run(app, db, fixed_clock, "가온", monkeypatch, "newpass12", "newpass12") == 0
    assert not service.is_locked(db, fixed_clock, "가온")
    assert COOKIE_NAME in login(client, "가온", "newpass12").cookies


def test_old_cookie_invalidated(app, db, fixed_clock, login_as, monkeypatch):
    c = login_as("가온")
    assert c.get("/", follow_redirects=False).status_code == 200
    assert run(app, db, fixed_clock, "가온", monkeypatch, "newpass12", "newpass12") == 0
    assert c.get("/", follow_redirects=False).status_code == 303


def test_unknown_name(app, db, fixed_clock, monkeypatch, capsys):
    assert run(app, db, fixed_clock, "나래", monkeypatch) != 0
    assert "나래" in capsys.readouterr().err


@pytest.mark.parametrize("answers", [("newpass12", "different1"), ("short", "short")])
def test_invalid_input_changes_nothing(app, client, db, fixed_clock, monkeypatch, capsys, answers):
    service.create_user(db, fixed_clock, "가온", "password1")
    assert run(app, db, fixed_clock, "가온", monkeypatch, *answers) != 0
    assert capsys.readouterr().err
    assert COOKIE_NAME in login(client, "가온", "password1").cookies


def test_no_password_argument(db, fixed_clock):
    with pytest.raises(SystemExit) as exc:
        main(["가온", "newpass12"], clock=fixed_clock, db=db)
    assert exc.value.code == 2
    with pytest.raises(SystemExit):
        main(["가온", "--password", "newpass12"], clock=fixed_clock, db=db)
