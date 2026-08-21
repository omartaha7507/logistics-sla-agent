"""
Instant lookup of an already-triaged shipment. Reads only
data/triage_results.json (written by act_node the last time src/graph.py
ran the full batch) -- makes zero API calls, so this is near-instant
regardless of how long the original batch run took.

By construction this can only ever return ONE shipment's record: it looks
up a single key in a dict and prints that value, nothing else.

Usage:
    python3 src/lookup_shipment.py SHP-20260001
"""

import json
import sys
from pathlib import Path

from state import format_result

RESULTS_PATH = Path(__file__).resolve().parent.parent / "data" / "triage_results.json"


def lookup(shipment_id: str) -> None:
    if not RESULTS_PATH.exists():
        print("No batch results yet. Run the full pipeline first: python3 src/graph.py")
        return

    with open(RESULTS_PATH) as f:
        results = json.load(f)

    result = results.get(shipment_id)
    if result is None:
        print(f"{shipment_id} has no cached result -- it's either on time, or "
              f"was resolved and dropped out of the active results.")
        print(f"For a fresh, on-demand check of just this shipment, run: "
              f"python3 src/query_shipment.py {shipment_id}")
        return

    print(format_result(result))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python3 src/lookup_shipment.py <shipment_id>")
        sys.exit(1)
    lookup(sys.argv[1])
