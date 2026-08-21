"""
Generates a self-contained results dashboard from the current data files --
no server needed, just open the output file in a browser.

Reads:
  data/shipments.csv       -- full fleet (for on-time counts + route/carrier context)
  data/triage_results.json -- investigation results for currently open shipments
  data/day_changelog.json  -- new / still_open / resolved lists (optional)
  data/current_day.json    -- day number + date (optional)
  data/ground_truth.csv    -- hidden true causes (optional, shown only behind a
                              toggle, off by default -- this is YOUR verification
                              aid, not something the agent ever sees)

Writes:
  data/dashboard.html

Usage:
    python3 src/generate_dashboard.py
"""

import csv
import json
import os
import re

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")


def _markdown_bold_to_html(text):
    if not text:
        return text
    return re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', text)


def _read_csv(name):
    path = os.path.join(DATA_DIR, name)
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def _read_json(name, default):
    path = os.path.join(DATA_DIR, name)
    if not os.path.exists(path):
        return default
    with open(path) as f:
        return json.load(f)


def build_data():
    shipments = {s["shipment_id"]: s for s in _read_csv("shipments.csv")}
    results = _read_json("triage_results.json", {})
    changelog = _read_json("day_changelog.json", None)
    current_day = _read_json("current_day.json", {"day": None, "today": None})
    ground_truth = {g["shipment_id"]: g for g in _read_csv("ground_truth.csv")}

    resolved_ids = changelog.get("resolved", []) if changelog else []
    newly_flagged_ids = set(changelog.get("newly_flagged", [])) if changelog else set()

    rows = []
    for sid, result in results.items():
        s = shipments.get(sid, {})
        gt = ground_truth.get(sid, {})
        rows.append({
            "id": sid,
            "carrier": s.get("carrier", ""),
            "origin": s.get("origin_city", ""),
            "destination": s.get("destination_city", ""),
            "tier": s.get("customer_tier", ""),
            "sla_status": result.get("sla_status", ""),
            "severity": result.get("severity", ""),
            "is_recheck": bool(result.get("is_recheck")),
            "is_new_today": sid in newly_flagged_ids,
            "summary": _markdown_bold_to_html(result.get("investigation_summary", "")),
            "reasoning": _markdown_bold_to_html(result.get("reasoning", "")),
            "tools": result.get("tools_called", []),
            "notification": _markdown_bold_to_html(result.get("notification_draft")),
            "true_cause": gt.get("true_cause", ""),
        })
    rows.sort(key=lambda r: (r["severity"] != "escalate", r["id"]))

    resolved_rows = []
    for sid in resolved_ids:
        s = shipments.get(sid, {})
        resolved_rows.append({
            "id": sid,
            "carrier": s.get("carrier", ""),
            "origin": s.get("origin_city", ""),
            "destination": s.get("destination_city", ""),
        })

    on_time = sum(1 for s in shipments.values() if s.get("current_status") == "delivered")
    escalated = sum(1 for r in rows if r["severity"] == "escalate")
    watching = sum(1 for r in rows if r["severity"] == "log_and_watch")

    return {
        "day": current_day.get("day"),
        "date": current_day.get("today"),
        "total_shipments": len(shipments),
        "on_time": on_time,
        "flagged": len(rows),
        "escalated": escalated,
        "watching": watching,
        "resolved_today": len(resolved_rows),
        "new_today": len(newly_flagged_ids),
        "rechecked_today": sum(1 for r in rows if r["is_recheck"]),
        "rows": rows,
        "resolved": resolved_rows,
    }


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>SLA Triage Dashboard{day_suffix}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Oswald:wght@500;600;700&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
  :root {{
    --bg: #12151C;
    --surface: #1B2029;
    --surface-2: #232A36;
    --border: #2C3441;
    --text: #F0F2F5;
    --text-muted: #8B95A6;
    --red: #E8484F;
    --amber: #E8A93C;
    --green: #4CAF6D;
    --blue: #5B8DEF;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: 'IBM Plex Sans', system-ui, sans-serif;
    -webkit-font-smoothing: antialiased;
  }}
  .wrap {{ max-width: 920px; margin: 0 auto; padding: 32px 20px 80px; }}

  header.top {{
    display: flex; justify-content: space-between; align-items: baseline;
    flex-wrap: wrap; gap: 12px 24px;
    border-bottom: 1px solid var(--border);
    padding-bottom: 20px; margin-bottom: 4px;
  }}
  .day-label {{
    font-family: 'Oswald', sans-serif; font-weight: 600;
    font-size: 28px; letter-spacing: 0.02em; text-transform: uppercase;
  }}
  .date-label {{ color: var(--text-muted); font-family: 'IBM Plex Mono', monospace; font-size: 14px; }}

  .stats {{ display: flex; flex-wrap: wrap; gap: 20px 28px; padding: 18px 0 22px; }}
  .stat {{ display: flex; flex-direction: column; gap: 2px; min-width: 88px; margin-right: 8px; }}
  .stat .n {{ font-family: 'Oswald', sans-serif; font-size: 22px; font-weight: 600; }}
  .stat .l {{ font-size: 12px; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.04em; }}
  .stat.red .n {{ color: var(--red); }}
  .stat.amber .n {{ color: var(--amber); }}
  .stat.green .n {{ color: var(--green); }}

  .changelog {{
    font-family: 'IBM Plex Mono', monospace; font-size: 13px; color: var(--text-muted);
    padding-bottom: 20px;
  }}
  .changelog b {{ color: var(--text); font-weight: 500; }}

  .tabs {{ display: flex; gap: 6px; margin-bottom: 16px; flex-wrap: wrap; }}
  .tab {{
    background: var(--surface); border: 1px solid var(--border); color: var(--text-muted);
    padding: 7px 14px; border-radius: 100px; font-size: 13px; cursor: pointer;
    font-family: 'IBM Plex Sans', sans-serif; transition: all 0.15s ease;
  }}
  .tab:hover {{ color: var(--text); border-color: #3A4453; }}
  .tab.active {{ background: var(--blue); border-color: var(--blue); color: white; }}

  .toggle-row {{ display: flex; justify-content: flex-end; margin-bottom: 12px; }}
  .toggle {{
    font-size: 12px; color: var(--text-muted); cursor: pointer; user-select: none;
    display: flex; align-items: center; gap: 6px;
  }}
  .toggle input {{ accent-color: var(--blue); }}

  .row {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
    margin-bottom: 8px; overflow: hidden; transition: border-color 0.15s ease;
  }}
  .row:hover {{ border-color: #3A4453; }}
  .row-head {{
    display: flex; align-items: center; gap: 14px; padding: 13px 16px; cursor: pointer;
  }}
  .signal {{
    width: 11px; height: 11px; border-radius: 50%; flex-shrink: 0;
  }}
  .signal.red {{ background: var(--red); box-shadow: 0 0 8px 1px rgba(232,72,79,0.55); }}
  .signal.amber {{ background: var(--amber); }}
  .signal.green {{ background: var(--green); }}

  .rid {{ font-family: 'IBM Plex Mono', monospace; font-size: 13px; color: var(--text); min-width: 128px; }}
  .route {{ font-size: 13px; color: var(--text-muted); flex: 1; min-width: 140px; }}
  .chip {{
    font-size: 11px; padding: 3px 9px; border-radius: 100px; border: 1px solid var(--border);
    color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.03em; white-space: nowrap;
  }}
  .chip.tier-enterprise {{ border-color: var(--blue); color: var(--blue); }}
  .chip.tier-priority {{ border-color: var(--amber); color: var(--amber); }}
  .chip.tag-new {{ background: var(--blue); border-color: var(--blue); color: white; }}
  .chip.tag-recheck {{ color: var(--text-muted); }}

  .chevron {{ color: var(--text-muted); font-size: 12px; transition: transform 0.15s ease; }}
  .row.open .chevron {{ transform: rotate(90deg); }}

  .row-body {{ display: none; padding: 4px 16px 18px 41px; border-top: 1px solid var(--border); }}
  .row.open .row-body {{ display: block; }}
  .field {{ margin-top: 12px; }}
  .field .k {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-muted); margin-bottom: 4px; }}
  .field .v {{ font-size: 14px; line-height: 1.55; }}
  .tools {{ display: flex; gap: 6px; flex-wrap: wrap; margin-top: 4px; }}
  .tool-chip {{
    font-family: 'IBM Plex Mono', monospace; font-size: 11px; background: var(--surface-2);
    border: 1px solid var(--border); padding: 3px 8px; border-radius: 5px; color: var(--text-muted);
  }}
  .notif {{
    margin-top: 6px; padding: 12px 14px; background: var(--surface-2); border-left: 2px solid var(--amber);
    border-radius: 4px; font-size: 13px; line-height: 1.55; color: var(--text);
  }}
  .ref {{ display: none; }}
  .ref.show {{ display: block; }}
  .ref .v {{ color: var(--green); font-family: 'IBM Plex Mono', monospace; font-size: 13px; }}

  .resolved-section {{ margin-top: 28px; }}
  .resolved-section h2 {{
    font-family: 'Oswald', sans-serif; font-size: 15px; text-transform: uppercase;
    letter-spacing: 0.04em; color: var(--text-muted); font-weight: 500; margin: 0 0 10px;
  }}
  .resolved-row {{
    display: flex; align-items: center; gap: 12px; padding: 10px 16px;
    background: var(--surface); border: 1px solid var(--border); border-radius: 8px;
    margin-bottom: 6px; opacity: 0.7;
  }}
  .resolved-row .check {{ color: var(--green); font-size: 14px; }}

  .empty {{ color: var(--text-muted); font-size: 14px; padding: 30px 0; text-align: center; }}

  @media (max-width: 560px) {{
    .route {{ display: none; }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <header class="top">
    <div class="day-label">{day_label}</div>
    <div class="date-label">{date_label}</div>
  </header>

  <div class="stats">
    <div class="stat"><div class="n">{total_shipments}</div><div class="l">Fleet</div></div>
    <div class="stat green"><div class="n">{on_time}</div><div class="l">On time</div></div>
    <div class="stat red"><div class="n">{escalated}</div><div class="l">Escalated</div></div>
    <div class="stat amber"><div class="n">{watching}</div><div class="l">Monitoring</div></div>
    <div class="stat"><div class="n">{resolved_today}</div><div class="l">Resolved today</div></div>
  </div>

  <div class="changelog"><b>+{new_today}</b> new &nbsp;&middot;&nbsp; <b>{rechecked_today}</b> re-checked &nbsp;&middot;&nbsp; <b>{resolved_today}</b> resolved since last check</div>

  <div class="toggle-row">
    <label class="toggle"><input type="checkbox" id="refToggle" onchange="toggleRef()"> Show internal reference (hidden from agent)</label>
  </div>

  <div class="tabs">
    <div class="tab active" data-filter="all" onclick="setFilter('all', this)">All ({flagged})</div>
    <div class="tab" data-filter="escalate" onclick="setFilter('escalate', this)">Escalated ({escalated})</div>
    <div class="tab" data-filter="log_and_watch" onclick="setFilter('log_and_watch', this)">Monitoring ({watching})</div>
  </div>

  <div id="rows"></div>

  <div class="resolved-section">
    <h2>Resolved since last check</h2>
    <div id="resolved"></div>
  </div>
</div>

<script>
const DATA = {data_json};

function sevIcon(sev) {{
  if (sev === 'escalate') return 'red';
  if (sev === 'log_and_watch') return 'amber';
  return 'green';
}}

function renderRows(filter) {{
  const container = document.getElementById('rows');
  const filtered = DATA.rows.filter(r => filter === 'all' || r.severity === filter);
  if (filtered.length === 0) {{
    container.innerHTML = '<div class="empty">Nothing here.</div>';
    return;
  }}
  container.innerHTML = filtered.map((r, i) => {{
    const tierChip = r.tier && r.tier !== 'standard' ? `<span class="chip tier-${{r.tier}}">${{r.tier}}</span>` : '';
    const tagChip = r.is_new_today ? '<span class="chip tag-new">new</span>' : (r.is_recheck ? '<span class="chip tag-recheck">re-check</span>' : '');
    const toolsHtml = r.tools.map(t => `<span class="tool-chip">${{t}}</span>`).join('');
    const notifHtml = r.notification ? `<div class="field"><div class="k">Drafted notification</div><div class="notif">${{r.notification}}</div></div>` : '';
    const refHtml = r.true_cause ? `<div class="field ref"><div class="k">Internal reference (hidden from agent)</div><div class="v">${{r.true_cause}}</div></div>` : '';
    return `
      <div class="row" id="row-${{i}}">
        <div class="row-head" onclick="toggleRow(${{i}})">
          <span class="signal ${{sevIcon(r.severity)}}"></span>
          <span class="rid">${{r.id}}</span>
          <span class="route">${{r.origin}} &rarr; ${{r.destination}} &middot; ${{r.carrier}}</span>
          ${{tierChip}}
          ${{tagChip}}
          <span class="chevron">&#9656;</span>
        </div>
        <div class="row-body">
          <div class="field"><div class="k">Root cause</div><div class="v">${{r.summary}}</div></div>
          <div class="field"><div class="k">Reasoning</div><div class="v">${{r.reasoning}}</div></div>
          <div class="field"><div class="k">Tools consulted</div><div class="tools">${{toolsHtml || '<span class="tool-chip">none</span>'}}</div></div>
          ${{notifHtml}}
          ${{refHtml}}
        </div>
      </div>`;
  }}).join('');
  applyRefToggle();
}}

function renderResolved() {{
  const container = document.getElementById('resolved');
  if (DATA.resolved.length === 0) {{
    container.innerHTML = '<div class="empty">Nothing resolved since the last check.</div>';
    return;
  }}
  container.innerHTML = DATA.resolved.map(r => `
    <div class="resolved-row">
      <span class="check">&#10003;</span>
      <span class="rid">${{r.id}}</span>
      <span class="route">${{r.origin}} &rarr; ${{r.destination}} &middot; ${{r.carrier}}</span>
    </div>`).join('');
}}

function toggleRow(i) {{
  document.getElementById('row-' + i).classList.toggle('open');
}}

let currentFilter = 'all';
function setFilter(filter, el) {{
  currentFilter = filter;
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  el.classList.add('active');
  renderRows(filter);
}}

function toggleRef() {{ applyRefToggle(); }}
function applyRefToggle() {{
  const show = document.getElementById('refToggle').checked;
  document.querySelectorAll('.ref').forEach(el => el.classList.toggle('show', show));
}}

renderRows('all');
renderResolved();
</script>
</body>
</html>
"""


def render(data: dict) -> str:
    day_label = f"Day {data['day']}" if data["day"] is not None else "SLA Triage"
    date_label = data["date"] or ""
    day_suffix = f" — Day {data['day']}" if data["day"] is not None else ""
    return TEMPLATE.format(
        day_label=day_label,
        date_label=date_label,
        day_suffix=day_suffix,
        total_shipments=data["total_shipments"],
        on_time=data["on_time"],
        escalated=data["escalated"],
        watching=data["watching"],
        resolved_today=data["resolved_today"],
        new_today=data["new_today"],
        rechecked_today=data["rechecked_today"],
        flagged=data["flagged"],
        data_json=json.dumps({"rows": data["rows"], "resolved": data["resolved"]}),
    )


def main():
    data = build_data()
    html = render(data)
    out_path = os.path.join(DATA_DIR, "dashboard.html")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Dashboard written to {out_path}")
    print(f"Day {data['day']}: {data['flagged']} flagged ({data['escalated']} escalated, "
          f"{data['watching']} monitoring), {data['resolved_today']} resolved today")


if __name__ == "__main__":
    main()
