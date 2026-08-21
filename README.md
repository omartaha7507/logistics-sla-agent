# Logistics SLA Triage Agent (Project 2)

An agent that monitors shipments, detects SLA breaches/near-breaches, investigates
the root cause via tool calls, and produces a triage report -- automating the manual
coordinator workflow from the Transcend internship.

Runs on **Groq** (`openai/gpt-oss-120b`) via LangGraph.

## Pipeline
monitor -> detect -> investigate/re-check -> decide -> act

Shipments seen as a problem for the first time get a **full investigation**: the
model picks which tools to call, across up to four rounds, until it has enough
evidence. Shipments that were already open at the last check get a cheaper
**re-check** instead -- it replays only the tools used last time and asks the model
to compare today's evidence against its own prior finding (improved / unchanged /
worse), which is one LLM call rather than four.

## Status
- [x] Synthetic shipment dataset generator (`src/generate_shipments.py`)
- [x] Deterministic SLA breach detection (`src/detect.py`)
- [x] Mock investigation tools (`src/tools/mock_tools.py`, LangChain-wrapped in `src/tools/langchain_tools.py`)
- [x] LangGraph state schema (`src/state.py`)
- [x] Full graph: monitor -> detect -> investigate -> decide -> act (`src/graph.py`)
- [x] **Confirmed running end-to-end against the live API** -- full batches complete
      with zero rate-limit or connection errors, on both fresh investigations and
      the re-check path.
- [x] Persistent day-over-day fleet simulation (`src/advance_day.py`) -- mutates an
      existing fleet rather than regenerating it, so problems open, persist, and
      resolve across days, and `data/day_changelog.json` records what changed.
- [x] Results dashboard (`src/generate_dashboard.py`) -- self-contained HTML written
      to `data/dashboard.html`, with summary stats, filter tabs, and expandable
      per-shipment detail. No server needed; just open the file.

## Setup
1. `python3 -m venv venv && source venv/bin/activate`
   (Windows: `python -m venv venv && .\venv\Scripts\Activate.ps1`)
2. `pip install -r requirements.txt`
3. `cp .env.example .env` and add your Groq API key -- get one at
   [console.groq.com](https://console.groq.com/keys). Only `GROQ_API_KEY` is used.
4. `python3 src/test_connection.py` to confirm your API key + packages actually work

## Running a day
1. `python3 src/advance_day.py` -- advances the fleet one simulated day. The first
   run bootstraps a fresh fleet (day 1); every run after that mutates the existing
   one, resolving some open problems and opening new ones.
2. `python3 src/graph.py` -- runs the batch over everything flagged today, writing
   `data/triage_report.md` and caching results to `data/triage_results.json`. That
   cache is what lets the next day's run take the re-check path.
3. `python3 src/generate_dashboard.py` -- renders `data/dashboard.html` from the
   current results.

`python3 src/detect.py` sanity-checks the detect step on its own without calling
the API.

## Rate limiting
Groq's binding constraint for this model is **tokens** per minute, not requests:
TPM=8000 and RPD=1000. `graph.py` paces itself with an `InMemoryRateLimiter` at
0.2 req/s (~12/min), derived from measured peak usage of ~514 tokens/request --
roughly 80% of the resulting ceiling, leaving margin. Each finished shipment is
also appended to `data/run_progress.json` as it completes, so a mid-run failure
doesn't discard work already done.

## Data design note
`data/ground_truth.csv` holds the hidden true cause of each flagged shipment's
delay. The agent must never read this file directly -- it exists only so you
can grade whether `investigate`'s tool calls converge on the correct root cause.

Everything in `data/` is generated output and is gitignored; regenerate it with the
scripts above.
