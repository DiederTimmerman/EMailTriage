from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException

from backend.decision_gate import DecisionGate
from backend.demo_llm import DEMO_TEST_ID, email_003_llm
from backend.evaluator import evaluate_run
from backend.llm import FoundryClient, FoundryConfigError
from backend.orchestrator import get_test_case, load_test_cases, process_email
from backend.storage import RUNTIME_DIR, storage_for_mode
from backend.telemetry import setup_tracing
from backend.tools import (
    find_customer_by_email,
    find_order,
    find_invoice,
)

load_dotenv()
setup_tracing()

app = FastAPI(title="Email Operations Mock Tools API")

MODES = {"single", "multi", "maf"}


def _mode(mode: str) -> str:
    if mode not in MODES:
        raise HTTPException(400, detail=f"Unsupported mode: {mode}")
    return mode


@app.get("/emails")
def list_emails():
    """Test emails without expected outcomes or test setup."""
    return [
        {"id": c["id"], **{k: c["email"].get(k) for k in ("message_id", "from", "subject", "body", "received_at")}}
        for c in load_test_cases()
    ]


@app.post("/process/{test_id}")
def process(test_id: str, mode: str = "single", llm: str = "foundry", reset: bool = False, gate: bool = False):
    mode = _mode(mode)
    case = get_test_case(test_id)
    if case is None:
        raise HTTPException(404, detail="Unknown test id")
    if llm == "foundry":
        try:
            client = FoundryClient()
        except FoundryConfigError as error:
            raise HTTPException(503, detail=str(error))
    elif llm == "simulated":
        if mode != "single":
            raise HTTPException(400, detail="Simulated LLM is only scripted for single-agent mode")
        if test_id != DEMO_TEST_ID:
            raise HTTPException(400, detail=f"Simulated LLM only supports {DEMO_TEST_ID}")
        client = email_003_llm()
    else:
        raise HTTPException(400, detail="llm must be foundry or simulated")
    if reset:
        (RUNTIME_DIR / f"prototype_{mode}.db").unlink(missing_ok=True)
    gate_client = None
    if gate:
        if llm != "foundry":
            raise HTTPException(400, detail="The decision gate needs llm=foundry")
        try:
            gate_client = DecisionGate()
        except FoundryConfigError as error:
            raise HTTPException(503, detail=str(error))
    return process_email(case, client, storage_for_mode(mode), mode=mode, gate=gate_client)


@app.get("/runs/{run_id}")
def get_run(run_id: str, mode: str = "single"):
    run = storage_for_mode(_mode(mode)).get_run(run_id)
    if run is None:
        raise HTTPException(404, detail="Run not found")
    return run


@app.get("/runs/{run_id}/evaluation")
def get_evaluation(run_id: str, mode: str = "single"):
    storage = storage_for_mode(_mode(mode))
    run = storage.get_run(run_id)
    if run is None:
        raise HTTPException(404, detail="Run not found")
    case = get_test_case(run["test_id"])
    return evaluate_run(run, case, persisted_actions=storage.list_actions())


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
