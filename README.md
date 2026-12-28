# language-exchange

아는 사람들끼리 무엇이든 서로 가르치고 배우며, 공부했는지 챙겨 주는 웹 앱입니다. FastAPI와 Jinja2로 만들고, 운영 DB는 Turso, 로컬 DB는 SQLite 파일입니다.

웹사이트: https://language-exchange-eight.vercel.app (가입은 초대 링크로만 할 수 있습니다)

## 로컬 실행

```sh
cp .env.example .env
# .env의 값을 채웁니다 (SESSION_SECRET, INVITE_CODE는 필수)
uv run --env-file .env uvicorn app.asgi:app --reload
```

## 테스트

```sh
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

## 배포

Vercel에 올립니다. 프로젝트 환경 변수에 `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`, `SESSION_SECRET`, `INVITE_CODE` 네 개를 설정합니다.

Turso DB에 연결되는지는 아래로 확인합니다. 이 명령은 아직 적용되지 않은 마이그레이션도 대상 DB에 적용하므로, 운영 DB에 실행하면 스키마가 그곳에 만들어집니다.

```sh
uv run --env-file <환경 변수 파일> python -m app.core.dbcheck
```

## 개발

기능은 night-shift가 이 저장소의 `CLAUDE.md` 규칙을 읽고 PR로 하나씩 얹습니다. `.github/workflows/**`는 봇이 고칠 수 없는 보호 경로입니다.
