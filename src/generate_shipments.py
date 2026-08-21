"""
Generates a synthetic shipment dataset for the logistics triage agent.

Design idea: each shipment that is breaching or near-breaching its SLA is
assigned a hidden `true_cause` (not present in shipments.csv, only in
ground_truth.csv). The agent never sees this file -- it's used later to
grade whether the `investigate` node's tool calls actually converge on
the right explanation. On-time shipments have true_cause = "none".

Causes modeled: carrier_delay, weather, customs_hold, warehouse_backlog,
chronic_slow_route.
"""

import argparse
import csv
import random
from datetime import datetime, timedelta

TODAY = datetime(2026, 8, 13)  # snapshot date the agent is reasoning "as of"

CARRIERS = ["DHL", "FedEx", "UPS", "Maersk", "DB Schenker", "GEODIS"]
CITIES = [
    ("Berlin", "DE"), ("Hamburg", "DE"), ("Munich", "DE"), ("Warsaw", "PL"),
    ("Rotterdam", "NL"), ("Paris", "FR"), ("Milan", "IT"), ("Vienna", "AT"),
    ("Prague", "CZ"), ("Barcelona", "ES"), ("Lyon", "FR"), ("Krakow", "PL"),
]
WAREHOUSES = [f"WH-{i:02d}" for i in range(1, 13)]  # one loosely per city
CITY_WAREHOUSE = {city: wh for (city, _), wh in zip(CITIES, WAREHOUSES)}

CUSTOMER_TIERS = ["standard", "standard", "standard", "priority", "enterprise"]

N_SHIPMENTS = 200

# Roughly what share of problem shipments falls into each cause, in a normal
# day. Actual counts per run are sampled from these weights, not fixed --
# so the mix (and which cause is most common) shifts run to run too, not
# just which shipments are affected.
CAUSE_WEIGHTS = {
    "carrier_delay": 0.27,
    "weather": 0.20,
    "customs_hold": 0.17,
    "warehouse_backlog": 0.17,
    "chronic_slow_route": 0.13,
    "near_breach": 0.06,
}

# A handful of routes get flagged as "chronically slow" -- every shipment on
# these routes runs a few days over typical, regardless of any single event.
CHRONIC_SLOW_ROUTES = {
    ("Warsaw", "Barcelona"),
    ("Krakow", "Lyon"),
}


def random_route():
    origin, dest = random.sample(CITIES, 2)
    return origin, dest


def make_shipment_id(i):
    return f"SHP-{2026}{i:04d}"


def base_transit_days(origin, dest):
    # crude distance proxy: just vary by a fixed lookup + noise
    if (origin[0], dest[0]) in CHRONIC_SLOW_ROUTES:
        return random.randint(6, 8)
    return random.randint(2, 5)


def gen_shipment(i, forced_cause=None, today=None):
    today = today if today is not None else TODAY
    origin, dest = random_route()
    carrier = random.choice(CARRIERS)
    tier = random.choice(CUSTOMER_TIERS)

    transit_days = base_transit_days(origin, dest)
    ship_date = today - timedelta(days=random.randint(transit_days, transit_days + 10))
    promised_delivery_date = ship_date + timedelta(days=transit_days)

    cause = forced_cause or "none"
    status = "delivered"
    actual_delivery_date = promised_delivery_date - timedelta(days=random.randint(0, 1))

    if cause == "carrier_delay":
        status = random.choice(["in_transit", "held"])
        promised_delivery_date = today - timedelta(days=random.randint(1, 3))  # already breached
        actual_delivery_date = None
    elif cause == "weather":
        status = "in_transit"
        promised_delivery_date = today - timedelta(days=random.randint(0, 2))
        actual_delivery_date = None
    elif cause == "customs_hold":
        status = "held"
        promised_delivery_date = today - timedelta(days=random.randint(1, 4))
        actual_delivery_date = None
    elif cause == "warehouse_backlog":
        status = "in_transit"
        promised_delivery_date = today - timedelta(days=random.randint(0, 2))
        actual_delivery_date = None
    elif cause == "chronic_slow_route":
        origin, dest = random.choice(list(CHRONIC_SLOW_ROUTES))
        origin = next(c for c in CITIES if c[0] == origin)
        dest = next(c for c in CITIES if c[0] == dest)
        promised_delivery_date = today - timedelta(days=random.randint(0, 3))
        status = "in_transit"
        actual_delivery_date = None
    elif cause == "near_breach":
        # not yet breached, but due within 24h and still in transit -- tests
        # whether the agent correctly treats this as "near" not "in" breach
        status = "in_transit"
        promised_delivery_date = today + timedelta(hours=random.choice([6, 12, 18]))
        actual_delivery_date = None
        cause = "carrier_delay"  # underlying reason, for grading purposes

    origin_wh = CITY_WAREHOUSE[origin[0]]
    dest_wh = CITY_WAREHOUSE[dest[0]]

    last_update = today - timedelta(hours=random.randint(1, 36))

    row = {
        "shipment_id": make_shipment_id(i),
        "carrier": carrier,
        "origin_city": origin[0],
        "origin_country": origin[1],
        "origin_warehouse": origin_wh,
        "destination_city": dest[0],
        "destination_country": dest[1],
        "destination_warehouse": dest_wh,
        "customer_tier": tier,
        "ship_date": ship_date.date().isoformat(),
        "promised_delivery_date": promised_delivery_date.isoformat(timespec="hours"),
        "actual_delivery_date": actual_delivery_date.date().isoformat() if actual_delivery_date else "",
        "current_status": status,
        "last_update_ts": last_update.isoformat(timespec="hours"),
    }
    return row, cause


def main(seed: int | None = None, n_problem: int | None = None) -> None:
    if seed is not None:
        random.seed(seed)  # opt-in only -- omit for a fresh dataset every run

    # Number of problem shipments varies run to run too (not just which ones),
    # unless explicitly pinned via --n-problem.
    n_problem = n_problem if n_problem is not None else random.randint(15, 45)

    causes = list(CAUSE_WEIGHTS.keys())
    weights = list(CAUSE_WEIGHTS.values())
    causes_pool = random.choices(causes, weights=weights, k=n_problem)
    random.shuffle(causes_pool)

    problem_indices = set(random.sample(range(N_SHIPMENTS), n_problem))

    shipments = []
    ground_truth = []

    problem_iter = iter(causes_pool)
    for i in range(N_SHIPMENTS):
        if i in problem_indices:
            cause = next(problem_iter)
        else:
            cause = None
        row, true_cause = gen_shipment(i, forced_cause=cause)
        shipments.append(row)
        ground_truth.append({
            "shipment_id": row["shipment_id"],
            "true_cause": true_cause,
            "resolution_progress": "steady" if true_cause != "none" else "",
        })

    with open("data/shipments.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(shipments[0].keys()))
        writer.writeheader()
        writer.writerows(shipments)

    with open("data/ground_truth.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["shipment_id", "true_cause", "resolution_progress"])
        writer.writeheader()
        writer.writerows(ground_truth)

    n_problem_actual = sum(1 for g in ground_truth if g["true_cause"] != "none")
    print(f"Generated {len(shipments)} shipments -> data/shipments.csv")
    print(f"Problem shipments this run: {n_problem_actual} (target was {n_problem})")
    print(f"Ground truth causes -> data/ground_truth.csv")
    from collections import Counter
    print("Cause breakdown:", Counter(g["true_cause"] for g in ground_truth))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate a synthetic shipment dataset.")
    parser.add_argument("--seed", type=int, default=None,
                         help="Fix the random seed for a reproducible dataset. "
                              "Omit for a fresh, different dataset every run (the default).")
    parser.add_argument("--n-problem", type=int, default=None,
                         help="Exact number of problem shipments. Omit for a random "
                              "count between 15 and 45 each run.")
    args = parser.parse_args()
    main(seed=args.seed, n_problem=args.n_problem)
