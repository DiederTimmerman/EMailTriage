import json
import os
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

# Evaluation datasets re-point the logical file names (sources keep citing e.g. "orders.json:<id>").
DATASETS = {
    "default": {},
    "tuning": {"emails.json": "emails_tuning.json", "orders.json": "orders_phones_150.json",
               "cases.json": "cases_25.json"},
    "heldout": {"emails.json": "emails_heldout_test.json", "orders.json": "orders_phones_150.json",
                "cases.json": "cases_25.json"},
}
# Fallback for fixtures that were renamed on disk.
_dataset = "default"


def use_dataset(name: str) -> None:
    global _dataset
    if name not in DATASETS:
        raise ValueError(f"Unknown dataset {name!r}; choose from {sorted(DATASETS)}")
    _dataset = name


def active_dataset() -> str:
    return _dataset


def data_path(filename: str) -> Path:
    mapped = DATASETS[_dataset].get(filename, filename)
    return DATA_DIR / mapped


use_dataset(os.getenv("EMAILTRIAGE_DATASET", "default"))


def load_json(filename):
    with open(data_path(filename), encoding="utf-8") as file:
        return json.load(file)


BRAND_MARKERS = {"Apple": ("iphone",), "Samsung": ("galaxy", "samsung"), "Google": ("pixel",)}


def support_catalog() -> list[dict]:
    """Support-video catalog as products -> videos.

    The data folder ships a flat `supportvideos.json` (videos tagged by brand); it is grouped here
    per ordered phone product, matching on brand. A legacy `support_videos.json` is used if present.
    """
    if data_path("support_videos.json").exists():
        return load_json("support_videos.json")["products"]
    flat = json.loads((DATA_DIR / "supportvideos.json").read_text(encoding="utf-8"))["videos"]
    orders = load_json("orders.json")
    orders = orders if isinstance(orders, list) else next(v for v in orders.values() if isinstance(v, list))
    names = sorted({i["product_name"] for o in orders for i in o.get("items", [])})
    products = []
    for name in names:
        brand = next((b for b, marks in BRAND_MARKERS.items() if any(m in name.lower() for m in marks)), None)
        if not brand:
            continue
        videos = [{"video_id": v["video_id"], "title": v["title"], "url": v["url"], "summary": v["description"],
                   "steps": v["steps_explained"],
                   "keywords": [k.lower() for k in v["keywords"] + [v["problem_category"]]]}
                  for v in flat if v["brand"] == brand]
        products.append({"product_id": name, "product_name": name, "videos": videos})
    return products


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
