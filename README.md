# FaultLens — Component Health Intelligence Agent

A multi-agent, graph-reasoning diagnostic system for industrial equipment monitoring. Ask a plain-English question about equipment sensor data, and the system routes the query, detects anomalies, traces them through a component hierarchy graph to identify the likely failing subsystem, and drafts a maintenance recommendation for human approval.

## The problem

Industrial equipment produces huge volumes of sensor data. When something drifts, an engineer has to notice it, figure out which subsystem it implicates, judge severity, and decide what to do — today that's manual, or at best a flat alert ("sensor X is out of range") that doesn't answer what actually matters: what's failing, how bad is it, and what should happen next.

## The dataset

**MetroPT** — real sensor data from the Air Production Unit (APU) of an operational metro train in Porto, Portugal. Not simulated. ~1.5M readings, Feb–Sep 2020, 15 sensors.

| Sensor | Measures | Subsystem |
|---|---|---|
| TP2 | Compressor discharge pressure (bar) | Compressor |
| Motor_current | Motor current draw (A) | Compressor |
| Oil_temperature | Compressor oil temperature (°C) | Compressor |
| Oil_level | Compressor oil level | Compressor |
| COMP | Air intake valve electrical signal | Compressor |
| DV_eletric | Compressor outlet valve electrical signal | Compressor |
| MPG | Compressor-under-load start signal | Compressor |
| TP3 | Air control panel pressure (bar) | Air Control Panel |
| H1 | Valve activation signal | Air Control Panel |
| Reservoirs | Air tank pressure (bar) | Air Control Panel |
| LPS | Low pressure switch signal | Air Control Panel |
| Caudal_impulses | Airflow pulse count (APU → reservoirs) | Air Control Panel |
| DV_pressure | Pressure drop during air-dryer tower discharge (bar) | Air Dryer |
| Towers | Active drying tower indicator | Air Dryer |
| Pressure_switch | Air dryer pressure switch signal | Air Dryer |

Ground truth comes from the dataset's own documented failure reports: 4 real logged air-leak events with start/end timestamps (4/18, 5/29–5/30, 6/5–6/7, 7/15/2020). The log gives the failure *type* only ("Air leak, high stress") — it does not say which component leaked.

## Architecture

```mermaid
flowchart TD
    Q[Natural-language question] --> R[Query router agent]
    R --> RET[Retrieval agent]
    RET --> AD[Anomaly detection agent]
    AD --> GR[Graph reasoning agent]
    GR --> REC[Recommendation agent]
    REC --> H{Human approval}
    H -->|approved| OUT[Grounded answer + action]
    H -->|rejected| REC
```

- **Router** — parses the question: explicit dates ("between 2020-05-29 23:30 and 2020-05-30 06:00", "on 18 April 2020") or relative phrases ("last 24 hours", measured back from the end of the dataset). It also notes which subsystem the user asked about, for reporting only — that guess is never fed into the diagnosis, so a leading question can't bias it.
- **Retrieval** — loads the cleaned dataset once (cached) and slices the requested window. An empty window ends the run early.
- **Anomaly detection** — 30-minute sensor means (longer than the compressor's measured ~21-minute duty cycle, so normal load/unload cycling averages out), z-scored against a fixed healthy reference period (Feb–Mar 2020, before any documented failure). Per-sensor thresholds are the 99.9th percentile of the healthy period's own scores, and a sensor must stay over threshold for an hour to be flagged.
- **Graph reasoning** — maps flagged sensors to subsystems via the component graph, picks the subsystem whose evidence appeared first (ties broken by corroboration), raises confidence when more of its sensors agree, and matches failure-mode signatures.
- **Recommendation** — drafts a maintenance action whose urgency scales with confidence.
- **Human approval** — a real LangGraph `interrupt()`: the graph pauses with the draft, and only a person's approve/reject resumes it. Nothing is final until then.

All of this is wired as a LangGraph `StateGraph` in [`agents/pipeline.py`](agents/pipeline.py). The Streamlit demo, the terminal CLI and the eval harness all call that one module, so what is evaluated is exactly what is demoed.

## Running it

```
# either conda...
conda env create -f environment.yml && conda activate faultlens
# ...or plain Python 3.11 + pip (Windows: .venv\Scripts\activate)
python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt

# download MetroPT-3 into data/raw/ (see data/guide.md)

streamlit run demo/app.py                                        # the demo
python run_pipeline.py "Were there any air leaks on April 18, 2020?"   # terminal, approve with y/n
python -m eval.run_eval                                          # evaluation
python -m unittest discover tests                                # tests
```

The demo also accepts shareable links: `http://localhost:8501/?q=Any faults on 2020-08-15?` fills in the question and runs it.

## Component graph

```mermaid
graph TD
    APU[Air Production Unit] --> COMP[Compressor]
    APU --> ACP[Air Control Panel]
    APU --> DRY[Air Dryer]

    COMP --> TP2[TP2: discharge pressure]
    COMP --> MC[Motor current]
    COMP --> OILT[Oil temperature]
    COMP --> OILL[Oil level]
    COMP --> COMPSIG[COMP: intake valve signal]
    COMP --> DVE[DV_eletric: outlet valve signal]
    COMP --> MPG[MPG: load-start signal]

    ACP --> TP3[TP3: panel pressure]
    ACP --> H1[H1: valve signal]
    ACP --> RES[Reservoirs pressure]
    ACP --> LPS[LPS: low pressure switch]
    ACP --> CAUD[Caudal_impulses: airflow count]

    DRY --> DVP[DV_pressure]
    DRY --> TOW[Towers]
    DRY --> PSW[Pressure_switch]

    MC --> F1[Failure: motor overload]
    OILL --> F2[Failure: oil leak]
    OILT --> F2
    DVE --> F3[Failure: valve failure]
    MPG --> F3
    COMPSIG --> F3

    H1 --> F4[Failure: pressure regulation failure]
    CAUD --> F4
    TP3 --> F5[Failure: air leak]
    RES --> F5
    LPS --> F5

    DVP --> F6[Failure: moisture carryover]
    TOW --> F7[Failure: tower switching failure]
    PSW --> F7
```

## Evaluation

```
python -m eval.run_eval     # full pipeline on all labeled cases -> eval/results/
python -m eval.baseline     # naive single-shot LLM on the same cases (needs OPENAI_API_KEY)
```

20 labeled cases (`eval/test_cases.py`): 9 slices of the 4 documented air-leak events, plus 11 negative controls whose selection rule was fixed before any run. A day-by-day sweep from April through August checks false alarms beyond the 11 hand-picked days. Full write-up: [eval/README.md](eval/README.md).

| | Result |
|---|---|
| Detection (anomaly vs. none) | 20/20 — all 9 leak cases flagged, all 11 negatives clean |
| Failure type on leak cases | **0/9** — every leak is attributed to the Air Dryer ("moisture carryover"), not "air leak" |
| Diagnosis accuracy (headline) | 55% — the same as a trivial "always say nothing is wrong" baseline |
| Retrieval precision / recall | 1.0 / 1.0 |
| Alarm rate, days >7d from any failure | 8/95 (8.4%) |
| Naive LLM baseline | script ready, not yet run (needs an API key) |

In short: the pipeline reliably tells failing days from healthy ones, but its graph names the wrong failure. Details are below and in the eval write-up.

## Team split

- **Hamza** — component graph, anomaly detection agent, diagnosis agent, evaluation harness.
- **Eya** — router, retrieval and recommendation agents, human-approval step, Streamlit demo.

## Known limitations

- **Failure-type attribution is wrong for air leaks (0/9).** Against the healthy reference, every documented leak shows up mainly as a sustained shift in `DV_pressure` (8 of 9 cases; the 4.5-hour F4 window shows only `TP2`). The graph places `DV_pressure` under the Air Dryer, so the diagnosis reads "Air Dryer / moisture carryover". The graph's air-leak signature (`TP3`, `Reservoirs`, `LPS`) almost never fires. We did **not** rewrite the signature to match these events: with only 4 events, a signature fit to them would just be scored on its own training data. Either the leak really was in the dryer circuit or the signature is wrong — the dataset doesn't say which component leaked.
- **The healthy reference is an assumption.** Feb–Mar 2020 is treated as fault-free only because no failure was logged then.
- **False alarms concentrate near failures.** 31% of days within a week of a documented failure raise an alarm, many of them *before* the logged start (Apr 12–17, May 26–28). That is consistent with leaks developing before they were logged, but it can't be verified. Days far from any failure alarm 8.4% of the time (May 13–20, Jun 22–25).
- **Only one failure type has ground truth.** Oil leak, motor overload, valve failure, moisture carryover and tower-switching failure are unverified domain-knowledge guesses; the eval cannot test whether the graph tells them apart.
- **The previous detector** (rolling z-score on raw 10-second samples) flagged >1,000 points on ordinary healthy days, because it scored every normal compressor load/unload transition, so it could never answer "nothing is wrong". It was replaced; see `agents/anomaly.py`.
- **Small eval set** (20 cases from 4 real events) — a deliberate, stated tradeoff, not a large-scale benchmark.
- The component graph is a Python dict (`data/graph.py`), not Neo4j. With 3 subsystems, 15 sensors and 7 failure modes, a graph database would add a server to run and nothing the dict can't do. Worth revisiting only if the graph grows to many machines.
- The naive LLM baseline (`eval/baseline.py`) is built but has not been run yet; it needs an `OPENAI_API_KEY`.

## Framing

This is a multi-agent diagnostic reasoning system — the architecture is the point, MetroPT is just the evidence base it's validated against.