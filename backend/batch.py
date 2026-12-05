"""Batch job: process the test emails with N workers into the UI database and write an expected-vs-actual report."""
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from backend.evaluator import evaluate_run
from backend.llm import FoundryClient
from backend.orchestrator import load_test_cases, process_email
from backend.report import write_report
from backend.safety import make_llm_safety_evaluator
from backend.storage import RUNTIME_DIR, default_storage

MAX_WORKERS = 6  # one shared model deployment: more workers only cause 429s and timeouts
JOBS: dict[str, dict] = {}
_lock = threading.Lock()


def start_batch(workers: int = 4, reset: bool = True, only: list[str] | None = None) -> dict:
    cases = [c for c in load_test_cases() if not only or c["id"] in only]
    job = {"id": uuid.uuid4().hex[:8], "status": "running", "total": len(cases), "done": 0, "failed": 0,
           "workers": min(max(1, workers), MAX_WORKERS), "started": time.time(), "results": [], "report": None}
    with _lock:
        JOBS[job["id"]] = job
    threading.Thread(target=_run, args=(job, cases, reset), daemon=True).start()
    return public(job)


def public(job: dict) -> dict:
    rows = [{k: r[k] for k in ("test_id", "status", "department", "priority", "action", "mailbox")}
            for r in job["results"]]
    return {**{k: job[k] for k in ("id", "status", "total", "done", "failed", "workers", "report")},
            "elapsed_s": round(time.time() - job["started"], 1), "rows": rows}


def _run(job: dict, cases: list[dict], reset: bool):
    try:
        if reset:
            (RUNTIME_DIR / "prototype_maf.db").unlink(missing_ok=True)
        storage, client = default_storage(), FoundryClient()
        safety = make_llm_safety_evaluator(client)

        def one(case):
            try:
                run = process_email(case, client, storage, safety_evaluator=safety)
                decision = run.get("decision") or {}
                row = {"test_id": case["id"], "status": run["status"], "department": decision.get("department"),
                       "priority": decision.get("priority"), "action": decision.get("action"),
                       "mailbox": (run.get("routing") or {}).get("mailbox"), "run": run}
                if case.get("expected"):
                    row["evaluation"] = evaluate_run(run, case)
            except Exception as error:  # noqa: BLE001 - one crash must not stop the batch
                row = {"test_id": case["id"], "status": "crashed", "department": None, "priority": None,
                       "action": None, "mailbox": None, "error": f"{type(error).__name__}: {str(error)[:200]}"}
            with _lock:
                job["results"].append(row)
                job["done"] += 1
                job["failed"] += row["status"] in {"crashed", "failed"}

        with ThreadPoolExecutor(max_workers=job["workers"]) as pool:
            list(pool.map(one, cases))
        results = [{"test_id": r["test_id"], "scenario": None, "status": r["status"], "error": r.get("error"),
                    "decision": r.get("run", {}).get("decision"), "tool_calls": [
                        {"tool": t["tool_name"]} for t in r.get("run", {}).get("tool_calls", [])],
                    "evaluation": {**r.get("evaluation", {}), "routing": r.get("run", {}).get("routing")}}
                   for r in job["results"]]
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = RUNTIME_DIR / "results"
        out.mkdir(parents=True, exist_ok=True)
        xlsx, csv_path = write_report(results, out / f"batch_{stamp}")
        job["report"] = {"xlsx": str(xlsx), "csv": str(csv_path)}
        job["status"] = "completed"
    except Exception as error:  # noqa: BLE001
        job["status"] = f"error: {type(error).__name__}: {str(error)[:200]}"
