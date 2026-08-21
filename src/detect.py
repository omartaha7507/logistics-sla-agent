"""
`detect` node logic: pure, deterministic SLA-breach classification.
No LLM involved here on purpose -- "is the deadline in the past" is not a
judgment call.
"""

import csv
import json
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CURRENT_DAY_PATH = DATA_DIR / "current_day.json"

NEAR_BREACH_WINDOW_HOURS = 24


def _load_today() -> datetime:
    """Reads the fleet's current simulated date, written by advance_day.py.
    Falls back to the original fixed date if advance_day.py has never run
    (e.g. a standalone dataset made directly by generate_shipments.py)."""
    if CURRENT_DAY_PATH.exists():
        with open(CURRENT_DAY_PATH) as f:
            info = json.load(f)
        return datetime.fromisoformat(info["today"])
    return datetime(2026, 8, 13)


TODAY = _load_today()


def load_shipments():
    with open(DATA_DIR / "shipments.csv", newline="") as f:
        return list(csv.DictReader(f))


def classify(shipment: dict) -> str:
    """Returns one of: 'on_time', 'near_breach', 'breach'."""
    if shipment["current_status"] == "delivered":
        return "on_time"

    promised = datetime.fromisoformat(shipment["promised_delivery_date"])
    hours_to_deadline = (promised - TODAY).total_seconds() / 3600

    if hours_to_deadline < 0:
        return "breach"
    if hours_to_deadline <= NEAR_BREACH_WINDOW_HOURS:
        return "near_breach"
    return "on_time"


def detect(shipments: list[dict]) -> list[dict]:
    """Filters + annotates shipments that need investigation."""
    flagged = []
    for s in shipments:
        status = classify(s)
        if status in ("breach", "near_breach"):
            flagged.append({**s, "sla_status": status})
    return flagged


if __name__ == "__main__":
    shipments = load_shipments()
    flagged = detect(shipments)
    breach = sum(1 for f in flagged if f["sla_status"] == "breach")
    near = sum(1 for f in flagged if f["sla_status"] == "near_breach")
    print(f"{len(shipments)} shipments loaded")
    print(f"{len(flagged)} flagged for investigation ({breach} breach, {near} near_breach)")
    for f in flagged[:5]:
        print(f"  {f['shipment_id']}  [{f['sla_status']}]  promised={f['promised_delivery_date']}  status={f['current_status']}")
