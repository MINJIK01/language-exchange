"""A fake of Turso's HTTP API (Hrana over HTTP, ``/v2/pipeline``) backed by a SQLite file.

Only the subset the app uses is implemented: ``execute``, ``batch`` and ``close`` requests,
and the ``ok``/``error``/``not``/``and``/``or`` batch conditions. Like the real server it keeps
going after a failed request, so atomic batches must be built with conditions.
"""

import base64
import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx


def _encode_value(value: Any) -> dict[str, Any]:
    if value is None:
        return {"type": "null"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    if isinstance(value, bytes):
        return {"type": "blob", "base64": base64.b64encode(value).decode("ascii")}
    return {"type": "text", "value": value}


def _decode_value(value: dict[str, Any]) -> Any:
    """Decode a request value as strictly as the real server (Hrana) does."""
    kind = value.get("type")
    if kind == "null":
        return None
    if kind == "integer":
        raw = value.get("value")
        if not isinstance(raw, str):
            raise ValueError("integer value must be a JSON string")
        return int(raw)
    if kind == "float":
        raw = value.get("value")
        if isinstance(raw, bool) or not isinstance(raw, int | float):
            raise ValueError("float value must be a JSON number")
        return float(raw)
    if kind == "blob":
        raw = value.get("base64")
        if not isinstance(raw, str):
            raise ValueError("blob must carry a base64 string")
        return base64.b64decode(raw + "=" * (-len(raw) % 4))
    if kind == "text":
        raw = value.get("value")
        if not isinstance(raw, str):
            raise ValueError("text value must be a string")
        return raw
    raise ValueError(f"unsupported value type: {kind!r}")


def _run_statement(conn: sqlite3.Connection, stmt: dict[str, Any]) -> dict[str, Any]:
    args = [_decode_value(a) for a in stmt.get("args", [])]
    cursor = conn.execute(stmt["sql"], args)
    columns = [d[0] for d in cursor.description] if cursor.description else []
    rows = [[_encode_value(v) for v in row] for row in cursor.fetchall()]
    # Like a real server: the connection's last_insert_rowid(), whatever the statement was.
    last_rowid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    return {
        "cols": [{"name": name, "decltype": None} for name in columns],
        "rows": rows,
        "affected_row_count": max(cursor.rowcount, 0),
        "last_insert_rowid": str(last_rowid),
    }


def _condition_holds(cond: dict[str, Any] | None, results: list, errors: list) -> bool:
    if cond is None:
        return True
    kind = cond["type"]
    if kind == "ok":
        step = cond["step"]
        return results[step] is not None and errors[step] is None
    if kind == "error":
        return errors[cond["step"]] is not None
    if kind == "not":
        return not _condition_holds(cond["cond"], results, errors)
    if kind == "and":
        return all(_condition_holds(c, results, errors) for c in cond["conds"])
    if kind == "or":
        return any(_condition_holds(c, results, errors) for c in cond["conds"])
    raise ValueError(f"unsupported condition: {kind}")


def _error(exc: Exception) -> dict[str, Any]:
    return {"message": str(exc), "code": getattr(exc, "sqlite_errorname", "SQLITE_ERROR")}


def _run_batch(conn: sqlite3.Connection, batch: dict[str, Any]) -> dict[str, Any]:
    steps = batch["steps"]
    results: list[dict[str, Any] | None] = [None] * len(steps)
    errors: list[dict[str, Any] | None] = [None] * len(steps)
    for i, step in enumerate(steps):
        if not _condition_holds(step.get("condition"), results, errors):
            continue
        try:
            results[i] = _run_statement(conn, step["stmt"])
        except sqlite3.Error as exc:
            errors[i] = _error(exc)
    return {"step_results": results, "step_errors": errors}


def _run_request(conn: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    kind = request["type"]
    if kind == "close":
        return {"type": "ok", "response": {"type": "close"}}
    try:
        if kind == "execute":
            result = _run_statement(conn, request["stmt"])
        elif kind == "batch":
            result = _run_batch(conn, request["batch"])
        else:
            raise ValueError(f"unsupported request: {kind}")
    except (sqlite3.Error, ValueError) as exc:
        return {"type": "error", "error": _error(exc)}
    return {"type": "ok", "response": {"type": kind, "result": result}}


def fake_turso_transport(db_path: Path, token: str = "test-token") -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("authorization") != f"Bearer {token}":
            return httpx.Response(401, text="unauthorized")
        if request.url.path != "/v2/pipeline":
            return httpx.Response(404, text="not found")
        body = json.loads(request.content)
        conn = sqlite3.connect(db_path, isolation_level=None)
        try:
            results = [_run_request(conn, r) for r in body["requests"]]
        finally:
            conn.close()
        return httpx.Response(200, json={"baton": None, "base_url": None, "results": results})

    return httpx.MockTransport(handler)
