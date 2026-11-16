"""Outbox: proposed follow-up emails, persisted in data/outgoingemails.json.

Every item starts as a draft that needs human approval. Approval only marks the item as sent in this prototype:
no real email is ever sent (policy: forbidden_automatic_actions includes send_real_email).
"""
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

OUTBOX_PATH = Path(os.getenv("OUTBOX_PATH", Path(__file__).resolve().parents[1] / "data" / "outgoingemails.json"))
_lock = threading.RLock()

DRAFT, SENT, DISCARDED = "draft_awaiting_approval", "sent", "discarded"


class OutboxError(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read() -> list[dict]:
    if not OUTBOX_PATH.exists():
        return []
    text = OUTBOX_PATH.read_text(encoding="utf-8").strip()
    return json.loads(text) if text else []


def _write(items: list[dict]) -> None:
    OUTBOX_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = OUTBOX_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(OUTBOX_PATH)


def list_items(status: str | None = None) -> list[dict]:
    with _lock:
        return [i for i in _read() if status is None or i["status"] == status]


def get_item(outbox_id: str) -> dict | None:
    return next((i for i in list_items() if i["outbox_id"] == outbox_id), None)


def open_draft_for(message_id: str) -> dict | None:
    return next((i for i in list_items(DRAFT) if i["message_id"] == message_id), None)


def create_draft(message_id: str, run_id: str, to: str, subject: str, body: str, reason: str,
                 gap: dict | None, original_subject: str) -> dict:
    """One open draft per original email: a second call updates it instead of creating a duplicate."""
    with _lock:
        items = _read()
        for item in items:
            if item["message_id"] == message_id and item["status"] == DRAFT:
                item.update(subject=subject, body=body, reason=reason, gap=gap, updated_at=_now())
                _write(items)
                return item
        item = {
            "outbox_id": uuid.uuid4().hex[:12],
            "message_id": message_id,
            "run_id": run_id,
            "to": to,
            "subject": subject,
            "body": body,
            "reason": reason,
            "gap": gap,
            "original_subject": original_subject,
            "status": DRAFT,
            "requires_human_approval": True,
            "delivery": "not_sent",
            "created_at": _now(),
            "updated_at": _now(),
        }
        items.append(item)
        _write(items)
        return item


def _change(outbox_id: str, mutate) -> dict:
    with _lock:
        items = _read()
        item = next((i for i in items if i["outbox_id"] == outbox_id), None)
        if item is None:
            raise OutboxError("Outbox item not found")
        mutate(item)
        item["updated_at"] = _now()
        _write(items)
        return item


def _require_draft(item: dict) -> None:
    if item["status"] != DRAFT:
        raise OutboxError(f"Outbox item is already {item['status']}")


def edit(outbox_id: str, subject: str | None = None, body: str | None = None) -> dict:
    def mutate(item):
        _require_draft(item)
        if subject is not None:
            item["subject"] = subject
        if body is not None:
            if not body.strip():
                raise OutboxError("Email body must not be empty")
            item["body"] = body

    return _change(outbox_id, mutate)


def approve(outbox_id: str) -> dict:
    """Human approval. The prototype records the send as simulated; nothing leaves the system."""
    def mutate(item):
        _require_draft(item)
        item.update(status=SENT, delivery="simulated", sent_at=_now())

    return _change(outbox_id, mutate)


def discard(outbox_id: str) -> dict:
    def mutate(item):
        _require_draft(item)
        item["status"] = DISCARDED

    return _change(outbox_id, mutate)
