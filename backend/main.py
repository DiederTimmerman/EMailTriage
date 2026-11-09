from fastapi import FastAPI, HTTPException

from backend.tools import (
    find_customer_by_email,
    find_order,
    find_invoice,
)

app = FastAPI(title="Email Operations Mock Tools API")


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
