"""
Advances the shipment fleet by one simulated day.

First run ever (no data/fleet_state.json yet): bootstraps a fresh fleet of
N_SHIPMENTS shipments -- day 1.

Every run after that: MUTATES the existing fleet rather than replacing it.
- A fraction of currently-open problems resolve (delivered / cause cleared)
- A small fraction of currently-fine shipments develop a new problem
- Remaining open problems get a fresh `resolution_progress` label
  (improving / worsening / steady) that mock_tools.py uses to make the
  agent's re-checks meaningful instead of returning identical text forever
- A few shipments complete normally and are replaced by new ones entering
  the fleet, keeping the total roughly stable

Writes:
  data/fleet_state.json   -- full persistent fleet (the source of truth)
  data/shipments.csv      -- today's snapshot (detect.py / mock_tools.py read this, unchanged)
  data/ground_truth.csv   -- today's snapshot of true_cause + resolution_progress
  data/current_day.json   -- {"day": N, "today": "<ISO date>"} so detect.py
                              knows what "today" means without a hardcoded date
  data/day_changelog.json -- what's different since the previous day:
                              newly_flagged / still_open / resolved shipment ids
"""

import argparse
import csv
import json
import random
from datetime import timedelta
from pathlib import Path

from generate_shipments import (
    CAUSE_WEIGHTS, N_SHIPMENTS, TODAY as BOOT_TODAY, gen_shipment, make_shipment_id,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
FLEET_PATH = DATA_DIR / "fleet_state.json"
CHANGELOG_PATH = DATA_DIR / "day_changelog.json"
CURRENT_DAY_PATH = DATA_DIR / "current_day.json"

RESOLVE_PROB = 0.25       # chance an open problem resolves on a given day
NEW_PROBLEM_PROB = 0.02   # chance a fine, active shipment develops a new problem
PROGRESS_WEIGHTS = {"steady": 0.5, "improving": 0.3, "worsening": 0.2}


def _today_for_day(day: int):
    return BOOT_TODAY + timedelta(days=day - 1)


def _bootstrap():
    day = 1
    today = _today_for_day(day)
    n_problem = random.randint(20, 30)

    causes = list(CAUSE_WEIGHTS.keys())
    weights = list(CAUSE_WEIGHTS.values())
    causes_pool = random.choices(causes, weights=weights, k=n_problem)
    random.shuffle(causes_pool)
    problem_indices = set(random.sample(range(N_SHIPMENTS), n_problem))

    shipments = {}
    newly_flagged = []
    next_id = 0

    problem_iter = iter(causes_pool)
    for i in range(N_SHIPMENTS):
        cause = next(problem_iter) if i in problem_indices else None
        row, true_cause = gen_shipment(next_id, forced_cause=cause, today=today)
        sid = row["shipment_id"]
        next_id += 1
        record = {
            **row,
            "true_cause": true_cause,
            "first_flagged_day": day if true_cause != "none" else None,
            "resolution_progress": "steady" if true_cause != "none" else "",
        }
        shipments[sid] = record
        if true_cause != "none":
            newly_flagged.append(sid)

    fleet = {"day": day, "next_id": next_id, "shipments": shipments}
    changelog = {"day": day, "newly_flagged": newly_flagged, "still_open": [], "resolved": []}
    return fleet, changelog


def _advance(fleet: dict) -> tuple[dict, dict]:
    day = fleet["day"] + 1
    today = _today_for_day(day)
    shipments = fleet["shipments"]

    open_problem_ids = [sid for sid, s in shipments.items() if s["true_cause"] not in (None, "", "none")]
    # Snapshot BEFORE the resolve loop mutates anything -- otherwise a
    # shipment resolved this day could immediately roll a new problem the
    # same day, showing up in both "resolved" and "newly_flagged" at once.
    fine_ids = [sid for sid, s in shipments.items() if s["true_cause"] in (None, "", "none")]

    resolved = []
    still_open = []

    for sid in open_problem_ids:
        s = shipments[sid]
        if random.random() < RESOLVE_PROB:
            s["true_cause"] = "none"
            s["resolution_progress"] = ""
            s["first_flagged_day"] = None
            s["current_status"] = "delivered"
            s["actual_delivery_date"] = today.date().isoformat()
            s["last_update_ts"] = today.isoformat(timespec="hours")
            resolved.append(sid)
        else:
            progress_labels = list(PROGRESS_WEIGHTS.keys())
            progress_weights = list(PROGRESS_WEIGHTS.values())
            s["resolution_progress"] = random.choices(progress_labels, weights=progress_weights, k=1)[0]
            s["last_update_ts"] = today.isoformat(timespec="hours")
            still_open.append(sid)

    newly_flagged = []
    causes = list(CAUSE_WEIGHTS.keys())
    weights = list(CAUSE_WEIGHTS.values())
    for sid in fine_ids:
        if random.random() < NEW_PROBLEM_PROB:
            cause = random.choices(causes, weights=weights, k=1)[0]
            s = shipments[sid]
            # Regenerate this shipment's delay-relevant fields for the new
            # problem, reusing the exact same logic as a freshly-created one.
            row, true_cause = gen_shipment(0, forced_cause=cause, today=today)
            row["shipment_id"] = sid          # keep identity -- only status/dates change
            row["carrier"] = s["carrier"]      # keep who's carrying it
            row["customer_tier"] = s["customer_tier"]
            shipments[sid] = {
                **row,
                "true_cause": true_cause,
                "first_flagged_day": day,
                "resolution_progress": "steady",
            }
            newly_flagged.append(sid)

    # Replace a couple of on-time, "delivered" shipments with fresh arrivals,
    # so the fleet keeps moving rather than just accumulating history.
    delivered_fine_ids = [
        sid for sid in fine_ids
        if shipments[sid]["current_status"] == "delivered" and sid not in newly_flagged
    ]
    n_replace = min(len(delivered_fine_ids), random.randint(0, 5))
    for sid in random.sample(delivered_fine_ids, n_replace) if n_replace else []:
        del shipments[sid]
        new_id = fleet["next_id"]
        fleet["next_id"] += 1
        row, true_cause = gen_shipment(new_id, forced_cause=None, today=today)
        new_sid = row["shipment_id"]
        shipments[new_sid] = {**row, "true_cause": true_cause, "first_flagged_day": None, "resolution_progress": ""}

    fleet["day"] = day
    changelog = {"day": day, "newly_flagged": newly_flagged, "still_open": still_open, "resolved": resolved}
    return fleet, changelog


def _write_outputs(fleet: dict, changelog: dict) -> None:
    shipments = list(fleet["shipments"].values())
    csv_fields = [k for k in shipments[0].keys() if k not in ("true_cause", "first_flagged_day", "resolution_progress")]

    with open(DATA_DIR / "shipments.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=csv_fields)
        writer.writeheader()
        for s in shipments:
            writer.writerow({k: s[k] for k in csv_fields})

    with open(DATA_DIR / "ground_truth.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["shipment_id", "true_cause", "resolution_progress"])
        writer.writeheader()
        for s in shipments:
            writer.writerow({
                "shipment_id": s["shipment_id"],
                "true_cause": s["true_cause"],
                "resolution_progress": s["resolution_progress"],
            })

    with open(FLEET_PATH, "w") as f:
        json.dump(fleet, f, indent=2)

    with open(CHANGELOG_PATH, "w") as f:
        json.dump(changelog, f, indent=2)

    with open(CURRENT_DAY_PATH, "w") as f:
        json.dump({"day": fleet["day"], "today": _today_for_day(fleet["day"]).date().isoformat()}, f, indent=2)


def main(seed: int | None = None) -> None:
    if seed is not None:
        random.seed(seed)

    if FLEET_PATH.exists():
        with open(FLEET_PATH) as f:
            fleet = json.load(f)
        fleet, changelog = _advance(fleet)
    else:
        fleet, changelog = _bootstrap()

    _write_outputs(fleet, changelog)

    print(f"Day {fleet['day']} -- {len(fleet['shipments'])} shipments in fleet")
    print(f"  Newly flagged: {len(changelog['newly_flagged'])} -> {changelog['newly_flagged']}")
    print(f"  Still open:    {len(changelog['still_open'])} -> {changelog['still_open']}")
    print(f"  Resolved:      {len(changelog['resolved'])} -> {changelog['resolved']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Advance the shipment fleet by one simulated day.")
    parser.add_argument("--seed", type=int, default=None,
                         help="Fix the random seed for this day's changes (reproducible). "
                              "Omit for genuinely different changes each run.")
    args = parser.parse_args()
    main(seed=args.seed)
