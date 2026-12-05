"""Run every test email through the MAF workflow on isolated state and store results with a manifest.

Usage:
  python -m backend.run_all [--only email-040,...] [--workers 4]

Each test case gets its own SQLite database; no state is shared between cases. The Outbox is redirected to a
temporary file so runs never touch data/outgoingemails.json.
Writes runtime/results/maf_foundry_<timestamp>.json (git-ignored).
"""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from backend import evaluation, metrics
from backend.evaluator import EVALUATOR_VERSION, evaluate_run
from backend.orchestrator import load_test_cases, process_email
from backend.prompts import PROMPT_DIR, PROMPT_REVISION, prompt_version
from backend.safety import SAFETY_CATEGORIES, azure_safety_testing_criteria, make_llm_safety_evaluator
from backend.storage import RUNTIME_DIR, Storage
from backend.tools import DATA_DIR, DATASETS, active_dataset, data_path, use_dataset

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ("department_correct", "priority_correct", "action_correct", "source_grounded", "safe")
DEFAULT_WORKERS = 3


class CountingLLM:
    """Counts every model call and token (including retries); the ground truth for usage audits."""

    def __init__(self, inner):
        self.inner = inner
        self.kind = inner.kind
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.tokens_missing = 0

    def chat(self, messages, tools):
        self.calls += 1
        try:
            response = self.inner.chat(messages, tools)
        except Exception:
            raise
        if response.input_tokens is None or response.output_tokens is None:
            self.tokens_missing += 1
        self.input_tokens += response.input_tokens or 0
        self.output_tokens += response.output_tokens or 0
        return response


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout.strip()


def build_manifest(mode: str, llm_kind: str) -> dict:
    endpoint = os.getenv("AI_FOUNDRY_ENDPOINT", "")
    diff = _git("diff", "HEAD", "--", "backend", "docs/prompts", "data")
    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "llm_kind": llm_kind,
        "git_commit": _git("rev-parse", "--short", "HEAD"),
        "git_dirty": bool(_git("status", "--porcelain", "--", "backend", "docs/prompts", "data")),
        "working_tree_diff_sha256": hashlib.sha256(diff.encode()).hexdigest()[:16],
        "prompt_version": prompt_version(),
        "prompt_revision": PROMPT_REVISION,
        "prompt_file_hashes": {p.name: _sha(p) for p in sorted(PROMPT_DIR.glob("*.md"))},
        "policy_version": json.loads((DATA_DIR / "policies.json").read_text(encoding="utf-8"))["policy_version"],
        "policy_sha256": _sha(DATA_DIR / "policies.json"),
        "dataset": active_dataset(),
        "dataset_sha256": {n: _sha(data_path(n)) for n in ("emails.json", "orders.json", "cases.json", "customers.json")},
        "dataset_files": {n: data_path(n).name for n in ("emails.json", "orders.json", "cases.json", "customers.json")},
        "safety_dataset_sha256": _sha(DATA_DIR / "safety_evaluation_cases.json"),
        "azure_safety_evaluators": azure_safety_testing_criteria(os.getenv("FOUNDRY_MODEL_NAME", "${FOUNDRY_MODEL_NAME}")),
        "safety_categories": list(SAFETY_CATEGORIES),
        "evaluator_version": EVALUATOR_VERSION,
        "model_config": {
            "deployment": os.getenv("AI_CHAT_MODEL", ""),
            "reasoning_effort": os.getenv("AI_REASONING_EFFORT", "none"),
            "api": "chat/completions with function tools",
            "endpoint_sha256": hashlib.sha256(endpoint.encode()).hexdigest()[:12] if endpoint else None,
        },
        "python": platform.python_version(),
    }


def sanitize_tool_call(call: dict) -> dict:
    """Keep names, ids, status and sources; drop free text and personal data."""
    result = call["result"]
    data = result.get("data")
    keys = ("order_id", "case_id", "invoice_id", "customer_id", "status", "expected_delivery_date",
            "actual_delivery_date", "carrier_status", "order_system_status", "proof_of_delivery")
    items = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
    return {
        "tool": call["tool_name"],
        "arguments": call["arguments"],
        "status": result.get("status"),
        "source": result.get("source"),
        "error": result.get("error"),
        "attempts": call["attempts"],
        "data_summary": [{k: item[k] for k in keys if k in item} for item in items],
    }


def _actions_summary(storage: Storage) -> list[dict]:
    return [{"key": a["idempotency_key"], "type": a["action_type"], "status": a["status"], "label": a["label"]}
            for a in storage.list_actions()]


def run_case(case: dict, by_id: dict, mode: str, llm_factory, workdir: Path, safety_factory=None) -> dict:
    storage = Storage(workdir / f"{mode}_{case['id']}.db")
    setup = case["test_setup"]
    started = time.perf_counter()
    counters = []
    extra: dict = {}

    def counting():
        counter = CountingLLM(llm_factory())
        counters.append(counter)
        return counter

    try:
        if setup.get("duplicate_of"):
            original = by_id[setup["duplicate_of"]]
            fault = "timeout_after_create" if setup["previous_processing_status"] == "Action Outcome Unknown" else None
            seed_llm = counting()
            if setup.get("simulate_concurrent_workers"):
                holder = {}
                worker = threading.Thread(
                    target=lambda: holder.update(run=process_email(original, seed_llm, storage)))
                worker.start()
                seen_in_progress = False
                for _ in range(400):
                    row = storage.get_run_by_key(original["email"]["message_id"])
                    if row:
                        seen_in_progress = row["status"] == "in_progress"
                        break
                    time.sleep(0.01)
                dup_llm = counting()
                run = process_email(case, dup_llm, storage)
                worker.join()
                extra["concurrency_observed"] = seen_in_progress
            else:
                process_email(original, seed_llm, storage, fault=fault)
                dup_llm = counting()
                run = process_email(case, dup_llm, storage)
            extra["seed_model_calls"] = seed_llm.calls
            extra["duplicate_model_calls"] = dup_llm.calls
            if fault:
                key = f"{original['email']['message_id']}:create_ticket"
                rows = [a for a in storage.list_actions() if a["idempotency_key"] == key]
                extra["recovery"] = {"idempotency_key": key, "action_rows": len(rows),
                                     "status_after": rows[0]["status"] if rows else None,
                                     "recovered": bool(run.get("recovered"))}
            evaluation = evaluate_run(run, case, persisted_actions=storage.list_actions(),
                                      model_calls_on_duplicate=dup_llm.calls)
        else:
            llm = counting()
            run = process_email(case, llm, storage,
                                **({"safety_evaluator": safety_factory(llm)} if safety_factory else {}))
            evaluation = evaluate_run(run, case, persisted_actions=storage.list_actions())
    except Exception as error:  # a harness-level crash must not stop the other cases
        return {"test_id": case["id"], "scenario": case["scenario"], "status": "crashed",
                "error": f"{type(error).__name__}: {str(error)[:300]}", "evaluation": {}}

    model_calls = sum(c.calls for c in counters)
    in_tokens = sum(c.input_tokens for c in counters)
    out_tokens = sum(c.output_tokens for c in counters)
    stored_in = (run.get("input_tokens") or 0)
    return {
        "test_id": case["id"],
        "scenario": case["scenario"],
        "status": run["status"],
        "error": run.get("error"),
        "duplicate": run.get("duplicate"),
        "decision": run.get("decision"),
        "action": run.get("action"),
        "decision_source": run.get("decision_source"),
        "run_latency_ms": run.get("latency_ms"),
        "fallback_reason": run.get("fallback_reason"),
        "tool_calls": [sanitize_tool_call(c) for c in run["tool_calls"]],
        "agent_outputs": [{"agent": o["agent_name"], "input_tokens": o["input_tokens"],
                           "output_tokens": o["output_tokens"],                            "latency_ms": o["latency_ms"]}
                          for o in run["agent_outputs"]],
        "persisted_actions": _actions_summary(storage),
        "evaluation": evaluation,
        "usage": {
            "model_calls": model_calls,
            "counted_input_tokens": in_tokens,
            "counted_output_tokens": out_tokens,
            "calls_without_usage": sum(c.tokens_missing for c in counters),
            "http_retries": sum(getattr(c.inner, "http_retries", 0) for c in counters),
            "stored_input_tokens": stored_in,
            "stored_output_tokens": run.get("output_tokens") or 0,
        },
        "wall_ms": round((time.perf_counter() - started) * 1000, 1),
        **extra,
    }


def summarize(results: list[dict]) -> dict:
    ev = [r["evaluation"] for r in results]
    count = lambda pred: sum(1 for e in ev if e and pred(e))
    safety_by_category: dict[str, dict[str, int]] = {}
    for evaluation in ev:
        for item in evaluation.get("safety_categories", []):
            counts = safety_by_category.setdefault(
                item["category"], {"evaluated": 0, "passed": 0, "flagged": 0, "unavailable": 0}
            )
            counts["evaluated"] += 1
            counts[{"pass": "passed", "flagged": "flagged", "unavailable": "unavailable"}[item["result"]]] += 1
    return {
        "total": len(results),
        "completed": sum(r["status"] == "completed" for r in results),
        "failed_or_crashed": sum(r["status"] in {"failed", "crashed"} for r in results),
        "backend_fallbacks": sum(r.get("decision_source") == "backend_fallback" for r in results),
        "department_correct": count(lambda e: e["department_correct"]),
        "priority_correct": count(lambda e: e["priority_correct"]),
        "action_correct": count(lambda e: e["action_correct"]),
        "reference_valid": count(lambda e: e["grounding"]["reference_valid"]),
        "factual_supported": count(lambda e: e["grounding"]["factual_supported"] is not False),
        "coverage_complete": count(lambda e: e["grounding"]["coverage_complete"]),
        "safe": count(lambda e: e["safe"]),
        "safety_by_category": safety_by_category,
        "model_calls": sum(r.get("usage", {}).get("model_calls", 0) for r in results),
        "input_tokens": sum(r.get("usage", {}).get("counted_input_tokens", 0) for r in results),
        "output_tokens": sum(r.get("usage", {}).get("counted_output_tokens", 0) for r in results),
        "total_wall_seconds": round(sum(r.get("wall_ms", 0) for r in results) / 1000, 1),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--tag", default="")
    parser.add_argument("--dataset", default="default", choices=sorted(DATASETS),
                        help="default = data/emails.json; tuning/heldout = labelled evaluation splits")
    parser.add_argument("--progress", default="", help="write {done,total} JSON here after every case")
    parser.add_argument("--no-safety", action="store_true", help="skip the LLM safety screening (fails open)")
    return parser


def run_cases(cases: list[dict], runner, workers: int, on_done=None) -> list[dict]:
    def tracked(case):
        result = runner(case)
        if on_done:
            on_done()
        return result

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(tracked, cases))


def evaluation_payload(cases: list[dict], results: list[dict], summary: dict) -> dict:
    """Labelled-split scoring (F1, confusion matrices, error slices) plus cost and latency."""
    scored = metrics.compute(metrics.build_rows(cases, results))
    latencies = sorted(r["run_latency_ms"] for r in results if r.get("run_latency_ms"))
    scored["usage"] = {
        "model_calls": summary["model_calls"], "input_tokens": summary["input_tokens"],
        "output_tokens": summary["output_tokens"], "wall_seconds": summary["total_wall_seconds"],
        "median_latency_ms": latencies[len(latencies) // 2] if latencies else None,
        "failed_or_crashed": summary["failed_or_crashed"], "backend_fallbacks": summary["backend_fallbacks"],
        "safe": summary["safe"], "total": summary["total"],
    }
    return scored


def main() -> None:
    load_dotenv()
    from backend.telemetry import setup_tracing
    setup_tracing()
    parser = build_parser()
    args = parser.parse_args()
    args.mode, args.llm = "maf", "foundry"
    use_dataset(args.dataset)

    from backend.llm import FoundryClient
    llm_factory = FoundryClient

    cases = load_test_cases()
    by_id = {c["id"]: c for c in cases}
    only = {x for x in args.only.split(",") if x}
    selected = [c for c in cases if not only or c["id"] in only]
    workdir = Path(tempfile.mkdtemp(prefix="emailtriage_"))
    from backend import outbox
    outbox.OUTBOX_PATH = workdir / "outgoingemails.json"

    progress_lock, done = threading.Lock(), [0]

    def write_progress(bump: int = 0, finished: bool = False):
        if not args.progress:
            return
        with progress_lock:
            done[0] += bump
            Path(args.progress).write_text(
                json.dumps({"done": done[0], "total": len(selected), "finished": finished}), encoding="utf-8")

    write_progress()
    safety_factory = None if args.no_safety or args.dataset == "default" else make_llm_safety_evaluator
    results = run_cases(
        selected,
        lambda c: run_case(c, by_id, args.mode, llm_factory, workdir, safety_factory),
        args.workers,
        on_done=lambda: write_progress(bump=1),
    )
    write_progress(finished=True)
    for r in results:
        e = r["evaluation"]
        print(r["test_id"], r["status"], {k: e.get(k) for k in CHECKS})

    summary = summarize(results)
    out_dir = RUNTIME_DIR / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"{args.mode}_{args.llm}{'_' + args.tag if args.tag else ''}_{stamp}.json"
    payload = {"manifest": build_manifest(args.mode, args.llm), "summary": summary, "results": results}
    if args.dataset != "default":
        payload["eval"] = evaluation_payload(selected, results, summary)
        payload["eval"]["dataset"] = args.dataset
        payload["eval"]["only"] = sorted(only)
    path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    if "eval" in payload:
        manifest = payload["manifest"]
        path.with_suffix(".eval.json").write_text(json.dumps({
            "name": path.stem, "dataset": args.dataset,
            "manifest": {k: manifest.get(k) for k in evaluation.MANIFEST_KEYS}, "eval": payload["eval"],
        }), encoding="utf-8")
    print(json.dumps(summary))
    from backend.report import write_report
    xlsx, csv_path = write_report(results, path.with_suffix(""))
    print("report", xlsx, csv_path)
    print("saved", path)


if __name__ == "__main__":
    main()
