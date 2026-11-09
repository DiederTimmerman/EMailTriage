import json
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

def load_json(filename):
    with open(DATA_DIR / filename, encoding="utf-8") as file:
        return json.load(file)


def find_customer_by_email(email):
    """Zoek primaire én aanvullende klantcontacten."""
    customers = load_json("customers.json")
    email = email.strip().lower()

    matches = []
    for customer in customers:
        emails = [customer.get("contact_email", "")]
        emails += [
            contact.get("email", "")
            for contact in customer.get("contacts", [])
        ]

        if email in [value.lower() for value in emails]:
            matches.append(customer)

    if len(matches) == 1:
        return {
            "status": "found",
            "data": matches[0],
            "source": "customers.json"
        }

    return {
        "status": "ambiguous" if matches else "not_found",
        "data": None,
        "source": "customers.json"
    }


def find_order(order_id, customer_id):
    """Geef alleen een order van de geïdentificeerde klant terug."""
    orders = load_json("orders.json")

    for order in orders:
        if (
            order["order_id"] == str(order_id)
            and order["customer_id"] == customer_id
        ):
            return {
                "status": "found",
                "data": order,
                "source": "orders.json"
            }

    return {
        "status": "not_found_or_not_authorized",
        "data": None,
        "source": "orders.json"
    }


def find_invoice(invoice_id, customer_id):
    """
    In dit prototype staan invoicegegevens op de order.
    Dit is nog geen zelfstandige financiële administratie.
    """
    orders = load_json("orders.json")

    for order in orders:
        if (
            order.get("invoice_id") == invoice_id
            and order["customer_id"] == customer_id
        ):
            return {
                "status": "found",
                "data": {
                    "invoice_id": invoice_id,
                    "order_id": order["order_id"],
                    "customer_id": customer_id,
                    "purchase_order_number":
                        order.get("purchase_order_number"),
                    "total_amount": order.get("total_amount"),
                    "currency": order.get("currency"),
                    "items": order.get("items", [])
                },
                "source": "orders.json"
            }

    return {
        "status": "not_found_or_not_authorized",
        "data": None,
        "source": "orders.json"
    }
