"""SQLite persistence for runs, tool calls, agent outputs and actions."""
import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

RUNTIME_DIR = Path(__file__).resolve().parents[1] / "runtime"

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    dedup_key TEXT NOT NULL UNIQUE,
    test_id TEXT,
    mode TEXT NOT NULL,
    llm_kind TEXT,
    status TEXT NOT NULL,
    prompt_version TEXT,
    policy_version TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    latency_ms REAL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    estimated_cost TEXT,
    decision_json TEXT,
    action_json TEXT,
    routing_json TEXT,
    observability_json TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS tool_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    arguments_json TEXT,
    result_json TEXT,
    attempts INTEGER,
    duration_ms REAL
);
CREATE TABLE IF NOT EXISTS agent_outputs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    output_json TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    latency_ms REAL
);
CREATE TABLE IF NOT EXISTS actions (
    idempotency_key TEXT PRIMARY KEY,
    run_id TEXT,
    action_type TEXT NOT NULL,
    payload_json TEXT,
    status TEXT NOT NULL,
    label TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS queue_items (
    message_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    test_id TEXT,
    mailbox TEXT NOT NULL,
    state TEXT NOT NULL,
    proposed_department TEXT,
    reasons_json TEXT,
    confidence REAL,
    outbox_id TEXT,
    routing_json TEXT,
    history_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Storage:
    def __init__(self, db_path: Path | str):
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            self._ensure_columns(conn, "runs", {
                "routing_json": "TEXT",
                "observability_json": "TEXT",
            })
            self._ensure_columns(conn, "queue_items", {"routing_json": "TEXT"})

    @staticmethod
    def _ensure_columns(conn, table: str, columns: dict[str, str]) -> None:
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, declaration in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def claim_run(self, dedup_key: str, test_id: str, mode: str, llm_kind: str, prompt_version: str, policy_version: str):
        """Atomically claim a message. Returns (run_id, None) or (None, existing_row)."""
        run_id = uuid.uuid4().hex
        with self._connect() as conn:
            try:
                conn.execute(
                    "INSERT INTO runs (run_id, dedup_key, test_id, mode, llm_kind, status, prompt_version,"
                    " policy_version, started_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (run_id, dedup_key, test_id, mode, llm_kind, "in_progress", prompt_version, policy_version, _now()),
                )
                return run_id, None
            except sqlite3.IntegrityError:
                row = conn.execute("SELECT * FROM runs WHERE dedup_key=?", (dedup_key,)).fetchone()
                return None, dict(row)

    def delete_failed_run(self, run_id: str):
        with self._connect() as conn:
            conn.execute("DELETE FROM runs WHERE run_id=? AND status='failed'", (run_id,))

    def get_run_by_key(self, dedup_key: str):
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE dedup_key=?", (dedup_key,)).fetchone()
            return dict(row) if row else None

    def finish_run(self, run_id: str, status: str, *, latency_ms=None, input_tokens=None, output_tokens=None,
                   estimated_cost=None, decision=None, action=None, routing=None, observability=None, error=None):
        with self._connect() as conn:
            conn.execute(
                "UPDATE runs SET status=?, finished_at=?, latency_ms=?, input_tokens=?, output_tokens=?,"
                " estimated_cost=?, decision_json=?, action_json=?, routing_json=?, observability_json=?, error=?"
                " WHERE run_id=?",
                (
                    status, _now(), latency_ms, input_tokens, output_tokens, estimated_cost,
                    json.dumps(decision) if decision is not None else None,
                    json.dumps(action) if action is not None else None,
                    json.dumps(routing) if routing is not None else None,
                    json.dumps(observability) if observability is not None else None,
                    error, run_id,
                ),
            )

    def add_tool_calls(self, run_id: str, records: list[dict]):
        with self._connect() as conn:
            conn.executemany(
                "INSERT INTO tool_calls (run_id, tool_name, arguments_json, result_json, attempts, duration_ms)"
                " VALUES (?,?,?,?,?,?)",
                [
                    (run_id, r["tool_name"], json.dumps(r["arguments"]), json.dumps(r["result"]),
                     r["attempts"], r["duration_ms"])
                    for r in records
                ],
            )

    def add_agent_output(self, run_id: str, agent_name: str, output: dict, input_tokens, output_tokens, latency_ms):
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO agent_outputs (run_id, agent_name, output_json, input_tokens, output_tokens, latency_ms)"
                " VALUES (?,?,?,?,?,?)",
                (run_id, agent_name, json.dumps(output), input_tokens, output_tokens, latency_ms),
            )

    def record_action(self, idempotency_key: str, run_id: str, action_type: str, payload: dict,
                      status: str, label: str):
        """Insert once per key. Returns (row, created)."""
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO actions (idempotency_key, run_id, action_type, payload_json, status, label,"
                " created_at) VALUES (?,?,?,?,?,?,?)",
                (idempotency_key, run_id, action_type, json.dumps(payload), status, label, _now()),
            )
            row = conn.execute("SELECT * FROM actions WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            return dict(row), cursor.rowcount == 1

    def get_action(self, idempotency_key: str):
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM actions WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            return dict(row) if row else None

    def update_action_status(self, idempotency_key: str, status: str):
        with self._connect() as conn:
            conn.execute("UPDATE actions SET status=? WHERE idempotency_key=?", (status, idempotency_key))

    def count_actions(self, action_type: str | None = None) -> int:
        with self._connect() as conn:
            if action_type:
                return conn.execute("SELECT COUNT(*) FROM actions WHERE action_type=?", (action_type,)).fetchone()[0]
            return conn.execute("SELECT COUNT(*) FROM actions").fetchone()[0]

    def list_actions(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM actions ORDER BY created_at").fetchall()
        return [dict(r) for r in rows]

    def upsert_queue_item(self, message_id: str, run_id: str, test_id: str | None, mailbox: str, state: str,
                          proposed_department: str | None, reasons: list[str], confidence: float | None,
                          outbox_id: str | None, event: str, routing: dict | None = None):
        now = _now()
        history = [{"at": now, "event": event, "mailbox": mailbox, "state": state}]
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO queue_items (message_id, run_id, test_id, mailbox, state, proposed_department,"
                " reasons_json, confidence, outbox_id, routing_json, history_json, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (message_id, run_id, test_id, mailbox, state, proposed_department, json.dumps(reasons), confidence,
                 outbox_id, json.dumps(routing) if routing is not None else None, json.dumps(history), now, now),
            )

    def update_queue_item(self, message_id: str, event: str, **fields):
        """Change mailbox/state/proposed_department/outbox_id and append the event to the item history."""
        allowed = {"mailbox", "state", "proposed_department", "outbox_id"}
        if set(fields) - allowed:
            raise ValueError(f"Unsupported queue fields: {sorted(set(fields) - allowed)}")
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM queue_items WHERE message_id=?", (message_id,)).fetchone()
            if row is None:
                raise KeyError(message_id)
            merged = {**dict(row), **fields}
            history = json.loads(row["history_json"])
            history.append({"at": _now(), "event": event, "mailbox": merged["mailbox"], "state": merged["state"]})
            conn.execute(
                "UPDATE queue_items SET mailbox=?, state=?, proposed_department=?, outbox_id=?, history_json=?,"
                " updated_at=? WHERE message_id=?",
                (merged["mailbox"], merged["state"], merged["proposed_department"], merged["outbox_id"],
                 json.dumps(history), _now(), message_id),
            )

    @staticmethod
    def _queue_row(row) -> dict:
        item = dict(row)
        item["reasons"] = json.loads(item.pop("reasons_json") or "[]")
        item["routing"] = json.loads(item.pop("routing_json") or "null")
        item["history"] = json.loads(item.pop("history_json"))
        return item

    def get_queue_item(self, message_id: str):
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM queue_items WHERE message_id=?", (message_id,)).fetchone()
        return self._queue_row(row) if row else None

    def list_queue_items(self, mailbox: str | None = None) -> list[dict]:
        with self._connect() as conn:
            if mailbox:
                rows = conn.execute("SELECT * FROM queue_items WHERE mailbox=? ORDER BY created_at", (mailbox,))
            else:
                rows = conn.execute("SELECT * FROM queue_items ORDER BY created_at")
            return [self._queue_row(r) for r in rows.fetchall()]

    def case_updates(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM actions WHERE action_type='update_existing_case' AND status='executed'"
            ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    def get_run(self, run_id: str):
        with self._connect() as conn:
            run = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
            if not run:
                return None
            result = dict(run)
            result["decision"] = json.loads(result.pop("decision_json")) if result["decision_json"] else None
            result["action"] = json.loads(result.pop("action_json")) if result["action_json"] else None
            result["routing"] = json.loads(result.pop("routing_json") or "null")
            result["observability"] = json.loads(result.pop("observability_json") or "null")
            result["tool_calls"] = [
                {
                    "tool_name": r["tool_name"],
                    "arguments": json.loads(r["arguments_json"]),
                    "result": json.loads(r["result_json"]),
                    "attempts": r["attempts"],
                    "duration_ms": r["duration_ms"],
                }
                for r in conn.execute("SELECT * FROM tool_calls WHERE run_id=? ORDER BY id", (run_id,))
            ]
            result["agent_outputs"] = [
                {
                    "agent_name": r["agent_name"],
                    "output": json.loads(r["output_json"]),
                    "input_tokens": r["input_tokens"],
                    "output_tokens": r["output_tokens"],
                    "latency_ms": r["latency_ms"],
                }
                for r in conn.execute("SELECT * FROM agent_outputs WHERE run_id=? ORDER BY id", (run_id,))
            ]
            fallback = next((o for o in result["agent_outputs"] if o["agent_name"] == "backend_fallback"), None)
            result["decision_source"] = "backend_fallback" if fallback else "agent"
            result["fallback_reason"] = fallback["output"].get("reason") if fallback else None
            return result


def default_storage() -> Storage:
    return Storage(RUNTIME_DIR / "prototype_maf.db")
