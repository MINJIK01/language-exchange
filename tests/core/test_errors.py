from app.core import errors


def test_unknown_path_uses_user_language(login_as):
    zh = login_as("가온", lang="zh")
    r = zh.get("/no-such-page", headers={"Accept-Language": "ko"})
    assert r.status_code == 404
    assert "找不到这个页面" in r.text


def test_anonymous_follows_accept_language(client):
    r = client.get("/no-such-page", headers={"Accept-Language": "zh"})
    assert r.status_code == 404
    assert "找不到这个页面" in r.text
    r = client.get("/no-such-page", headers={"Accept-Language": "ko"})
    assert "페이지를 찾을 수 없어요" in r.text


def test_broken_cookie_still_404(client):
    client.cookies.set("session", "garbage.value")
    r = client.get("/no-such-page", headers={"Accept-Language": "ko"})
    assert r.status_code == 404
    assert "페이지를 찾을 수 없어요" in r.text


def test_db_error_still_404(login_as, monkeypatch):
    zh = login_as("가온", lang="zh")

    def boom(request):
        raise RuntimeError("db down")

    monkeypatch.setattr(errors, "_lookup_user_lang", boom)
    r = zh.get("/no-such-page", headers={"Accept-Language": "ko"})
    assert r.status_code == 404
    assert "페이지를 찾을 수 없어요" in r.text
