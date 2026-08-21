# Logistics SLA Triage Agent (Project 2)

An agent that monitors shipments, detects SLA breaches/near-breaches, investigates
the root cause via tool calls, and produces a triage report -- automating the manual
coordinator workflow from the Transcend internship.

## Pipeline
monitor -> detect -> investigate -> decide -> act

## Status
- [x] Synthetic shipment dataset generator (`src/generate_shipments.py`)
- [x] Deterministic SLA breach detection (`src/detect.py`)
- [x] Mock investigation tools (`src/tools/mock_tools.py`, LangChain-wrapped in `src/tools/langchain_tools.py`)
- [x] LangGraph state schema (`src/state.py`)
- [x] Full graph: monitor -> detect -> investigate -> decide -> act (`src/graph.py`)
- [ ] **Not yet run against a live API** -- written with no network access.
      Run `src/test_connection.py` first, then `src/graph.py`, and check the
      warning comment at the top of `graph.py` for the 3 things most likely
      to need a small fix once it's actually running.
- [ ] Report/dashboard UI layer (stretch goal, once the core loop is confirmed working)

## Setup
1. `python3 -m venv venv && source venv/bin/activate`
2. `pip install -r requirements.txt`
3. `cp .env.example .env` and add your Gemini API key
4. `python3 src/generate_shipments.py` to (re)generate the dataset
5. `python3 src/detect.py` to sanity-check the detect step
6. `python3 src/test_connection.py` to confirm your API key + packages actually work

## Data design note
`data/ground_truth.csv` holds the hidden true cause of each flagged shipment's
delay. The agent must never read this file directly -- it exists only so you
can grade whether `investigate`'s tool calls converge on the correct root cause.
