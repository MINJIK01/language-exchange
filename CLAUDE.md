# language-exchange

아는 사람들끼리 무엇이든 서로 가르치고 배우며, 공부했는지 챙겨 주는 웹 앱입니다. FastAPI가 Jinja2 템플릿으로 화면을 그리고, DB는 운영에서 Turso(HTTP), 로컬·테스트에서 SQLite 파일입니다. 무엇을 만들지는 GitHub `goal` 이슈에 모두 적습니다.

## 테스트

무엇을 바꾸든 아래를 모두 실행합니다.

- `uv run pytest`
- `uv run ruff check . && uv run ruff format --check .`

## 구조

- 기능마다 `app/<기능>/` 폴더에 `routes.py`(요청·화면), `service.py`(규칙, DB 접근), `templates/<기능>/`을 둡니다. 라우터는 `app/main.py`의 `create_app`에서 등록합니다.
- 화면은 `app.core.templating.render(request, "<기능>/이름.html", context)`로 그리고, 템플릿은 `base.html`을 확장합니다. 설정은 `app.core.deps.get_settings`로 받습니다.
- 테스트는 `tests/` 아래에 `app/` 구조를 따라 둡니다. 픽스처는 `tests/conftest.py`(`app`, `client`, `settings`, `fixed_clock`, `db`)에 있습니다. `db`는 마이그레이션이 적용된 DB로, service 테스트용입니다.
- DB는 `app.core.deps.get_db`로 받고 `execute`·`batch`만 씁니다. 여러 문장이 함께 성공해야 하면 `batch`를 씁니다. 읽고 나서 쓰는 대화형 트랜잭션은 없습니다. 새로 넣은 행의 id가 필요하면 `INSERT … RETURNING id`를 씁니다.

## 지킬 것

- 현재 시각은 `app.core.deps.get_clock`(테스트에서는 `fixed_clock`)에서만 받습니다. `datetime.now()`나 `date.today()`를 직접 부르지 않습니다. 사용자의 "오늘"은 `app.core.clock.local_today(clock, 사용자 시간대)`로 구합니다.
- 마이그레이션은 `migrations/`에 새 번호 파일(`0001_users.sql` 형식)을 추가합니다. 가장 큰 번호의 다음 번호를 쓰고, 번호가 겹치면 안 됩니다(겹치거나 이름이 형식에 맞지 않으면 모든 DB 요청이 실패합니다). 파일 이름은 소문자·숫자·밑줄만 씁니다. 이미 있는 마이그레이션 파일은 고치지 않습니다. 테이블을 지우거나 다시 만들지 않습니다(DROP TABLE, 테이블 재생성 금지). 표·열·인덱스를 추가하는 것만 합니다. 실행기가 `DROP TABLE`과 `PRAGMA foreign_keys`가 든 파일을 거부합니다. 문장은 줄 끝의 `;`로 끝내고, 문자열이나 트리거 안에 `;`를 쓰지 않습니다. 줄 끝 `;` 뒤에 주석을 붙이지 않습니다.
- 화면 문구는 `app/core/i18n/ko.toml`, `zh.toml`(간체), `en.toml` 세 파일에 같은 키로 넣고, 템플릿에서는 `t("키")`로만 씁니다. 템플릿에 한국어·중국어·영어를 직접 쓰지 않습니다.
- 화면은 휴대폰 폭 360px에서 가로 스크롤이 없고, 넓은 화면에서는 가운데 640px 안에 둡니다. 누르는 곳은 높이 44px 이상, 글자와 배경의 대비는 4.5:1 이상입니다. 버튼은 보이는 높이 38px, 누르는 범위 44px 이상이며(추가는 오른쪽 아래 동그란 버튼(56px), 비어 있을 때의 글자 추가 버튼은 보이는 높이 30px), 이어진 버튼은 `.actions`로 묶습니다. 색은 `app/core/static/style.css`의 CSS 변수만 씁니다. 외부 주소의 스크립트·글꼴·아이콘은 쓰지 않고, 아이콘은 인라인 SVG로 넣습니다.
- 카드(`.card`, 모서리 14px, 간격 12px, 테두리·그림자 없음)와 묶음 제목·줄·맨 위 줄은 `app/core/templates/_cards.html` 매크로로 씁니다. 역할은 `배우기 · 학생`처럼 쓰고 함께 하기에서는 보이지 않습니다.
- 화면마다 본질 하나만 보입니다. 초록 바탕 버튼은 한 화면에 하나이고, 고치기 같은 관리 기능은 오른쪽 위 ⋯ 메뉴에, 남의 상황과 댓글은 접는 줄에 둡니다. 새 기능은 이 자리에 맞춰 넣고 본질 옆에 늘어놓지 않습니다.
- 다른 사용자의 데이터나 없는 데이터에 접근하는 요청은 404로 답합니다.
- 테스트, 문서, PR 글의 예시 이름은 지어낸 이름(예: "가온")을 씁니다. 주인이나 실제 사람의 이름, 이메일, 주소를 쓰지 않습니다. 이 저장소는 공개입니다.
- 테스트는 네트워크 없이 임시 SQLite로 돕니다. `.env`를 만들지 않고, 실제 Turso에 붙지 않습니다.
- 의존성은 `uv add`(개발용은 `uv add --dev`)로 추가하고 바뀐 `uv.lock`을 함께 커밋합니다.
