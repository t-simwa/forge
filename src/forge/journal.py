from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .core import ForgeError, canonical, now

SCHEMA_VERSION = 1
DEFAULT_LEASE_SECONDS = 300
PENDING_ATTEMPT_STATUSES = {"manual", "running", "not_run"}
FAILED_EVENT_TYPES = {"policy.denied", "policy.violation", "sandbox.violation"}
RECONCILABLE_STATUSES = {"uncertain", "failed"}


def db_path(project: dict[str, Any]) -> Path:
    configured = os.environ.get("FORGE_JOURNAL_PATH")
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute():
            path = Path(project["root"]) / path
        return path.resolve()
    return Path(project["root"]) / ".forge" / "journal.db"


def _connect(project: dict[str, Any]) -> sqlite3.Connection:
    path = db_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        conn = sqlite3.connect(str(path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA foreign_keys=ON")
        _init(conn)
        return conn
    except sqlite3.Error as exc:
        raise ForgeError(
            f"run journal is corrupt or unavailable: {exc}", "journal_corrupt"
        ) from exc


def _init(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS journal_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS activities (
            run_id TEXT NOT NULL,
            activity_key TEXT NOT NULL,
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            parent_key TEXT,
            attempt_id TEXT,
            step_id TEXT,
            idempotency_key TEXT NOT NULL,
            args_hash TEXT,
            result_hash TEXT,
            status TEXT NOT NULL,
            result_json TEXT,
            summary TEXT,
            metadata_json TEXT,
            owner TEXT,
            lease_expires_at TEXT,
            started_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            finished_at TEXT,
            error TEXT,
            PRIMARY KEY (run_id, activity_key)
        );
        CREATE TABLE IF NOT EXISTS journal_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT,
            activity_key TEXT,
            event TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            payload_json TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_activity_run ON activities (run_id, status);
        CREATE INDEX IF NOT EXISTS idx_event_run ON journal_events (run_id, id);
        """
    )
    row = conn.execute("SELECT value FROM journal_meta WHERE key = 'schema_version'").fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO journal_meta (key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
    elif int(row["value"]) > SCHEMA_VERSION:
        raise ForgeError(
            f"run journal schema {row['value']} is newer than supported {SCHEMA_VERSION}",
            "journal_schema",
        )


@contextlib.contextmanager
def _connection(project: dict[str, Any]) -> Iterator[sqlite3.Connection]:
    conn = _connect(project)
    try:
        yield conn
        conn.commit()
    except sqlite3.Error as exc:
        with contextlib.suppress(sqlite3.Error):
            conn.rollback()
        raise ForgeError(f"run journal error: {exc}", "journal_corrupt") from exc
    except Exception:
        with contextlib.suppress(sqlite3.Error):
            conn.rollback()
        raise
    finally:
        conn.close()


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _json_load(value: str | None) -> Any:
    if not value:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return None


def _row(record: sqlite3.Row | None) -> dict[str, Any] | None:
    if record is None:
        return None
    data = dict(record)
    data["result"] = _json_load(data.pop("result_json", None))
    data["metadata"] = _json_load(data.pop("metadata_json", None)) or {}
    return data


def _event(
    conn: sqlite3.Connection,
    run_id: str | None,
    activity_key: str | None,
    event: str,
    payload: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        "INSERT INTO journal_events (run_id, activity_key, event, timestamp, payload_json) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            run_id,
            activity_key,
            event,
            now(),
            _json_text(payload or {}) if payload else None,
        ),
    )


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _lease(seconds: int) -> str:
    return (datetime.now(UTC) + timedelta(seconds=max(1, int(seconds)))).isoformat(
        timespec="seconds"
    )


def _required_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ForgeError(f"journal {label} must be non-empty", "journal_activity")
    return value.strip()


def idempotency_key(
    run_id: str,
    activity_key: str,
    kind: str,
    args: Any = None,
    *,
    args_hash: str | None = None,
) -> str:
    digest_value = args_hash
    if digest_value is None:
        digest_value = hashlib.sha256(
            _json_text(args if args is not None else {}).encode()
        ).hexdigest()
    return hashlib.sha256(
        canonical(
            {
                "run_id": run_id,
                "activity_key": activity_key,
                "kind": kind,
                "args_hash": digest_value,
            }
        )
    ).hexdigest()


def start_activity(
    project: dict[str, Any],
    *,
    run_id: str,
    activity_key: str,
    kind: str,
    name: str,
    args: Any = None,
    args_hash: str | None = None,
    parent_key: str | None = None,
    attempt_id: str | None = None,
    step_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    owner: str | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    status: str = "running",
) -> dict[str, Any]:
    run_id = _required_text(run_id, "run_id")
    activity_key = _required_text(activity_key, "activity_key")
    kind = _required_text(kind, "kind")
    name = _required_text(name, "name")
    expected = idempotency_key(run_id, activity_key, kind, args, args_hash=args_hash)
    with _connection(project) as conn:
        existing = _row(
            conn.execute(
                "SELECT * FROM activities WHERE run_id = ? AND activity_key = ?",
                (run_id, activity_key),
            ).fetchone()
        )
        if existing is not None:
            if existing["idempotency_key"] != expected:
                raise ForgeError(
                    f"journal activity conflict: {activity_key} was started with different inputs",
                    "journal_conflict",
                )
            return {**existing, "existing": True}
        timestamp = now()
        conn.execute(
            """
            INSERT INTO activities (
                run_id, activity_key, kind, name, parent_key, attempt_id, step_id,
                idempotency_key, args_hash, status, metadata_json, owner,
                lease_expires_at, started_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                activity_key,
                kind,
                name,
                parent_key,
                attempt_id,
                step_id,
                expected,
                args_hash
                or hashlib.sha256(
                    _json_text(args if args is not None else {}).encode()
                ).hexdigest(),
                status,
                _json_text(metadata or {}),
                owner,
                _lease(lease_seconds) if status == "running" else None,
                timestamp,
                timestamp,
            ),
        )
        _event(
            conn,
            run_id,
            activity_key,
            "started",
            {"kind": kind, "name": name, "owner": owner},
        )
        return (
            _row(
                conn.execute(
                    "SELECT * FROM activities WHERE run_id = ? AND activity_key = ?",
                    (run_id, activity_key),
                ).fetchone()
            )
            or {}
        )


def heartbeat_activity(
    project: dict[str, Any],
    *,
    run_id: str,
    activity_key: str,
    owner: str | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> dict[str, Any] | None:
    with _connection(project) as conn:
        row = _row(
            conn.execute(
                "SELECT * FROM activities WHERE run_id = ? AND activity_key = ?",
                (run_id, activity_key),
            ).fetchone()
        )
        if row is None:
            return None
        if row["status"] != "running":
            return row
        if owner and row.get("owner") and row["owner"] != owner:
            raise ForgeError("journal activity is owned by another worker", "journal_busy")
        timestamp = now()
        conn.execute(
            "UPDATE activities SET updated_at = ?, lease_expires_at = ?, owner = ? "
            "WHERE run_id = ? AND activity_key = ?",
            (timestamp, _lease(lease_seconds), owner or row.get("owner"), run_id, activity_key),
        )
        return _row(
            conn.execute(
                "SELECT * FROM activities WHERE run_id = ? AND activity_key = ?",
                (run_id, activity_key),
            ).fetchone()
        )


def complete_activity(
    project: dict[str, Any],
    *,
    run_id: str,
    activity_key: str,
    result: Any = None,
    summary: str | None = None,
    result_hash: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    with _connection(project) as conn:
        row = _row(
            conn.execute(
                "SELECT * FROM activities WHERE run_id = ? AND activity_key = ?",
                (run_id, activity_key),
            ).fetchone()
        )
        if row is None:
            raise ForgeError(f"unknown journal activity: {activity_key}", "journal_missing")
        if row["status"] in ("completed", "skipped", "reconciled"):
            return {**row, "existing": True}
        result_json = (
            json.dumps(result, ensure_ascii=False, sort_keys=True, default=str)
            if result is not None
            else row.get("result_json")
        )
        computed_hash = (
            result_hash
            if result_hash is not None
            else (
                hashlib.sha256(result_json.encode("utf-8")).hexdigest()
                if isinstance(result_json, str)
                else None
            )
        )
        merged_metadata = {**(row.get("metadata") or {}), **(metadata or {})}
        timestamp = now()
        conn.execute(
            "UPDATE activities SET status = 'completed', result_json = ?, result_hash = ?, "
            "summary = COALESCE(?, summary), metadata_json = ?, finished_at = ?, updated_at = ?, "
            "lease_expires_at = NULL, error = NULL WHERE run_id = ? AND activity_key = ?",
            (
                result_json,
                computed_hash,
                summary,
                _json_text(merged_metadata),
                timestamp,
                timestamp,
                run_id,
                activity_key,
            ),
        )
        _event(
            conn,
            run_id,
            activity_key,
            "completed",
            {"result_hash": computed_hash, "summary": summary},
        )
        return (
            _row(
                conn.execute(
                    "SELECT * FROM activities WHERE run_id = ? AND activity_key = ?",
                    (run_id, activity_key),
                ).fetchone()
            )
            or {}
        )


def fail_activity(
    project: dict[str, Any],
    *,
    run_id: str,
    activity_key: str,
    error: str,
    status: str = "failed",
    summary: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if status not in {"failed", "uncertain", "abandoned"}:
        raise ForgeError("journal failure status is invalid", "journal_activity")
    with _connection(project) as conn:
        row = _row(
            conn.execute(
                "SELECT * FROM activities WHERE run_id = ? AND activity_key = ?",
                (run_id, activity_key),
            ).fetchone()
        )
        if row is None:
            raise ForgeError(f"unknown journal activity: {activity_key}", "journal_missing")
        if row["status"] == "completed":
            return {**row, "existing": True}
        merged_metadata = {**(row.get("metadata") or {}), **(metadata or {})}
        timestamp = now()
        conn.execute(
            "UPDATE activities SET status = ?, summary = COALESCE(?, summary), error = ?, "
            "metadata_json = ?, finished_at = ?, updated_at = ?, lease_expires_at = NULL "
            "WHERE run_id = ? AND activity_key = ?",
            (
                status,
                summary,
                str(error)[:2000],
                _json_text(merged_metadata),
                timestamp,
                timestamp,
                run_id,
                activity_key,
            ),
        )
        _event(
            conn,
            run_id,
            activity_key,
            status,
            {"error": str(error)[:1000], "summary": summary},
        )
        return (
            _row(
                conn.execute(
                    "SELECT * FROM activities WHERE run_id = ? AND activity_key = ?",
                    (run_id, activity_key),
                ).fetchone()
            )
            or {}
        )


def reopen_activity(
    project: dict[str, Any],
    *,
    run_id: str,
    activity_key: str,
    reason: str = "awaiting human input",
) -> dict[str, Any]:
    with _connection(project) as conn:
        row = _row(
            conn.execute(
                "SELECT * FROM activities WHERE run_id = ? AND activity_key = ?",
                (run_id, activity_key),
            ).fetchone()
        )
        if row is None:
            raise ForgeError(f"unknown journal activity: {activity_key}", "journal_missing")
        timestamp = now()
        conn.execute(
            "UPDATE activities SET status = 'failed', error = ?, summary = ?, "
            "result_json = NULL, result_hash = NULL, finished_at = NULL, lease_expires_at = NULL, "
            "updated_at = ? WHERE run_id = ? AND activity_key = ?",
            (reason[:2000], reason[:500], timestamp, run_id, activity_key),
        )
        _event(conn, run_id, activity_key, "reopened", {"reason": reason[:500]})
        return (
            _row(
                conn.execute(
                    "SELECT * FROM activities WHERE run_id = ? AND activity_key = ?",
                    (run_id, activity_key),
                ).fetchone()
            )
            or {}
        )


def get_activity(
    project: dict[str, Any], *, run_id: str, activity_key: str
) -> dict[str, Any] | None:
    with _connection(project) as conn:
        return _row(
            conn.execute(
                "SELECT * FROM activities WHERE run_id = ? AND activity_key = ?",
                (run_id, activity_key),
            ).fetchone()
        )


def recover_stale(
    project: dict[str, Any],
    *,
    run_id: str | None = None,
    force: bool = False,
    now_value: datetime | None = None,
) -> dict[str, Any]:
    moment = now_value or datetime.now(UTC)
    recovered: list[dict[str, Any]] = []
    with _connection(project) as conn:
        query = "SELECT * FROM activities WHERE status = 'running'"
        params: list[Any] = []
        if run_id:
            query += " AND run_id = ?"
            params.append(run_id)
        rows = [_row(row) for row in conn.execute(query, params).fetchall()]
        for row in rows:
            if row is None:
                continue
            lease = _parse_time(row.get("lease_expires_at"))
            if not force and lease is not None and lease > moment:
                continue
            timestamp = now()
            conn.execute(
                "UPDATE activities SET status = 'uncertain', error = ?, finished_at = ?, "
                "updated_at = ?, lease_expires_at = NULL WHERE run_id = ? AND activity_key = ?",
                (
                    "process interrupted or lease expired; side effect outcome unknown",
                    timestamp,
                    timestamp,
                    row["run_id"],
                    row["activity_key"],
                ),
            )
            _event(
                conn,
                row["run_id"],
                row["activity_key"],
                "uncertain",
                {
                    "previous_lease": row.get("lease_expires_at"),
                    "forced": bool(force),
                    "kind": row.get("kind"),
                    "name": row.get("name"),
                },
            )
            updated = _row(
                conn.execute(
                    "SELECT * FROM activities WHERE run_id = ? AND activity_key = ?",
                    (row["run_id"], row["activity_key"]),
                ).fetchone()
            )
            if updated is not None:
                recovered.append(updated)
    return {"ok": True, "recovered": recovered, "count": len(recovered)}


def run_activity(
    project: dict[str, Any],
    *,
    run_id: str,
    activity_key: str,
    kind: str,
    name: str,
    action: Callable[[], Any],
    args: Any = None,
    args_hash: str | None = None,
    idempotent: bool = False,
    reconcile: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    owner: str | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    attempt_id: str | None = None,
    step_id: str | None = None,
    parent_key: str | None = None,
    metadata: dict[str, Any] | None = None,
    summary: str | None = None,
) -> dict[str, Any]:
    run_id = _required_text(run_id, "run_id")
    activity_key = _required_text(activity_key, "activity_key")
    kind = _required_text(kind, "kind")
    name = _required_text(name, "name")
    expected_key = idempotency_key(run_id, activity_key, kind, args, args_hash=args_hash)
    digest_value = (
        args_hash
        or hashlib.sha256(_json_text(args if args is not None else {}).encode()).hexdigest()
    )
    existing = get_activity(project, run_id=run_id, activity_key=activity_key)
    retry = False
    if existing is not None:
        if existing["idempotency_key"] != expected_key:
            raise ForgeError(
                f"journal activity conflict: {activity_key} was started with different inputs",
                "journal_conflict",
            )
        status_value = existing["status"]
        if status_value in ("completed", "skipped", "reconciled"):
            return {
                "ok": True,
                "replayed": True,
                "activity": existing,
                "value": existing.get("result"),
            }
        if status_value == "running":
            lease = _parse_time(existing.get("lease_expires_at"))
            if lease is None or lease > datetime.now(UTC):
                raise ForgeError(
                    f"journal activity is already running: {activity_key}", "journal_busy"
                )
            existing = fail_activity(
                project,
                run_id=run_id,
                activity_key=activity_key,
                error="lease expired before recovery",
                status="uncertain",
            )
            status_value = "uncertain"
        if status_value in RECONCILABLE_STATUSES:
            if reconcile is not None:
                outcome = reconcile(existing)
                if not isinstance(outcome, dict):
                    raise ForgeError(
                        "journal reconcile callback must return an object",
                        "journal_reconcile",
                    )
                verdict = outcome.get("status")
                if verdict == "completed":
                    completed = complete_activity(
                        project,
                        run_id=run_id,
                        activity_key=activity_key,
                        result=outcome.get("result"),
                        summary=str(outcome.get("summary") or "reconciled"),
                        metadata={"reconciled": True, **dict(outcome.get("metadata") or {})},
                    )
                    return {
                        "ok": True,
                        "replayed": True,
                        "activity": completed,
                        "value": completed.get("result"),
                    }
                if verdict == "failed":
                    fail_activity(
                        project,
                        run_id=run_id,
                        activity_key=activity_key,
                        error=str(outcome.get("reason") or "activity reconciliation failed"),
                        status="failed",
                    )
                    raise ForgeError(
                        str(outcome.get("reason") or "activity reconciliation failed"),
                        "journal_reconcile",
                    )
                if verdict == "blocked":
                    raise ForgeError(
                        str(outcome.get("reason") or "activity needs manual reconciliation"),
                        "journal_reconcile",
                    )
                if verdict != "retry":
                    raise ForgeError(
                        f"journal reconcile returned unknown status: {verdict}",
                        "journal_reconcile",
                    )
            elif not idempotent:
                raise ForgeError(
                    f"journal activity {activity_key} has an uncertain or failed side effect; "
                    "reconciliation is required before retry",
                    "journal_reconcile",
                )
            retry = True
    with _connection(project) as conn:
        timestamp = now()
        if existing is not None and retry:
            retry_metadata = {
                **(existing.get("metadata") or {}),
                "retries": int((existing.get("metadata") or {}).get("retries", 0)) + 1,
            }
            conn.execute(
                "UPDATE activities SET status = 'running', owner = ?, lease_expires_at = ?, "
                "updated_at = ?, started_at = ?, finished_at = NULL, error = NULL, "
                "result_json = NULL, result_hash = NULL, metadata_json = ? "
                "WHERE run_id = ? AND activity_key = ?",
                (
                    owner,
                    _lease(lease_seconds),
                    timestamp,
                    timestamp,
                    _json_text(retry_metadata),
                    run_id,
                    activity_key,
                ),
            )
            _event(
                conn,
                run_id,
                activity_key,
                "retried",
                {"owner": owner, "previous_status": existing.get("status")},
            )
        elif existing is None:
            conn.execute(
                """
                INSERT INTO activities (
                    run_id, activity_key, kind, name, parent_key, attempt_id, step_id,
                    idempotency_key, args_hash, status, metadata_json, owner,
                    lease_expires_at, started_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'running', ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    activity_key,
                    kind,
                    name,
                    parent_key,
                    attempt_id,
                    step_id,
                    expected_key,
                    digest_value,
                    _json_text(metadata or {}),
                    owner,
                    _lease(lease_seconds),
                    timestamp,
                    timestamp,
                ),
            )
            _event(
                conn,
                run_id,
                activity_key,
                "started",
                {"kind": kind, "name": name, "owner": owner},
            )
    try:
        value = action()
    except Exception as exc:
        failure_status = "failed" if idempotent else "uncertain"
        fail_activity(
            project,
            run_id=run_id,
            activity_key=activity_key,
            error=f"{type(exc).__name__}: {exc}",
            status=failure_status,
        )
        raise
    completed = complete_activity(
        project,
        run_id=run_id,
        activity_key=activity_key,
        result=value,
        summary=summary,
        metadata=metadata,
    )
    return {"ok": True, "replayed": False, "activity": completed, "value": value}


def list_activities(
    project: dict[str, Any],
    *,
    run_id: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    query = "SELECT * FROM activities"
    clauses = []
    params: list[Any] = []
    if run_id:
        clauses.append("run_id = ?")
        params.append(run_id)
    if status:
        clauses.append("status = ?")
        params.append(status)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY started_at, run_id, activity_key"
    with _connection(project) as conn:
        return [
            row
            for row in (_row(record) for record in conn.execute(query, params).fetchall())
            if row
        ]


def events(
    project: dict[str, Any], *, run_id: str | None = None, limit: int | None = None
) -> list[dict[str, Any]]:
    query = "SELECT * FROM journal_events"
    params: list[Any] = []
    if run_id:
        query += " WHERE run_id = ?"
        params.append(run_id)
    query += " ORDER BY id"
    if limit:
        query += " LIMIT ?"
        params.append(int(limit))
    with _connection(project) as conn:
        rows = []
        for record in conn.execute(query, params).fetchall():
            data = dict(record)
            data["payload"] = _json_load(data.pop("payload_json", None)) or {}
            rows.append(data)
        return rows


def status(project: dict[str, Any], *, run_id: str | None = None) -> dict[str, Any]:
    rows = list_activities(project, run_id=run_id)
    counts: dict[str, int] = {}
    kinds: dict[str, int] = {}
    runs: dict[str, dict[str, Any]] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
        kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
        entry = runs.setdefault(
            row["run_id"],
            {"run_id": row["run_id"], "activities": 0, "statuses": {}, "kinds": {}},
        )
        entry["activities"] += 1
        entry["statuses"][row["status"]] = entry["statuses"].get(row["status"], 0) + 1
        entry["kinds"][row["kind"]] = entry["kinds"].get(row["kind"], 0) + 1
    path = db_path(project)
    return {
        "ok": True,
        "path": str(path),
        "exists": path.is_file(),
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "activities": len(rows),
        "statuses": counts,
        "kinds": kinds,
        "runs": sorted(runs.values(), key=lambda row: row["run_id"]),
        "running": counts.get("running", 0),
        "uncertain": counts.get("uncertain", 0),
        "failed": counts.get("failed", 0),
        "completed": counts.get("completed", 0),
        "bytes": path.stat().st_size if path.is_file() else 0,
    }


def verify_journal(project: dict[str, Any]) -> dict[str, Any]:
    path = db_path(project)
    result: dict[str, Any] = {
        "ok": True,
        "path": str(path),
        "exists": path.is_file(),
        "schema_version": SCHEMA_VERSION,
        "integrity": "ok",
        "errors": [],
        "warnings": [],
        "activities": 0,
        "events": 0,
    }
    if not path.is_file():
        return {**result, "warnings": ["run journal has not been created"]}
    try:
        conn = _connect(project)
        try:
            integrity = [row[0] for row in conn.execute("PRAGMA integrity_check").fetchall()]
            result["integrity"] = ", ".join(str(row) for row in integrity)
            if result["integrity"] != "ok":
                result["ok"] = False
                result["errors"].append(f"integrity_check: {result['integrity']}")
            activities = conn.execute("SELECT * FROM activities").fetchall()
            result["activities"] = len(activities)
            result["events"] = conn.execute("SELECT COUNT(*) FROM journal_events").fetchone()[0]
            seen: set[tuple[str, str]] = set()
            for record in activities:
                row = _row(record)
                if row is None:
                    continue
                key = (row["run_id"], row["activity_key"])
                if key in seen:
                    result["ok"] = False
                    result["errors"].append(f"duplicate activity: {key}")
                seen.add(key)
                expected = idempotency_key(
                    row["run_id"], row["activity_key"], row["kind"], args_hash=row.get("args_hash")
                )
                if expected != row.get("idempotency_key"):
                    result["ok"] = False
                    result["errors"].append(f"idempotency key mismatch: {key}")
                if row["status"] == "completed" and row.get("result_hash"):
                    result_json = json.dumps(
                        row.get("result"), ensure_ascii=False, sort_keys=True, default=str
                    )
                    if (
                        hashlib.sha256(result_json.encode("utf-8")).hexdigest()
                        != row["result_hash"]
                    ):
                        result["warnings"].append(f"result hash differs: {key}")
        finally:
            conn.close()
    except (sqlite3.Error, ForgeError) as exc:
        result["ok"] = False
        result["integrity"] = "error"
        result["errors"].append(str(exc))
    return result


def resume_context(project: dict[str, Any], run_id: str) -> dict[str, Any]:
    rows = list_activities(project, run_id=run_id)
    completed = [row for row in rows if row["status"] in ("completed", "skipped", "reconciled")]
    uncertain = [row for row in rows if row["status"] == "uncertain"]
    failed = [row for row in rows if row["status"] == "failed"]
    running = [row for row in rows if row["status"] == "running"]
    return {
        "ok": True,
        "run_id": run_id,
        "completed": completed,
        "uncertain": uncertain,
        "failed": failed,
        "running": running,
        "counts": {
            "completed": len(completed),
            "uncertain": len(uncertain),
            "failed": len(failed),
            "running": len(running),
        },
    }


def replay_prompt(context: dict[str, Any]) -> str:
    lines = ["", "", "## Durable resume context", ""]
    lines.append(
        "This run resumed after an interruption. The Forge journal has the durable activity history below."
    )
    prompt_kinds = {"tool", "model", "side_effect"}
    completed = [row for row in (context.get("completed") or []) if row.get("kind") in prompt_kinds]
    uncertain = [row for row in (context.get("uncertain") or []) if row.get("kind") in prompt_kinds]
    failed = [row for row in (context.get("failed") or []) if row.get("kind") in prompt_kinds]
    if completed:
        lines.append("")
        lines.append(
            "Completed activities (do not repeat their side effects; reuse their results):"
        )
        for row in completed[-30:]:
            detail = row.get("summary") or row.get("result_hash") or ""
            lines.append(
                f"- [{row.get('kind')}] {row.get('activity_key')} ({row.get('name')}): {detail}"
            )
    if uncertain:
        lines.append("")
        lines.append(
            "Uncertain interrupted activities (verify whether the effect happened before retrying; never blindly repeat them):"
        )
        for row in uncertain[-30:]:
            lines.append(
                f"- [{row.get('kind')}] {row.get('activity_key')} ({row.get('name')}): {row.get('error') or 'outcome unknown'}"
            )
    if failed:
        lines.append("")
        lines.append("Previously failed activities:")
        for row in failed[-10:]:
            lines.append(
                f"- [{row.get('kind')}] {row.get('activity_key')} ({row.get('name')}): {row.get('error') or 'failed'}"
            )
    lines.extend(
        [
            "",
            "Continue the original prompt from the last durable point. Do not duplicate completed side effects.",
            "If an uncertain activity cannot be verified as safe, stop and report what must be reconciled.",
        ]
    )
    return "\n".join(lines)


def summary(project: dict[str, Any], *, run_id: str | None = None) -> dict[str, Any]:
    data = status(project, run_id=run_id)
    return {
        "path": data["path"],
        "activities": data["activities"],
        "completed": data["completed"],
        "running": data["running"],
        "uncertain": data["uncertain"],
        "failed": data["failed"],
    }


def render(result: dict[str, Any], action: str) -> str:
    if action == "status":
        return (
            f"Run journal: {result.get('activities', 0)} activities "
            f"({result.get('completed', 0)} completed, {result.get('running', 0)} running, "
            f"{result.get('uncertain', 0)} uncertain, {result.get('failed', 0)} failed)\n"
            f"- path: {result.get('path')}"
        )
    if action == "inspect":
        lines = [f"Run journal activities: {len(result.get('activities') or [])}"]
        for row in result.get("activities") or []:
            lines.append(
                f"- {row.get('run_id')} {row.get('activity_key')} [{row.get('kind')}/{row.get('status')}] "
                f"{row.get('name')}"
            )
        return "\n".join(lines)
    if action == "verify":
        return (
            f"Run journal verify: {'passed' if result.get('ok') else 'failed'} "
            f"({result.get('activities', 0)} activities, {result.get('events', 0)} events)"
        )
    if action == "recover":
        return f"Run journal recover: {result.get('count', 0)} activities marked uncertain"
    return str(result)
