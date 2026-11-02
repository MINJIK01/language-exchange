"""Database access: a local SQLite file, or Turso over its HTTP API (no ``libsql`` package)."""

import base64
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx

from app.core.config import Settings, is_turso_url

Value = None | int | float | str | bytes

Statement = tuple[str, Sequence[Value]]


@dataclass(frozen=True)
class Result:
    rows: list[dict[str, Value]]
    rows_affected: int
    last_insert_id: int | None


class DatabaseError(Exception):
    """Any failure talking to the database, including SQL errors."""


class Database(Protocol):
    def execute(self, sql: str, params: Sequence[Value] = ()) -> Result: ...

    def batch(self, statements: Sequence[Statement]) -> list[Result]:
        """Run all statements in one transaction: all succeed or none are applied."""
        ...


def _is_insert(sql: str) -> bool:
    return sql.lstrip().upper().startswith(("INSERT", "REPLACE"))


class SqliteDatabase:
    def __init__(self, path: str | Path) -> None:
        self._path = str(path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, isolation_level=None)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @staticmethod
    def _run(conn: sqlite3.Connection, sql: str, params: Sequence[Value]) -> Result:
        cursor = conn.execute(sql, tuple(params))
        columns = [d[0] for d in cursor.description] if cursor.description else []
        rows = [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]
        # SELECT reports a rowcount of -1.
        rows_affected = max(cursor.rowcount, 0)
        last_insert_id = cursor.lastrowid if rows_affected > 0 and _is_insert(sql) else None
        return Result(rows=rows, rows_affected=rows_affected, last_insert_id=last_insert_id)

    def execute(self, sql: str, params: Sequence[Value] = ()) -> Result:
        try:
            conn = self._connect()
            try:
                return self._run(conn, sql, params)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            raise DatabaseError(str(exc)) from exc

    def batch(self, statements: Sequence[Statement]) -> list[Result]:
        try:
            conn = self._connect()
            try:
                conn.execute("BEGIN")
                try:
                    results = [self._run(conn, sql, params) for sql, params in statements]
                    conn.execute("COMMIT")
                except BaseException:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise
                return results
            finally:
                conn.close()
        except sqlite3.Error as exc:
            raise DatabaseError(str(exc)) from exc


def _encode_value(value: Value) -> dict[str, Any]:
    if value is None:
        return {"type": "null"}
    if isinstance(value, int):  # includes bool
        return {"type": "integer", "value": str(int(value))}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    if isinstance(value, bytes):
        return {"type": "blob", "base64": base64.b64encode(value).decode("ascii")}
    return {"type": "text", "value": value}


def _decode_value(value: dict[str, Any]) -> Value:
    kind = value["type"]
    if kind == "null":
        return None
    if kind == "integer":
        return int(value["value"])
    if kind == "float":
        return float(value["value"])
    if kind == "blob":
        raw = value["base64"]
        # Turso omits base64 padding.
        return base64.b64decode(raw + "=" * (-len(raw) % 4))
    return value["value"]


def _encode_stmt(sql: str, params: Sequence[Value]) -> dict[str, Any]:
    return {"sql": sql, "args": [_encode_value(p) for p in params]}


def _decode_result(sql: str, stmt_result: dict[str, Any]) -> Result:
    names = [col["name"] for col in stmt_result["cols"]]
    rows = [
        {name: _decode_value(cell) for name, cell in zip(names, row, strict=True)}
        for row in stmt_result["rows"]
    ]
    rows_affected = stmt_result.get("affected_row_count") or 0
    # Turso reports the connection's last_insert_rowid for every statement; only trust it
    # after an INSERT that added a row, matching SqliteDatabase.
    last = stmt_result.get("last_insert_rowid")
    last_insert_id = (
        int(last) if last is not None and rows_affected > 0 and _is_insert(sql) else None
    )
    return Result(rows=rows, rows_affected=rows_affected, last_insert_id=last_insert_id)


class TursoHttpDatabase:
    TIMEOUT_SECONDS = 10

    def __init__(self, url: str, auth_token: str, client: httpx.Client | None = None) -> None:
        if url.startswith("libsql://"):
            url = "https://" + url.removeprefix("libsql://")
        self._pipeline_url = url.rstrip("/") + "/v2/pipeline"
        self._auth_token = auth_token
        self._client = client or httpx.Client(timeout=self.TIMEOUT_SECONDS)

    def _pipeline(self, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Send one pipeline and return the results of ``requests`` (not the wrapping ones)."""
        # Foreign keys are per-connection; the pipeline gets a fresh stream, so switch them on.
        # A trailing close ends the stream.
        body = {
            "requests": [
                {"type": "execute", "stmt": _encode_stmt("PRAGMA foreign_keys = ON", ())},
                *requests,
                {"type": "close"},
            ]
        }
        try:
            response = self._client.post(
                self._pipeline_url,
                json=body,
                headers={"Authorization": f"Bearer {self._auth_token}"},
                timeout=self.TIMEOUT_SECONDS,
            )
        except httpx.HTTPError as exc:
            raise DatabaseError(f"Turso request failed: {exc}") from exc
        if response.status_code != 200:
            raise DatabaseError(f"Turso HTTP {response.status_code}: {response.text[:200]}")
        try:
            results = response.json()["results"]
        except (ValueError, KeyError) as exc:
            raise DatabaseError("Turso returned an unreadable response") from exc
        if len(results) != len(body["requests"]):
            raise DatabaseError("Turso returned an unexpected number of results")
        for result in results[:-1]:
            if result["type"] == "error":
                raise DatabaseError(result["error"]["message"])
        return results[1:-1]

    def execute(self, sql: str, params: Sequence[Value] = ()) -> Result:
        (result,) = self._pipeline([{"type": "execute", "stmt": _encode_stmt(sql, params)}])
        return _decode_result(sql, result["response"]["result"])

    def batch(self, statements: Sequence[Statement]) -> list[Result]:
        n = len(statements)
        steps: list[dict[str, Any]] = [{"stmt": _encode_stmt("BEGIN", ()), "condition": None}]
        for i, (sql, params) in enumerate(statements, start=1):
            steps.append(
                {"stmt": _encode_stmt(sql, params), "condition": {"type": "ok", "step": i - 1}}
            )
        steps.append({"stmt": _encode_stmt("COMMIT", ()), "condition": {"type": "ok", "step": n}})
        steps.append(
            {
                "stmt": _encode_stmt("ROLLBACK", ()),
                "condition": {"type": "not", "cond": {"type": "ok", "step": n + 1}},
            }
        )
        (result,) = self._pipeline([{"type": "batch", "batch": {"steps": steps}}])
        batch_result = result["response"]["result"]
        for error in batch_result["step_errors"]:
            if error is not None:
                raise DatabaseError(error["message"])
        step_results = batch_result["step_results"]
        if step_results[n + 1] is None:
            raise DatabaseError("Turso did not commit the batch")
        return [
            _decode_result(sql, r)
            for (sql, _), r in zip(statements, step_results[1 : n + 1], strict=True)
        ]


def open_database(settings: Settings, client: httpx.Client | None = None) -> Database:
    if is_turso_url(settings.database_url):
        if settings.turso_auth_token is None:
            raise DatabaseError("A Turso auth token is required for a Turso database URL")
        return TursoHttpDatabase(settings.database_url, settings.turso_auth_token, client=client)
    return SqliteDatabase(settings.database_url)
