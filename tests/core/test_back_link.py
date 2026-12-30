import re

import pytest

from app.subjects import service
from tests.subjects.test_exposure import uid


def _up(text):
    return re.search(r"<a [^>]*data-nav-up[^>]*>", text)


def test_bottom_nav_screens_have_no_back_link(login_as):
    c = login_as("가온")
    for page in ("/", "/subjects", "/me"):
        assert _up(c.get(page).text) is None, page


@pytest.mark.parametrize(
    "path,up", [("", "/subjects"), ("/tasks/new", "/{sid}"), ("/manage", "/{sid}")]
)
def test_subject_screens_link_up(login_as, db, fixed_clock, path, up):
    c = login_as("가온")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    tag = _up(c.get(f"/subjects/{sid}{path}").text)
    assert tag is not None
    expected = "/subjects" + up.format(sid=sid) if up != "/subjects" else "/subjects"
    assert f'href="{expected}"' in tag.group(0)
    assert "aria-label=" in tag.group(0)
