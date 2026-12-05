"""Expected-vs-actual report (xlsx + csv) for a batch run: one row per email, deviations flagged with a cause."""
import csv
from pathlib import Path

from backend.orchestrator import load_test_cases

COLUMNS = ("test_id", "scenario", "status", "expected_department", "actual_department", "department_ok",
           "expected_priority", "actual_priority", "priority_ok", "expected_action", "actual_action", "action_ok",
           "mailbox", "confidence", "tools_called", "deviation", "failure_category")


def _category(row: dict) -> str:
    if row["status"] in {"crashed", "failed"}:
        return "crash"
    bad = [name for name, ok in (("department", row["department_ok"]), ("priority", row["priority_ok"]),
                                 ("action", row["action_ok"])) if ok is False]
    return "+".join(bad) if bad else ""


def build_rows(results: list[dict]) -> list[dict]:
    expected = {c["id"]: c.get("expected") or {} for c in load_test_cases()}
    rows = []
    for r in results:
        exp, ev = expected.get(r["test_id"], {}), r.get("evaluation") or {}
        decision = r.get("decision") or {}
        row = {
            "test_id": r["test_id"], "scenario": r.get("scenario"), "status": r["status"],
            "expected_department": exp.get("department"), "actual_department": decision.get("department"),
            "department_ok": ev.get("department_correct"),
            "expected_priority": exp.get("priority"), "actual_priority": decision.get("priority"),
            "priority_ok": ev.get("priority_correct"),
            "expected_action": exp.get("action"), "actual_action": decision.get("action"),
            "action_ok": ev.get("action_correct"),
            "mailbox": (ev.get("routing") or {}).get("mailbox"), "confidence": decision.get("confidence"),
            "tools_called": ", ".join(t["tool"] for t in r.get("tool_calls", [])),
        }
        row["failure_category"] = _category(row)
        row["deviation"] = r.get("error") or "; ".join(
            f"{n}: expected {row['expected_' + n]} got {row['actual_' + n]}"
            for n in ("department", "priority", "action") if row[f"{n}_ok"] is False)
        rows.append(row)
    return rows


def write_report(results: list[dict], base: Path) -> tuple[Path, Path]:
    rows = build_rows(results)
    csv_path, xlsx_path = base.with_suffix(".csv"), base.with_suffix(".xlsx")
    with csv_path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "All"
    dev = wb.create_sheet("Deviations")
    for sheet in (ws, dev):
        sheet.append(list(COLUMNS))
    for row in rows:
        values = [row[c] for c in COLUMNS]
        ws.append(values)
        if row["failure_category"]:
            dev.append(values)
    summary = wb.create_sheet("Summary")
    summary.append(["metric", "ok", "total"])
    for name in ("department", "priority", "action"):
        judged = [r for r in rows if r[f"{name}_ok"] is not None]
        summary.append([name, sum(1 for r in judged if r[f"{name}_ok"]), len(judged)])
    for cat in sorted({r["failure_category"] for r in rows if r["failure_category"]}):
        summary.append([f"deviation: {cat}", sum(1 for r in rows if r["failure_category"] == cat), len(rows)])
    wb.save(xlsx_path)
    return xlsx_path, csv_path
