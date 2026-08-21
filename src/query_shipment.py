"""
Query a single shipment on demand, instead of running the full batch.

If this shipment has a cached prior result (data/triage_results.json), does
the same light re-check the batch pipeline would do for an already-open
problem -- one LLM call, not up to four. Otherwise does a full investigation.

Usage:
    python3 src/query_shipment.py SHP-20260001
"""

import json
import sys
from pathlib import Path

from detect import load_shipments, classify
from graph import investigate_shipment, recheck_shipment, decide_shipment
from state import format_result

RESULTS_PATH = Path(__file__).resolve().parent.parent / "data" / "triage_results.json"


def _load_prior_result(shipment_id: str) -> dict | None:
    if not RESULTS_PATH.exists():
        return None
    with open(RESULTS_PATH) as f:
        results = json.load(f)
    return results.get(shipment_id)


def query(shipment_id: str) -> None:
    shipments = load_shipments()
    matches = [s for s in shipments if s["shipment_id"] == shipment_id]

    if not matches:
        print(f"No shipment found with id {shipment_id!r}.")
        print("Tip: ids look like SHP-20260001 -- check data/shipments.csv.")
        return

    shipment = {**matches[0], "sla_status": classify(matches[0])}

    if shipment["sla_status"] == "on_time":
        print(f"{shipment_id} is on time (status: {shipment['current_status']}). "
              f"No investigation needed -- skipping API calls.")
        return

    prior = _load_prior_result(shipment_id)
    if prior:
        print(f"Found a prior result for {shipment_id} -- doing a light re-check "
              f"instead of a full investigation.\n")
        summary, tools_called = recheck_shipment(shipment, prior)
    else:
        print(f"No prior result for {shipment_id} -- running a full investigation.\n")
        summary, tools_called = investigate_shipment(shipment)

    result = decide_shipment(shipment, summary, tools_called)
    result["is_recheck"] = bool(prior)
    print(format_result(result))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python3 src/query_shipment.py <shipment_id>")
        sys.exit(1)
    query(sys.argv[1])
