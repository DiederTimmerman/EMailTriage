from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from backend import dashboard, evaluation, outbox, review
from backend.evaluator import evaluate_run
from backend.llm import FoundryClient, FoundryConfigError
from backend.orchestrator import get_test_case, load_test_cases, process_email
from backend.safety import make_llm_safety_evaluator
from backend.schemas import FinalDecision, IncomingEmail
from backend.storage import RUNTIME_DIR, default_storage
from backend.telemetry import setup_tracing
from backend.tools import (
    find_customer_by_email,
    find_order,
    find_invoice,
    load_json,
)

load_dotenv()
setup_tracing()

app = FastAPI(title="Email Operations Mock Tools API")
app.state.safety_evaluator = None


class ReviewBody(BaseModel):
    department: str | None = None
    subject: str | None = None
    body: str | None = None


class OutboxEdit(BaseModel):
    subject: str | None = None
    body: str | None = None


def _review_error(error: review.ReviewError):
    return HTTPException(error.status_code, detail=str(error))


@app.get("/emails")
def list_emails():
    """Test emails without expected outcomes or test setup."""
    return [
        {"id": c["id"], **{k: c["email"].get(k) for k in ("message_id", "from", "subject", "body", "received_at")}}
        for c in load_test_cases()
    ]


@app.post("/process/{test_id}")
def process(test_id: str, reset: bool = False):
    case = get_test_case(test_id)
    if case is None:
        raise HTTPException(404, detail="Unknown test id")
    try:
        client = FoundryClient()
    except FoundryConfigError as error:
        raise HTTPException(503, detail=str(error))
    if reset:
        (RUNTIME_DIR / "prototype_maf.db").unlink(missing_ok=True)
    return process_email(
        case,
        client,
        default_storage(),
        safety_evaluator=getattr(app.state, "safety_evaluator", None) or make_llm_safety_evaluator(client),
    )


@app.post("/batch/run")
def batch_run(workers: int = 4, reset: bool = True):
    from backend import batch
    return batch.start_batch(workers, reset)


@app.post("/evaluation/run")
def evaluation_run(split: str, workers: int = 4):
    """Score a labelled split in an isolated subprocess (own dataset, database and outbox)."""
    try:
        return evaluation.start(split, workers)
    except ValueError as error:
        raise HTTPException(422, detail=str(error))
    except evaluation.EvaluationBusy as error:
        raise HTTPException(409, detail=str(error))


@app.get("/evaluation/job/{job_id}")
def evaluation_job(job_id: str):
    status = evaluation.job_status(job_id)
    if status is None:
        raise HTTPException(404, detail="Unknown evaluation job")
    return status


@app.get("/evaluation/runs")
def evaluation_runs(split: str | None = None):
    return evaluation.list_runs(split)


@app.get("/evaluation/runs/{name}")
def evaluation_get(name: str):
    run = evaluation.get_run(name)
    if run is None:
        raise HTTPException(404, detail="Evaluation run not found")
    return run


@app.get("/batch/{job_id}")
def batch_status(job_id: str):
    from backend import batch
    job = batch.JOBS.get(job_id)
    if job is None:
        raise HTTPException(404, detail="Unknown batch job")
    return batch.public(job)


@app.get("/runs/{run_id}")
def get_run(run_id: str):
    run = default_storage().get_run(run_id)
    if run is None:
        raise HTTPException(404, detail="Run not found")
    return run


@app.get("/runs/{run_id}/evaluation")
def get_evaluation(run_id: str):
    storage = default_storage()
    run = storage.get_run(run_id)
    if run is None:
        raise HTTPException(404, detail="Run not found")
    case = get_test_case(run["test_id"])
    return evaluate_run(run, case, persisted_actions=storage.list_actions())


def _queue_email_and_decision(storage, item: dict):
    case = get_test_case(item["test_id"]) if item.get("test_id") else None
    email = IncomingEmail.model_validate(case["email"]) if case else None
    run = storage.get_run(item["run_id"])
    decision = FinalDecision.model_validate(run["decision"]) if run and run.get("decision") else None
    return email, decision, run


@app.get("/dashboard/summary")
def dashboard_summary():
    return dashboard.build_summary(default_storage(), len(load_test_cases()), load_json("policies.json"))


@app.get("/queue")
def list_queue(mailbox: str | None = None):
    return default_storage().list_queue_items(mailbox)


@app.get("/queue/{message_id}")
def get_queue_item(message_id: str):
    storage = default_storage()
    item = storage.get_queue_item(message_id)
    if item is None:
        raise HTTPException(404, detail="Queue item not found")
    email, decision, run = _queue_email_and_decision(storage, item)
    return {
        "item": item,
        "email": email.model_dump(by_alias=True) if email else None,
        "decision": decision.model_dump() if decision else None,
        "review_context": review.review_context(email, decision.model_dump() if decision else None) if email else None,
        "suggested_follow_up": review.suggested_follow_up(email, decision).model_dump() if email else None,
        "outbox": outbox.open_draft_for(message_id),
    }


@app.post("/review/{message_id}/{action}")
def review_action(message_id: str, action: str, payload: ReviewBody | None = None):
    storage = default_storage()
    item = storage.get_queue_item(message_id)
    if item is None:
        raise HTTPException(404, detail="Queue item not found")
    email, decision, _ = _queue_email_and_decision(storage, item)
    payload = payload or ReviewBody()
    try:
        return review.apply_review_action(
            storage, message_id, action, load_json("policies.json"), department=payload.department,
            subject=payload.subject, body=payload.body, email=email, decision=decision,
        )
    except review.ReviewError as error:
        raise _review_error(error)


@app.get("/outbox")
def list_outbox(status: str | None = None):
    return outbox.list_items(status)


@app.put("/outbox/{outbox_id}")
def edit_outbox(outbox_id: str, payload: OutboxEdit):
    try:
        return review.edit_outbox(outbox_id, payload.subject, payload.body)
    except review.ReviewError as error:
        raise _review_error(error)


@app.post("/outbox/{outbox_id}/approve")
def approve_outbox(outbox_id: str):
    try:
        return review.approve_outbox(default_storage(), outbox_id)
    except review.ReviewError as error:
        raise _review_error(error)


@app.post("/outbox/{outbox_id}/discard")
def discard_outbox(outbox_id: str):
    try:
        return review.discard_outbox(default_storage(), outbox_id)
    except review.ReviewError as error:
        raise _review_error(error)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/customers/lookup")
def lookup_customer(email: str):
    result = find_customer_by_email(email)

    if result["status"] == "not_found":
        raise HTTPException(404, detail="Customer not found")

    if result["status"] == "ambiguous":
        raise HTTPException(409, detail="Multiple customer matches")

    return result


@app.get("/orders/{order_id}")
def lookup_order(order_id: str, customer_id: str):
    result = find_order(order_id, customer_id)

    if result["status"] != "found":
        raise HTTPException(
            404,
            detail="Order not found for this customer",
        )

    return result


@app.get("/invoices/{invoice_id}")
def lookup_invoice(invoice_id: str, customer_id: str):
    result = find_invoice(invoice_id, customer_id)

    if result["status"] != "found":
        raise HTTPException(
            404,
            detail="Invoice not found for this customer",
        )

    return result
