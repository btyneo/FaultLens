# demo/app.py
"""FaultLens demo: ask a question, see the answer first, then the evidence behind it.

Run from the project root:  streamlit run demo/app.py
Every number on this page comes from agents/pipeline.py; the demo never reimplements logic.
"""
import base64
import html
import json
import sys
from datetime import datetime
from pathlib import Path

# make the project root importable (streamlit runs this file from inside demo/)
DEMO_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(DEMO_DIR.parent))

import altair as alt
import pandas as pd
import streamlit as st

from agents.pipeline import start, decide, evidence
from data.graph import component_graph, sensor_to_subsystem
from agents.diagnosis import failure_signatures, system_patterns

LOGO = DEMO_DIR / "assets" / "logo.png"
CSS = DEMO_DIR / "style.css"
EVAL_RESULTS = DEMO_DIR.parent / "eval" / "results" / "pipeline.json"
NAVY, BLUE, AMBER, MIST = "#0B2A5B", "#23508A", "#FF9500", "#E8EDF5"

EXAMPLES = {
    "Leak · 18 Apr 2020": "Were there any air leaks on April 18, 2020?",
    "Leak · 5–7 Jun 2020": "What happened between 2020-06-05 10:00 and 2020-06-07 14:30?",
    "Leading question · 18 Apr": "Is the motor ok on April 18, 2020?",
    "Healthy · 15 Aug 2020": "Any faults on August 15, 2020?",
    "Last 24 hours": "Anything in the last 24 hours?",
    "No data · 2021": "Any issues on January 5, 2021?",
}
DEFAULT_Q = EXAMPLES["Leak · 18 Apr 2020"]

st.set_page_config(page_title="FaultLens", page_icon=str(LOGO), layout="wide")
st.markdown(f"<style>{CSS.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)

esc = lambda v: html.escape(str(v))


def fmt_time(iso: str | None) -> str:
    return pd.Timestamp(iso).strftime("%d %b %Y, %H:%M") if iso else "–"


# ---------- state ----------
st.session_state.setdefault("question", DEFAULT_Q)
st.session_state.setdefault("decision", None)
st.session_state.setdefault("history", [])
st.session_state.setdefault("run_now", "stages" not in st.session_state)  # open mid-use: run the default once

url_q = st.query_params.get("q")  # shareable links: ?q=<question> runs that question once
if url_q and st.session_state.get("url_q_done") != url_q:
    st.session_state.question = url_q
    st.session_state.url_q_done = url_q
    st.session_state.run_now = True


def pick_example():
    label = st.session_state.get("example")
    if label:
        st.session_state.question = EXAMPLES[label]
        st.session_state.run_now = True


# ---------- header ----------
logo_b64 = base64.b64encode(LOGO.read_bytes()).decode()
st.markdown(
    f"""<div class="fl-top">
          <img src="data:image/png;base64,{logo_b64}" alt="">
          <div><h1>FaultLens</h1>
          <p>Ask about the metro train's air production unit. Six agents find the window, read the sensors,
          flag what's abnormal, trace it through the component graph and draft an action for you to approve.</p></div>
        </div>""",
    unsafe_allow_html=True,
)

with st.container(key="ask"):
    col_q, col_btn = st.columns([6, 1], vertical_alignment="bottom")
    col_q.text_input("Question", key="question", label_visibility="collapsed",
                     placeholder="e.g. Were there any air leaks on April 18, 2020?")
    run_clicked = col_btn.button("Diagnose", type="primary", width="stretch")
    st.pills("Examples", list(EXAMPLES), key="example", on_change=pick_example, label_visibility="collapsed")

if run_clicked or st.session_state.run_now:
    st.session_state.run_now = False
    with st.spinner("Running the pipeline… the first run loads 1.5 million rows"):
        st.session_state.stages = start(st.session_state.question)  # pauses at the approval step
        st.session_state.asked = st.session_state.question
    st.session_state.decision = None

stages = st.session_state.stages
d = stages["diagnosis"]
flags = stages["flags"]
rows = stages["data_shape"][0]
tw = stages["parsed"]["time_window"]
state = "nodata" if rows == 0 else ("clear" if d.subsystem == "None" else "alert")

# ---------- 1. the answer ----------
col_v, col_a = st.columns([3, 2], gap="medium")
with col_v:
    if state == "nodata":
        st.markdown(
            f"""<div class="fl-verdict nodata"><div class="tag">No data</div>
                <h2>Nothing recorded in this window</h2>
                <p>{fmt_time(tw['start'])} → {fmt_time(tw['end'])}. MetroPT-3 covers 1 Feb – 1 Sep 2020.</p></div>""",
            unsafe_allow_html=True)
    elif state == "clear":
        st.markdown(
            f"""<div class="fl-verdict clear"><div class="tag">No anomaly</div>
                <h2>All sensors within their healthy range</h2>
                <p>{rows:,} readings from {fmt_time(stages['retrieved_start'])} to {fmt_time(stages['retrieved_end'])}
                stayed under every calibrated threshold.</p></div>""",
            unsafe_allow_html=True)
    else:
        sensors = sorted({f.sensor for f in flags})
        mismatch = ""
        if stages["matches_subsystem_asked_about"] is False:
            mismatch = (f'<p class="warn">You asked about the <b>{esc(stages["parsed"]["subsystem"])}</b>; '
                        f'the evidence points to the <b>{esc(d.subsystem)}</b>. The question never steers the diagnosis.</p>')
        st.markdown(
            f"""<div class="fl-verdict alert"><div class="tag">Anomaly detected</div>
                <h2>{esc(d.likely_failure.capitalize())} <span>in the {esc(d.subsystem)}</span></h2>
                <div class="conf"><div class="track"><i style="width:{d.confidence * 100:.0f}%"></i></div>
                <b>{d.confidence:.0%}</b> confidence</div>
                <p>{len(flags)} flagged half-hours on {', '.join(map(esc, sensors))}, between
                {fmt_time(flags[0].timestamp)} and {fmt_time(flags[-1].timestamp)}.</p>{mismatch}</div>""",
            unsafe_allow_html=True)

with col_a:
    with st.container(key="act"):
        if state == "nodata":
            st.markdown('<div class="fl-label">Recommendation</div><p class="fl-rec">Nothing to recommend: '
                        'pick a date between February and September 2020.</p>', unsafe_allow_html=True)
        else:
            st.markdown(f'<div class="fl-label">Draft recommendation</div><p class="fl-rec">{esc(stages["recommendation"])}</p>',
                        unsafe_allow_html=True)
            dec = st.session_state.decision
            if dec is None:
                note = st.text_input("Note for the log (optional)", placeholder="e.g. checked with the maintenance team")
                c1, c2 = st.columns(2)
                ok = c1.button("Approve", type="primary", width="stretch")
                no = c2.button("Reject", width="stretch")
                if ok or no:
                    decide(stages["thread_id"], approved=bool(ok), note=note)  # resumes the paused LangGraph run
                    st.session_state.decision = {"status": "approved" if ok else "rejected", "note": note,
                                                 "time": datetime.now().strftime("%H:%M")}
                    st.session_state.history.insert(0, {
                        "time": st.session_state.decision["time"], "question": st.session_state.asked,
                        "diagnosis": "no anomaly" if state == "clear" else f"{d.likely_failure} ({d.subsystem})",
                        "decision": st.session_state.decision["status"]})
                    st.rerun()
                st.markdown('<p class="fl-small">Nothing is final until a person decides.</p>', unsafe_allow_html=True)
            else:
                word = "Approved" if dec["status"] == "approved" else "Rejected: discarded, nothing is final"
                extra = f" · “{esc(dec['note'])}”" if dec["note"] else ""
                st.markdown(f'<div class="fl-decided {dec["status"]}">{word} at {dec["time"]}{extra}</div>',
                            unsafe_allow_html=True)

# ---------- 2. reasoning trace ----------
asked = stages["parsed"]["subsystem"] or "none named"
phrase = tw.get("matched_phrase") or "no date found → last 24 h"
n_sensors = len({f.sensor for f in flags})
trace = [
    ("Router", f"{fmt_time(tw['start'])} → {fmt_time(tw['end'])}", f"from “{phrase}” · asked about: {asked}"),
    ("Retrieval", f"{rows:,} rows", f"{stages['data_shape'][1]} sensors, 10-second readings"),
    ("Detection", f"{len(flags)} flags" if rows else "skipped", f"on {n_sensors} sensor{'s' if n_sensors != 1 else ''} · 30-min means vs healthy Feb–Mar, plus nonstop-load check" if rows else "no rows to score"),
    ("Graph diagnosis", "no anomaly" if state != "alert" else d.subsystem, "–" if state != "alert" else f"{d.likely_failure} · {d.confidence:.0%}"),
    ("Recommendation", "drafted" if stages["recommendation"] else "skipped", "wording scales with confidence" if stages["recommendation"] else "–"),
    ("Approval", (st.session_state.decision or {}).get("status", "waiting") if rows else "–", "LangGraph interrupt()" if rows else "–"),
]
st.markdown('<h3 class="fl-h">How the agents got there</h3><div class="fl-trace">' + "".join(
    f'<div class="step"><small>{i + 1} · {name}</small><b>{esc(main)}</b><span>{esc(sub)}</span></div>'
    for i, (name, main, sub) in enumerate(trace)) + "</div>", unsafe_allow_html=True)

if rows == 0:
    st.stop()

# ---------- 3. evidence ----------
ev = evidence(stages)
z, thr = ev["z"], ev["threshold"]
order = [s for sub in component_graph.values() for s in sub["sensors"] if s in z.columns]
flagged_at = {(f.sensor, pd.Timestamp(f.timestamp)) for f in flags}

long = z.rename_axis("time").reset_index().melt(id_vars="time", var_name="sensor", value_name="z").dropna(subset=["z"])
long["threshold"] = long["sensor"].map(thr)
long["ratio"] = long["z"].abs() / long["threshold"]
long["z"], long["threshold"] = long["z"].round(2), long["threshold"].round(1)
long["subsystem"] = long["sensor"].map(sensor_to_subsystem)
long["flagged"] = [(s, t) in flagged_at for s, t in zip(long["sensor"], long["time"])]
long["end"] = long["time"] + pd.Timedelta(minutes=30)

st.markdown('<h3 class="fl-h">When each sensor left its healthy range</h3>'
            '<p class="fl-sub">Each cell is a 30-minute window. Blue deepens as a sensor nears its threshold and turns amber '
            'above it; outlined cells stayed above for at least an hour and became flags. COMP is scored as hours '
            'loaded without a break (limit 1 h): a compressor that never unloads is how a leak shows.</p>', unsafe_allow_html=True)
base = alt.Chart(long).encode(
    x=alt.X("time:T", title=None, axis=alt.Axis(format="%d %b %H:%M", labelAngle=0, tickCount=6)),
    x2="end:T",
    y=alt.Y("sensor:N", sort=order, title=None, axis=alt.Axis(labelLimit=140, labelOverlap=False)),
)
heat = base.mark_rect().encode(
    color=alt.Color("ratio:Q", title="score ÷ threshold",
                    # blues up to the threshold (dark blue = right at it), amber only strictly above it
                    scale=alt.Scale(domain=[0, 1.0, 1.0001, 2], range=[MIST, "#2F5597", "#FFC266", AMBER],
                                    clamp=True, interpolate="rgb"),
                    legend=alt.Legend(orient="top", gradientLength=180, titleFontWeight="normal")),
    tooltip=[alt.Tooltip("sensor:N"), alt.Tooltip("subsystem:N"), alt.Tooltip("time:T", format="%d %b %Y %H:%M"),
             alt.Tooltip("z:Q", title="score (z, or hours for COMP)"), alt.Tooltip("threshold:Q", title="threshold"), alt.Tooltip("flagged:N")],
)
outline = base.transform_filter("datum.flagged").mark_rect(fill=None, stroke=NAVY, strokeWidth=1.5)
st.altair_chart((heat + outline).properties(height=30 * len(order), background="white")
                .configure_view(strokeWidth=0)
                .configure_axis(labelColor="#4B5B72", gridColor=MIST, domainColor="#C9D3E3", tickColor="#C9D3E3", labelFontSize=12),
                width="stretch")

# ---------- 4. one sensor in detail ----------
flagged_sensors = {f.sensor for f in flags}
col_pick, col_chart = st.columns([1, 3], gap="medium")
col_pick.markdown('<h3 class="fl-h">Zoom into one sensor</h3><p class="fl-sub">Its score per window against its own threshold.</p>', unsafe_allow_html=True)
default = max(order, key=lambda s: (s in flagged_sensors, float(z[s].abs().max())))
sensor = col_pick.selectbox("Sensor", order, index=order.index(default), label_visibility="collapsed")
one = long[long["sensor"] == sensor]
limit = float(thr[sensor])
is_comp = sensor == "COMP"  # scored as hours of nonstop load, not a z-score (see agents/anomaly.py)
line = alt.Chart(one).mark_line(color=BLUE, strokeWidth=2).encode(
    x=alt.X("time:T", title=None, axis=alt.Axis(format="%d %b %H:%M", labelAngle=0, tickCount=4)),
    y=alt.Y("z:Q", title="hours loaded without a break" if is_comp else "z-score vs healthy"),
    tooltip=[alt.Tooltip("time:T", format="%d %b %H:%M"), alt.Tooltip("z:Q")])
pts = alt.Chart(one).transform_filter("datum.flagged").mark_circle(color=AMBER, size=60, opacity=1).encode(x="time:T", y="z:Q")
rules = alt.Chart(pd.DataFrame({"y": [limit] if is_comp else [limit, -limit]})).mark_rule(color="#8A97AB", strokeDash=[4, 3]).encode(y="y:Q")
col_chart.altair_chart((rules + line + pts).properties(height=220, background="white")
                .configure_view(strokeWidth=0)
                .configure_axis(labelColor="#4B5B72", titleColor="#4B5B72", gridColor=MIST, domainColor="#C9D3E3"),
                width="stretch")
note = ("Dashed line: 1 hour loaded without unloading. Normal loaded phases last minutes (median cycle ~21 min)."
        if is_comp else f"Dashed lines: ±{limit:.1f}, this sensor's threshold, set from healthy Feb–Mar data.")
col_pick.markdown(f'<p class="fl-small">{note} Amber dots are flagged windows.</p>', unsafe_allow_html=True)

# ---------- 5. the component graph ----------
st.markdown('<h3 class="fl-h">Where it points in the component graph</h3>', unsafe_allow_html=True)


def sig_text(sub, mode, sig):
    p = system_patterns.get(mode)
    if p and p["subsystem"] == sub:  # system-level pattern: the trigger is a sensor in another subsystem
        return f'{p["trigger"]} loaded > 1 h nonstop, or {", ".join(sig)}'
    return ", ".join(sig)


cols_html = []
for sub, info in component_graph.items():
    chosen = state == "alert" and sub == d.subsystem
    chips = "".join(f'<span class="chip{" on" if s in flagged_sensors else ""}">{esc(s)}</span>' for s in info["sensors"])
    modes = "".join(
        f'<li class="{"pick" if chosen and m == d.likely_failure else ""}">{esc(m)}'
        f'<small>{esc(sig_text(sub, m, sig))}</small></li>'
        for m, sig in failure_signatures[sub].items())
    cols_html.append(f'<div class="sub{" chosen" if chosen else ""}"><h4>{esc(sub)}</h4>'
                     f'<div class="chips">{chips}</div><ul>{modes}</ul></div>')
st.markdown('<div class="fl-graph">' + "".join(cols_html) + "</div>"
            '<p class="fl-small">Amber sensors were flagged. Failure modes list their signature sensors. '
            'A compressor that never unloads (COMP) means air is escaping downstream, so it is read as an air leak '
            'even though the compressor flags first; otherwise the diagnosis picks the subsystem whose symptoms '
            'appeared first, then the best-matching signature.</p>',
            unsafe_allow_html=True)

with st.expander("Raw output: router, flags"):
    st.code(json.dumps(stages["parsed"], indent=2), language="json")
    if flags:
        st.dataframe(pd.DataFrame([{"sensor": f.sensor, "window": f.timestamp, "z": f.severity} for f in flags]),
                     hide_index=True, width="stretch")

# ---------- sidebar ----------
with st.sidebar:
    st.markdown("### How well it works")
    if EVAL_RESULTS.exists():
        ev_json = json.loads(EVAL_RESULTS.read_text())
        s, far = ev_json["summary"], ev_json["alarm_sweep"][">7d from any failure"]
        st.markdown(
            f"""<div class="fl-score"><b>{s['true_positives']}/{s['n_positive']}</b><span>documented leak cases detected</span></div>
                <div class="fl-score"><b>{s['true_negatives']}/{s['n_negative']}</b><span>healthy days left clean</span></div>
                <div class="fl-score"><b>{far['alarm_rate_pct']}%</b><span>of days far from any failure raise an alarm</span></div>
                <div class="fl-score"><b>{s['failure_type_correct_on_positives']}/{s['n_positive']}</b><span>leaks given the right failure type</span></div>
                <p class="fl-small">A leak shows as the compressor running loaded for hours without unloading.
                That pattern was found on these same 4 events, so 9/9 is consistent, not independent. Details in eval/README.md.</p>""",
            unsafe_allow_html=True)
    if st.session_state.history:
        st.markdown("### Decision log")
        st.dataframe(pd.DataFrame(st.session_state.history), hide_index=True, width="stretch")
