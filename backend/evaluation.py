"""Start labelled-split evaluation runs (isolated subprocess) and read their saved scores.

Each run is `python -m backend.run_all --dataset <split>`; it never touches the UI database or outbox.
Scores live in small sidecar files (`*.eval.json`) next to the full result file so listing stays fast.
"""
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from backend.storage import RUNTIME_DIR

ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = RUNTIME_DIR / "results"
SPLITS = ("tuning", "heldout")
SIDECAR_GLOB = "*_eval-*.eval.json"
MANIFEST_KEYS = ("created_at", "prompt_version", "policy_version", "git_commit", "git_dirty", "model_config",
                 "dataset", "dataset_files", "dataset_sha256")
JOBS: dict[str, dict] = {}
_lock = threading.Lock()


class EvaluationBusy(Exception):
    pass


def start(split: str, workers: int = 4) -> dict:
    if split not in SPLITS:
        raise ValueError(f"split must be one of {SPLITS}")
    with _lock:
        if any(_refresh(j)["status"] == "running" for j in JOBS.values()):
            raise EvaluationBusy("An evaluation run is already in progress")
        job_id = uuid.uuid4().hex[:8]
        work = Path(tempfile.mkdtemp(prefix="evaljob_"))
        job = {"id": job_id, "split": split, "status": "running", "started": time.time(),
               "progress": work / "progress.json", "log": work / "run.log", "result": None, "error": None}
        log = open(job["log"], "w", encoding="utf-8")
        job["proc"] = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m", "backend.run_all", "--dataset", split, "--workers",
             str(max(1, min(workers, 6))), "--tag", f"eval-{split}", "--progress", str(job["progress"])],
            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        job["log_handle"] = log
        JOBS[job_id] = job
    return public(job)


def _refresh(job: dict) -> dict:
    if job["status"] != "running":
        return job
    code = job["proc"].poll()
    if code is None:
        return job
    job["log_handle"].close()
    text = job["log"].read_text(encoding="utf-8", errors="replace")
    saved = re.findall(r"^saved (.+)$", text, flags=re.MULTILINE)
    if code == 0 and saved:
        job["status"], job["result"] = "completed", Path(saved[-1].strip()).stem
    else:
        job["status"] = "failed"
        job["error"] = "\n".join(text.strip().splitlines()[-6:])[-600:]
    return job


def public(job: dict) -> dict:
    _refresh(job)
    progress = {"done": 0, "total": 0}
    try:
        progress = json.loads(job["progress"].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    return {"id": job["id"], "split": job["split"], "status": job["status"], "done": progress["done"],
            "total": progress["total"], "elapsed_s": round(time.time() - job["started"], 1),
            "result": job["result"], "error": job["error"]}


def job_status(job_id: str) -> dict | None:
    job = JOBS.get(job_id)
    return public(job) if job else None


def _load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def list_runs(split: str | None = None) -> list[dict]:
    """Newest first; headline numbers only."""
    runs = []
    for path in sorted(RESULTS_DIR.glob(SIDECAR_GLOB), reverse=True):
        data = _load(path)
        if not data or (split and data.get("dataset") != split) or data["eval"].get("only"):
            continue
        ev = data["eval"]
        runs.append({
            "name": data["name"], "dataset": data.get("dataset"), "created_at": data["manifest"].get("created_at"),
            "n": ev["n"], "department_macro_f1": ev["department"]["macro_f1"],
            "action_soft_f1": ev["action"]["macro_f1"], "priority_macro_f1": ev["priority"]["macro_f1"],
            "risk_macro_f1": ev["risk"]["macro_f1"], "spam_f1": ev["spam"]["f1"],
            "high_critical_recall": ev["high_critical"]["recall"], "exact_match": ev["overall"]["exact_match"],
            "weighted_f1": ev["overall"]["weighted_f1"], "git_commit": data["manifest"].get("git_commit"),
            "git_dirty": data["manifest"].get("git_dirty"), "prompt_version": data["manifest"].get("prompt_version"),
        })
    return runs


def get_run(name: str) -> dict | None:
    if not re.fullmatch(r"[\w.-]+", name):
        return None
    return _load(RESULTS_DIR / f"{name}.eval.json")
