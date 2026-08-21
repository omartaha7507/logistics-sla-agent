"""
Wires the full pipeline: monitor -> detect -> (investigate/recheck -> decide)
per flagged shipment -> act.

STATUS: confirmed working end-to-end against the live API on the previous
(single-snapshot) version of this dataset -- 30/30 shipments processed
successfully using gemini-3.5-flash-lite with max_retries=8. This version
adds the persistent-fleet / recheck logic, proactive rate limiting, broader
retry coverage, and incremental progress saving on top -- the rate
limiting / retry / checkpoint additions have NOT yet been run live.
"""

import json
import os
from datetime import datetime
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_groq import ChatGroq
from langgraph.graph import StateGraph, END

from state import GraphState, TriageResult, initial_state
from detect import load_shipments, detect
from tools.langchain_tools import INVESTIGATION_TOOLS

load_dotenv()

MODEL_NAME = "openai/gpt-oss-120b"  # migrated off Gemini, whose free tier capped at 15 req/min
MAX_INVESTIGATION_STEPS = 4  # safety cap on the tool-call loop per shipment

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
CHANGELOG_PATH = os.path.join(DATA_DIR, "day_changelog.json")
RESULTS_PATH = os.path.join(DATA_DIR, "triage_results.json")
PROGRESS_PATH = os.path.join(DATA_DIR, "run_progress.json")

# Groq's binding constraint for this model is TOKENS per minute, not
# requests: the x-ratelimit-* headers report TPM=8000 and RPD=1000 (no RPM
# ceiling low enough to matter). InMemoryRateLimiter paces requests only,
# so TPM is converted using measured usage on these exact prompt shapes --
# peak 514 tokens/request => 8000/514 ~= 15.6 req/min ceiling. 0.2 req/s
# (12/min) is ~80% of that, sized off peak rather than average because
# investigate rounds grow as tool results accumulate. max_bucket_size=1
# means no burst allowance -- every call waits its turn, so the whole run
# stays smooth rather than alternating between bursts and long stalls.
rate_limiter = InMemoryRateLimiter(requests_per_second=0.2, check_every_n_seconds=0.1, max_bucket_size=1)

llm = ChatGroq(
    model=MODEL_NAME,
    temperature=0.3,
    api_key=os.environ["GROQ_API_KEY"],
    max_retries=8,
    rate_limiter=rate_limiter,
)

# max_retries=8 above only covers the Groq SDK's own retryable
# errors (429, 5xx). It does NOT cover lower-level connection drops
# (httpx.RemoteProtocolError, ConnectError) -- that gap is what killed
# three straight batch runs. .with_retry() adds a second, broader retry
# layer on top that catches ANY exception, so a transient network drop
# gets retried instead of ending the whole run.
_RETRY_KWARGS = dict(stop_after_attempt=5, wait_exponential_jitter=True)

llm_with_tools = llm.bind_tools(INVESTIGATION_TOOLS).with_retry(**_RETRY_KWARGS)
llm_plain = llm.with_retry(**_RETRY_KWARGS)  # for draft_notification and recheck's comparison call
tools_by_name = {t.name: t for t in INVESTIGATION_TOOLS}


class SeverityDecision(BaseModel):
    severity: Literal["log_and_watch", "escalate"] = Field(
        description="escalate if the delay looks likely to worsen, affects a "
        "priority/enterprise customer, or has no clear resolution in sight; "
        "otherwise log_and_watch."
    )
    reasoning: str = Field(description="1-2 sentence justification for the severity call.")


decision_llm = llm.with_structured_output(SeverityDecision).with_retry(**_RETRY_KWARGS)


# ---------------------------------------------------------------------------
# Reusable per-shipment functions (shared with query_shipment.py)
# ---------------------------------------------------------------------------

def investigate_shipment(shipment: dict) -> tuple[str, list[str]]:
    """Full investigation for a shipment seen as a problem for the first
    time: the model chooses which tools to call, possibly across several
    rounds, until it has enough evidence."""
    system = SystemMessage(content=(
        "You are a logistics triage assistant investigating why a shipment is "
        "breaching or near-breaching its SLA. Call only the tools relevant to "
        "this shipment's situation -- don't call every tool by default. Once "
        "you have enough evidence, respond with a concise plain-text summary "
        "of what you found and stop calling tools."
    ))
    human = HumanMessage(content=(
        f"Shipment {shipment['shipment_id']}: carrier={shipment['carrier']}, "
        f"route={shipment['origin_city']} -> {shipment['destination_city']}, "
        f"status={shipment['current_status']}, sla_status={shipment['sla_status']}, "
        f"promised_delivery={shipment['promised_delivery_date']}. "
        f"Investigate why this shipment is at risk."
    ))

    messages = [system, human]
    tools_called = []
    response = None

    for _ in range(MAX_INVESTIGATION_STEPS):
        response = llm_with_tools.invoke(messages)
        messages.append(response)
        if not response.tool_calls:
            break
        for call in response.tool_calls:
            tool_fn = tools_by_name[call["name"]]
            result = tool_fn.invoke(call["args"])
            tools_called.append(call["name"])
            messages.append(ToolMessage(content=str(result), tool_call_id=call["id"], name=call["name"]))
    else:
        messages.append(HumanMessage(content="Summarize your findings now, in plain text, without calling any more tools."))
        response = llm_with_tools.invoke(messages)

    summary = response.text()
    return summary, tools_called


def recheck_shipment(shipment: dict, prior_result: dict) -> tuple[str, list[str]]:
    """Light re-check for a shipment that was ALREADY investigated and is
    still open: re-runs only the tool(s) used last time (no tool-selection
    reasoning loop), then asks the model to compare today's evidence against
    its own prior finding -- improved, unchanged, or worse. One LLM call
    instead of investigate_shipment's up-to-four, by design (this is what
    keeps daily re-checks cheap for shipments that never resolve quickly).

    Falls back to a full investigate_shipment() if there's no prior tool
    call on record (shouldn't normally happen, but keeps this robust).
    """
    prior_tools = prior_result.get("tools_called") or []
    if not prior_tools:
        return investigate_shipment(shipment)

    tool_outputs = []
    for name in dict.fromkeys(prior_tools):  # de-dupe, keep original order
        tool_fn = tools_by_name.get(name)
        if tool_fn is None:
            continue
        result = tool_fn.invoke({"shipment_id": shipment["shipment_id"]})
        tool_outputs.append(f"{name}: {result}")

    system = SystemMessage(content=(
        "You are re-checking a shipment that was already investigated and "
        "found to be at risk. Compare today's tool results against your "
        "prior finding below and report, in plain text, whether the "
        "situation has improved, stayed the same, or gotten worse -- and "
        "why. Be concise."
    ))
    human = HumanMessage(content=(
        f"Shipment {shipment['shipment_id']} ({shipment['sla_status']}).\n"
        f"Prior finding: {prior_result['investigation_summary']}\n\n"
        f"Today's re-check results:\n" + "\n".join(tool_outputs)
    ))

    response = llm_plain.invoke([system, human])
    summary = response.text()
    return summary, list(dict.fromkeys(prior_tools))


def draft_notification(shipment: dict, summary: str) -> str:
    prompt = (
        f"Draft a short, professional internal notification (for human review "
        f"before sending, not sent automatically) about shipment "
        f"{shipment['shipment_id']} being delayed. Customer tier: "
        f"{shipment['customer_tier']}. Reason for delay: {summary}\n"
        "3-4 sentences, no subject line."
    )
    return llm_plain.invoke(prompt).text()


def decide_shipment(shipment: dict, summary: str, tools_called: list[str]) -> TriageResult:
    prompt = (
        f"Shipment {shipment['shipment_id']} (customer tier: "
        f"{shipment['customer_tier']}, sla_status: {shipment['sla_status']}).\n"
        f"Investigation findings: {summary}\n\n"
        "Decide whether this should be escalated now or logged and monitored."
    )
    decision = decision_llm.invoke(prompt)

    notification_draft = None
    if decision.severity == "escalate":
        notification_draft = draft_notification(shipment, summary)

    result: TriageResult = {
        "shipment_id": shipment["shipment_id"],
        "sla_status": shipment["sla_status"],
        "investigation_summary": summary,
        "tools_called": tools_called,
        "severity": decision.severity,
        "reasoning": decision.reasoning,
        "notification_draft": notification_draft,
        "is_recheck": False,  # overwritten by decide_node/callers where relevant
    }
    return result


# ---------------------------------------------------------------------------
# Graph nodes
# ---------------------------------------------------------------------------

def monitor_node(state: GraphState) -> dict:
    return {"all_shipments": load_shipments()}


def detect_node(state: GraphState) -> dict:
    flagged = detect(state["all_shipments"])
    flagged_by_id = {f["shipment_id"]: f for f in flagged}

    changelog = None
    if os.path.exists(CHANGELOG_PATH):
        with open(CHANGELOG_PATH) as f:
            changelog = json.load(f)

    prior_results = {}
    if os.path.exists(RESULTS_PATH):
        with open(RESULTS_PATH) as f:
            prior_results = json.load(f)

    worklist = []
    resolved_ids = []

    if changelog is not None:
        for sid in changelog.get("newly_flagged", []):
            if sid in flagged_by_id:
                worklist.append({**flagged_by_id[sid], "is_recheck": False, "prior_result": None})
        for sid in changelog.get("still_open", []):
            if sid not in flagged_by_id:
                continue
            prior = prior_results.get(sid)
            if prior:
                worklist.append({**flagged_by_id[sid], "is_recheck": True, "prior_result": prior})
            else:
                worklist.append({**flagged_by_id[sid], "is_recheck": False, "prior_result": None})
        resolved_ids = changelog.get("resolved", [])

        seen_ids = {item["shipment_id"] for item in worklist}
        for sid, f in flagged_by_id.items():
            if sid not in seen_ids:
                worklist.append({**f, "is_recheck": False, "prior_result": None})
    else:
        worklist = [{**f, "is_recheck": False, "prior_result": None} for f in flagged]

    total_flagged = len(worklist)

    with open(PROGRESS_PATH, "w") as f:
        json.dump([], f)

    return {
        "flagged_shipments": worklist,
        "current_index": 0,
        "triage_results": [],
        "resolved_ids": resolved_ids,
        "total_flagged": total_flagged,
    }


def investigate_node(state: GraphState) -> dict:
    item = state["flagged_shipments"][state["current_index"]]
    if item["is_recheck"]:
        summary, tools_called = recheck_shipment(item, item["prior_result"])
    else:
        summary, tools_called = investigate_shipment(item)
    return {
        "current_investigation_summary": summary,
        "current_tools_called": tools_called,
    }


def _append_progress(result: dict) -> None:
    """Appends one shipment's finished result to run_progress.json as soon
    as it's ready -- so if the run crashes, completed work is still on
    disk instead of discarded entirely. Not auto-resumed from yet (that
    needs dedup logic); for now it's a safety net you can inspect by hand
    after a crash."""
    progress = []
    if os.path.exists(PROGRESS_PATH):
        with open(PROGRESS_PATH) as f:
            progress = json.load(f)
    progress.append(result)
    with open(PROGRESS_PATH, "w") as f:
        json.dump(progress, f, indent=2)


def decide_node(state: GraphState) -> dict:
    item = state["flagged_shipments"][state["current_index"]]
    result = decide_shipment(item, state["current_investigation_summary"], state["current_tools_called"])
    result["is_recheck"] = item["is_recheck"]
    _append_progress(result)
    return {
        "triage_results": state["triage_results"] + [result],
        "current_index": state["current_index"] + 1,
    }


def act_node(state: GraphState) -> dict:
    results = state["triage_results"]
    new_results = [r for r in results if not r["is_recheck"]]
    recheck_results = [r for r in results if r["is_recheck"]]
    escalated = [r for r in results if r["severity"] == "escalate"]
    watching = [r for r in results if r["severity"] == "log_and_watch"]

    prior_results = {}
    if os.path.exists(RESULTS_PATH):
        with open(RESULTS_PATH) as f:
            prior_results = json.load(f)

    lines = [f"# Daily SLA Triage Report — {datetime.now().date().isoformat()}", ""]
    total_flagged = state.get("total_flagged", len(results))
    if total_flagged > len(results):
        lines.append(
            f"{total_flagged} shipments flagged today; {len(results)} processed this run "
            f"({len(new_results)} newly flagged, {len(recheck_results)} re-checked) due to "
            f"the per-run cap. The remaining {total_flagged - len(results)} stay flagged and "
            f"will be picked up on a future run. {len(escalated)} escalated, "
            f"{len(watching)} logged for monitoring. "
            f"{len(state['resolved_ids'])} resolved since the last check.\n"
        )
    else:
        lines.append(
            f"{len(results)} shipments processed ({len(new_results)} newly flagged, "
            f"{len(recheck_results)} re-checked). {len(escalated)} escalated, "
            f"{len(watching)} logged for monitoring. "
            f"{len(state['resolved_ids'])} resolved since the last check.\n"
        )

    if escalated:
        lines.append("## Escalated\n")
        for r in escalated:
            tag = "re-check" if r["is_recheck"] else "new"
            lines.append(f"### {r['shipment_id']} ({r['sla_status']}, {tag})")
            lines.append(f"- Root cause: {r['investigation_summary']}")
            lines.append(f"- Reasoning: {r['reasoning']}")
            lines.append(f"- Tools consulted: {', '.join(r['tools_called']) or 'none'}")
            lines.append(f"- Drafted notification: {r['notification_draft']}\n")

    if watching:
        lines.append("## Logged for monitoring\n")
        for r in watching:
            tag = "re-check" if r["is_recheck"] else "new"
            lines.append(f"- {r['shipment_id']} ({r['sla_status']}, {tag}): {r['reasoning']}")

    if state["resolved_ids"]:
        lines.append("\n## Resolved since last check\n")
        for sid in state["resolved_ids"]:
            prior = prior_results.get(sid)
            if prior:
                lines.append(f"- {sid}: was {prior['severity']} (\"{prior['investigation_summary']}\") -- now resolved.")
            else:
                lines.append(f"- {sid}: resolved.")

    report = "\n".join(lines)

    # encoding="utf-8" is required: Windows defaults text writes to cp1252,
    # and the model emits characters outside it (e.g. U+2011 non-breaking
    # hyphen), which crashed act_node after a full run had completed.
    with open(os.path.join(DATA_DIR, "triage_report.md"), "w", encoding="utf-8") as f:
        f.write(report)

    results_by_id = {r["shipment_id"]: r for r in results}
    with open(RESULTS_PATH, "w") as f:
        json.dump(results_by_id, f, indent=2)

    return {"report": report}


# ---------------------------------------------------------------------------
# Graph assembly
# ---------------------------------------------------------------------------

def has_flagged_shipments(state: GraphState) -> str:
    return "investigate" if state["flagged_shipments"] else "act"


def has_more_shipments(state: GraphState) -> str:
    return "continue" if state["current_index"] < len(state["flagged_shipments"]) else "done"


def build_graph():
    workflow = StateGraph(GraphState)
    workflow.add_node("monitor", monitor_node)
    workflow.add_node("detect", detect_node)
    workflow.add_node("investigate", investigate_node)
    workflow.add_node("decide", decide_node)
    workflow.add_node("act", act_node)

    workflow.set_entry_point("monitor")
    workflow.add_edge("monitor", "detect")
    workflow.add_conditional_edges("detect", has_flagged_shipments, {"investigate": "investigate", "act": "act"})
    workflow.add_edge("investigate", "decide")
    workflow.add_conditional_edges("decide", has_more_shipments, {"continue": "investigate", "done": "act"})
    workflow.add_edge("act", END)

    return workflow.compile()


if __name__ == "__main__":
    graph = build_graph()
    final_state = graph.invoke(initial_state())
    print(final_state["report"])
