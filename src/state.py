"""
Shared state that flows through every node in the graph, plus the shared
TriageResult schema and print formatter used by both the batch pipeline
(graph.py) and the on-demand query scripts (query_shipment.py,
lookup_shipment.py) so all three print results identically.

Note: `current_investigation_summary` / `current_tools_called` hold the
in-progress shipment being processed. `decide_node` reads them, appends a
finished TriageResult to `triage_results`, and advances `current_index` --
that's what drives the per-shipment loop (see graph.py's conditional edge).

`flagged_shipments` items now carry two extra keys, set by detect_node from
data/day_changelog.json:
  is_recheck    -- True if this shipment was already open as of the last
                    check (route to recheck_shipment, not investigate_shipment)
  prior_result  -- the cached TriageResult from last time, if is_recheck
"""

from typing import TypedDict, Literal, Optional


class TriageResult(TypedDict):
    shipment_id: str
    sla_status: str
    investigation_summary: str
    tools_called: list[str]
    severity: Literal["log_and_watch", "escalate"]
    reasoning: str
    notification_draft: Optional[str]
    is_recheck: bool


class GraphState(TypedDict):
    all_shipments: list[dict]
    flagged_shipments: list[dict]
    current_index: int
    current_investigation_summary: str
    current_tools_called: list[str]
    triage_results: list[TriageResult]
    resolved_ids: list[str]
    report: Optional[str]


def initial_state() -> GraphState:
    return {
        "all_shipments": [],
        "flagged_shipments": [],
        "current_index": 0,
        "current_investigation_summary": "",
        "current_tools_called": [],
        "triage_results": [],
        "resolved_ids": [],
        "report": None,
    }


def format_result(result: dict) -> str:
    """Shared single-shipment print format used by query_shipment.py,
    lookup_shipment.py, and (indirectly) act_node's report sections."""
    lines = [f"Shipment:      {result['shipment_id']} ({result['sla_status']})"]
    if result.get("is_recheck"):
        lines.append("Mode:          re-check (already open as of the last check)")
    lines += [
        f"Tools used:    {', '.join(result['tools_called']) or 'none'}",
        f"Root cause:    {result['investigation_summary']}",
        f"Severity:      {result['severity']}",
        f"Reasoning:     {result['reasoning']}",
    ]
    if result.get("notification_draft"):
        lines.append(f"\nDrafted notification:\n{result['notification_draft']}")
    return "\n".join(lines)
