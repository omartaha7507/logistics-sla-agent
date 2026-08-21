"""
Mock tools for the `investigate` node (and the `recheck_shipment` re-check
path in graph.py).

Key design rule: a tool only returns a *meaningful* signal if it happens to
match the shipment's hidden true_cause (from data/ground_truth.csv). Every
other tool call for that shipment returns a plausible "nothing unusual"
result. The agent never reads ground_truth.csv directly -- it only sees
whatever a tool call returns -- so calling the *right* tool is genuinely
part of the reasoning task, not a formality.

For an ongoing problem, `resolution_progress` (also from ground_truth.csv,
set day to day by advance_day.py) shifts the returned text: "improving" /
"worsening" / "steady". This is what makes a light re-check on day N+1
actually different from the original finding on day N, instead of the
agent just re-reading the same static sentence forever.

Each function's docstring is written to double as its tool-schema
description when wired into LangGraph / Gemini function calling.
"""

import csv
import random
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"

random.seed(7)  # separate seed from the dataset generator, for tool noise


def _load_csv(name):
    path = DATA_DIR / name
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


_SHIPMENTS = {row["shipment_id"]: row for row in _load_csv("shipments.csv")}
_GROUND_TRUTH = {row["shipment_id"]: row for row in _load_csv("ground_truth.csv")}


def _cause_of(shipment_id):
    if shipment_id not in _SHIPMENTS:
        raise ValueError(f"Unknown shipment_id: {shipment_id}")
    return _GROUND_TRUTH.get(shipment_id, {}).get("true_cause", "none")


def _progress_of(shipment_id):
    return _GROUND_TRUTH.get(shipment_id, {}).get("resolution_progress", "steady") or "steady"


def check_carrier_status(shipment_id: str) -> str:
    """Query the carrier's tracking system for the latest operational status
    of a shipment (delays, holds, exceptions reported by the carrier itself)."""
    cause = _cause_of(shipment_id)
    carrier = _SHIPMENTS[shipment_id]["carrier"]
    if cause == "carrier_delay":
        progress = _progress_of(shipment_id)
        if progress == "improving":
            return (f"{carrier} reports the earlier delay is clearing: shipment is moving "
                     f"again, revised ETA now only about 1 day behind original schedule.")
        if progress == "worsening":
            return (f"{carrier} reports the delay has grown worse: no updated ETA available, "
                     f"shipment still not moving as of the last scan.")
        reason = random.choice([
            "vehicle breakdown at transfer hub",
            "driver/staffing shortage reported on this route",
            "package mis-routed, corrective transfer in progress",
        ])
        return (f"{carrier} reports an active operational delay: {reason}. "
                f"Revised ETA is 2 days behind original schedule.")
    return f"{carrier} reports normal transit. No delay or exception flagged."


def check_weather_delays(shipment_id: str) -> str:
    """Check for weather events currently disrupting ground/air transport in
    the shipment's origin or destination region."""
    cause = _cause_of(shipment_id)
    row = _SHIPMENTS[shipment_id]
    region = row["destination_city"]
    if cause == "weather":
        progress = _progress_of(shipment_id)
        if progress == "improving":
            return f"Weather disruption near {region} is clearing; ground transport resuming normally."
        if progress == "worsening":
            return f"Weather disruption near {region} has intensified, with further transport delays expected."
        event = random.choice(["severe storms", "heavy snowfall", "regional flooding"])
        return f"Active weather disruption near {region}: {event} affecting ground transport since yesterday."
    return f"No significant weather disruptions reported near {region}."


def check_customs_status(shipment_id: str) -> str:
    """Check whether an international shipment is held in customs clearance,
    and why."""
    cause = _cause_of(shipment_id)
    row = _SHIPMENTS[shipment_id]
    if row["origin_country"] == row["destination_country"]:
        return "Domestic shipment -- not subject to customs clearance."
    if cause == "customs_hold":
        progress = _progress_of(shipment_id)
        if progress == "improving":
            return "Updated documentation has been resubmitted; release from customs expected within hours."
        if progress == "worsening":
            return "An additional compliance inspection has been opened; hold extended, no release timestamp yet."
        reason = random.choice([
            "incomplete commercial invoice",
            "random compliance inspection",
            "missing harmonized tariff code",
        ])
        return f"Shipment is held at customs: {reason}. No release timestamp yet."
    return "Cleared customs with no hold."


def check_route_history(shipment_id: str) -> str:
    """Look up historical average transit time for this specific
    origin-destination-carrier combination, to tell a one-off delay apart
    from a chronically slow route."""
    cause = _cause_of(shipment_id)
    row = _SHIPMENTS[shipment_id]
    route = f"{row['origin_city']} -> {row['destination_city']} ({row['carrier']})"
    if cause == "chronic_slow_route":
        # Structural issue -- doesn't meaningfully "improve" or "worsen" day to
        # day the way an active incident does, so this stays static.
        return (f"Route {route} has averaged 40% longer transit time than "
                f"comparable routes over the last 90 days. This appears to be a "
                f"systemic route issue, not a one-off delay.")
    return f"Route {route} performs within normal transit-time bounds historically."


def check_warehouse_capacity(shipment_id: str) -> str:
    """Check current processing backlog / capacity utilization at the
    shipment's origin or destination warehouse."""
    cause = _cause_of(shipment_id)
    row = _SHIPMENTS[shipment_id]
    wh = row["destination_warehouse"]
    if cause == "warehouse_backlog":
        progress = _progress_of(shipment_id)
        if progress == "improving":
            pct = random.randint(70, 85)
            return f"Warehouse {wh} backlog is easing, now at {pct}% capacity and clearing."
        if progress == "worsening":
            pct = random.randint(96, 100)
            backlog = random.randint(200, 300)
            return f"Warehouse {wh} backlog has grown worse: {pct}% capacity, ~{backlog} packages now waiting."
        pct = random.randint(90, 99)
        backlog = random.randint(80, 200)
        return f"Warehouse {wh} operating at {pct}% capacity with a backlog of ~{backlog} packages."
    return f"Warehouse {wh} operating at normal capacity, no backlog."


TOOLS = {
    "check_carrier_status": check_carrier_status,
    "check_weather_delays": check_weather_delays,
    "check_customs_status": check_customs_status,
    "check_route_history": check_route_history,
    "check_warehouse_capacity": check_warehouse_capacity,
}
