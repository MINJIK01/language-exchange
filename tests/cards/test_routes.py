from app.cards import service as cards
from app.subjects import members, service
from tests.cards.test_settings import uid


def setup(login_as, db, clock, enabled=True, kind="learn"):
    owner = login_as("가온")
    other = login_as("나래")
    o, n = uid(db, "가온"), uid(db, "나래")
    s = service.create_subject(db, clock, o, "중국어", kind, "helper", cards_enabled=enabled)
    members.add_member(db, clock, s["id"], n, "learner")
    return owner, other, s["id"], o, n


def test_off_subject_has_two_tabs_and_cards_are_404(login_as, db, fixed_clock):
    owner, _, sid, *_ = setup(login_as, db, fixed_clock, enabled=False)
    text = owner.get(f"/subjects/{sid}").text
    assert "tab=cards" not in text and "카드" not in text
    assert owner.get(f"/subjects/{sid}?tab=cards").text == text
    assert owner.get(f"/subjects/{sid}/cards/new").status_code == 404
    assert owner.get(f"/subjects/{sid}/cards/1").status_code == 404
    assert owner.post(f"/subjects/{sid}/cards/new", data={"front": "a"}).status_code == 404


def test_tab_count_and_empty_state(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    text = owner.get(f"/subjects/{sid}?tab=cards").text
    assert ">카드</a>" in text and "단어나 표현을 모아 보세요" in text
    assert 'class="fab"' not in text and "카드 추가" in text
    for i in range(7):
        cards.add_card(db, fixed_clock, sid, o, f"c{i}", "뜻")
    text = owner.get(f"/subjects/{sid}?tab=cards").text
    assert ">카드 7</a>" in text
    assert 'aria-label="카드 추가"' in text and "empty-card" not in text


def test_groups_order_and_rows(login_as, db, fixed_clock):
    owner, other, sid, o, n = setup(login_as, db, fixed_clock)
    cards.add_card(db, fixed_clock, sid, n, "舍不得")
    cards.add_card(db, fixed_clock, sid, o, "mine")
    cards.add_card(db, fixed_clock, sid, o, "old", "뜻 하나")
    cards.add_card(db, fixed_clock, sid, o, "new", "뜻 둘")
    text = owner.get(f"/subjects/{sid}?tab=cards").text
    order = [text.index(x) for x in ("설명해 줄 것", "설명 기다리는 것", ">카드<")]
    assert order == sorted(order)
    assert "나래 · " in text and "내가 부탁함 · " in text
    assert text.index(">new<") < text.index(">old<")
    assert 'lang="zh-Hans">舍不得' in text


def test_archived_has_tab_but_no_add(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    service.archive_subject(db, fixed_clock, sid)
    text = owner.get(f"/subjects/{sid}?tab=cards").text
    assert "tab=cards" in text and "카드 추가" not in text
    assert 'class="fab"' not in text and 'class="pill"' not in text
    cards.add_card(db, fixed_clock, sid, o, "x", "y")
    text = owner.get(f"/subjects/{sid}?tab=cards").text
    assert 'class="fab"' not in text
    assert owner.get(f"/subjects/{sid}/cards/new").status_code == 409


def test_list_query_count_is_flat(login_as, db, fixed_clock, app):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)

    def count():
        n = 0
        original = app.state.db.execute

        def counting(*a, **k):
            nonlocal n
            n += 1
            return original(*a, **k)

        app.state.db.execute = counting
        try:
            owner.get(f"/subjects/{sid}?tab=cards")
        finally:
            app.state.db.execute = original
        return n

    cards.add_card(db, fixed_clock, sid, o, "a", "b")
    cards.add_card(db, fixed_clock, sid, uid(db, "나래"), "z")
    few = count()
    for i in range(30):
        cards.add_card(
            db, fixed_clock, sid, o if i % 2 else uid(db, "나래"), f"c{i}", "" if i % 3 else "b"
        )
    assert count() == few


def test_paging(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    for i in range(51):
        cards.add_card(db, fixed_clock, sid, o, f"c{i:02d}", "b")
    first = owner.get(f"/subjects/{sid}?tab=cards").text
    assert "page=2" in first and "page=0" not in first and ">c00<" not in first
    second = owner.get(f"/subjects/{sid}?tab=cards&page=2").text
    assert ">c00<" in second and "tab=cards&page=1" in second


def test_add_flow_and_ask(login_as, db, fixed_clock):
    owner, other, sid, _, n = setup(login_as, db, fixed_clock)
    form = other.get(f"/subjects/{sid}/cards/new").text
    assert "autofocus" in form and "예문이나 메모도 넣기" in form
    assert "추가하고 하나 더" in form and "모르면 비워 두세요" in form
    r = other.post(f"/subjects/{sid}/cards/new", data={"front": "多谢"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/subjects/{sid}?tab=cards"
    card = db.execute("SELECT * FROM cards").rows[0]
    assert card["back"] == "" and card["created_by"] == n
    r = other.post(
        f"/subjects/{sid}/cards/new", data={"front": "舍不得", "more": "1"}, follow_redirects=False
    )
    assert r.status_code == 303 and "/cards/new?added=" in r.headers["location"]
    again = other.get(r.headers["location"]).text
    assert "추가했어요: 舍不得" in again and "autofocus" in again


def test_duplicate_front_keeps_input_and_links(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    cards.add_card(db, fixed_clock, sid, o, "舍不得", "아쉽다")
    cid = db.execute("SELECT id FROM cards").rows[0]["id"]
    text = owner.post(
        f"/subjects/{sid}/cards/new", data={"front": "舍不得", "back": "내가 쓴 뜻"}
    ).text
    assert "이미 있는 카드예요." in text
    assert f'href="/subjects/{sid}/cards/{cid}"' in text
    assert "내가 쓴 뜻" in text
    assert db.execute("SELECT COUNT(*) AS n FROM cards").rows[0]["n"] == 1


def test_invalid_front_is_400(login_as, db, fixed_clock):
    owner, _, sid, *_ = setup(login_as, db, fixed_clock)
    r = owner.post(f"/subjects/{sid}/cards/new", data={"front": "  ", "back": "x"})
    assert r.status_code == 400 and "앞면은" in r.text


def test_card_screen_escapes_and_keeps_breaks(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    cards.add_card(db, fixed_clock, sid, o, "<b>x</b>", "<b>뜻</b>\n둘째 줄", "舍不得你", "메모")
    cid = db.execute("SELECT id FROM cards").rows[0]["id"]
    text = owner.get(f"/subjects/{sid}/cards/{cid}").text
    assert "<b>x</b>" not in text and "&lt;b&gt;x&lt;/b&gt;" in text
    assert "&lt;b&gt;뜻&lt;/b&gt;\n둘째 줄" in text
    assert 'lang="ko"' in text and 'lang="zh-Hans">舍不得你' in text
    assert "가온님이 만들었어요 · 11월 3일" in text
    assert "설명 남기기" not in text


def test_long_front_is_smaller(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    cards.add_card(db, fixed_clock, sid, o, "a" * 40)
    cid = db.execute("SELECT id FROM cards").rows[0]["id"]
    assert "card-big-long" in owner.get(f"/subjects/{sid}/cards/{cid}").text


def test_fill_empty_card_and_race(login_as, db, fixed_clock):
    owner, other, sid, o, n = setup(login_as, db, fixed_clock)
    cards.add_card(db, fixed_clock, sid, n, "舍不得")
    cid = db.execute("SELECT id FROM cards").rows[0]["id"]
    page = owner.get(f"/subjects/{sid}/cards/{cid}").text
    assert "나래님이 설명을 부탁했어요" in page and "설명 남기기" in page
    assert "나래님이 설명을 부탁했어요" in other.get(f"/subjects/{sid}/cards/{cid}").text
    r = owner.post(f"/subjects/{sid}/cards/{cid}/fill", data={"back": "아쉽다", "memo": "m"})
    assert r.status_code == 200 and "설명을 남겼어요." in r.text
    done = owner.get(f"/subjects/{sid}/cards/{cid}").text
    assert "나래님이 물어보고 가온님이 설명했어요" in done
    late = other.post(f"/subjects/{sid}/cards/{cid}/fill", data={"back": "늦은 설명"})
    assert "그사이 다른 사람이 설명을 남겼어요." in late.text and "늦은 설명" in late.text
    row = db.execute("SELECT back, filled_by FROM cards").rows[0]
    assert (row["back"], row["filled_by"]) == ("아쉽다", o)
    empty = owner.post(f"/subjects/{sid}/cards/{cid}/fill", data={"back": " "})
    assert empty.status_code == 400


def test_empty_fill_is_400(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    cards.add_card(db, fixed_clock, sid, o, "x")
    cid = db.execute("SELECT id FROM cards").rows[0]["id"]
    r = owner.post(f"/subjects/{sid}/cards/{cid}/fill", data={"back": " "})
    assert r.status_code == 400 and "설명 남기기" in r.text


def test_left_member_and_other_subject_get_404(login_as, db, fixed_clock):
    owner, other, sid, o, n = setup(login_as, db, fixed_clock)
    cards.add_card(db, fixed_clock, sid, o, "x", "y")
    cid = db.execute("SELECT id FROM cards").rows[0]["id"]
    second = service.create_subject(
        db, fixed_clock, o, "다른", "learn", "helper", cards_enabled=True
    )
    assert owner.get(f"/subjects/{second['id']}/cards/{cid}").status_code == 404
    assert owner.get(f"/subjects/{sid}/cards/999").status_code == 404
    assert owner.get(f"/subjects/{sid}/cards/abc").status_code == 404
    members.remove_member(db, fixed_clock, sid, o, n)
    assert other.get(f"/subjects/{sid}/cards/{cid}").status_code == 404
    assert other.get(f"/subjects/{sid}/cards/new").status_code == 404


def test_asked_example_and_memo_survive_fill(login_as, db, fixed_clock):
    owner, other, sid, o, n = setup(login_as, db, fixed_clock)
    cards.add_card(db, fixed_clock, sid, n, "舍不得", "", example="我舍不得你", memo="메모예요")
    cid = db.execute("SELECT id FROM cards").rows[0]["id"]
    page = owner.get(f"/subjects/{sid}/cards/{cid}").text
    assert "我舍不得你" in page and "메모예요" in page
    assert "我舍不得你</textarea>" in page and "메모예요</textarea>" in page
    data = {"back": "아쉽다", "example": "我舍不得你", "memo": "메모예요"}
    owner.post(f"/subjects/{sid}/cards/{cid}/fill", data=data)
    row = db.execute("SELECT example, memo FROM cards").rows[0]
    assert (row["example"], row["memo"]) == ("我舍不得你", "메모예요")


def test_page_past_end_keeps_prev_link(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    cards.add_card(db, fixed_clock, sid, o, "a", "b")
    text = owner.get(f"/subjects/{sid}?tab=cards&page=9").text
    assert "tab=cards&page=8" in text
