"""
The FaultLens pipeline, wired as a LangGraph state graph.

    route -> retrieve -> detect -> diagnose -> recommend -> approve -> END
                 |
                 +-- (no sensor rows in the window) --> END

`approve` is a real human-in-the-loop step: it calls LangGraph's interrupt(),
so the graph pauses with the draft recommendation and only finishes when a
person resumes it with a decision. Nothing is final until then.

Entry points
  start(question)            -> runs until the approval pause, returns the stages
  decide(thread_id, ok, note) -> resumes the paused run with the human decision
  run_stages(question)        -> same as start(), kept for the demo/eval callers

The demo, the CLI (run_pipeline.py) and the eval all go through this module,
so what gets evaluated is exactly what gets demoed.

Design note: the retrieved DataFrame is deliberately NOT stored in the graph
state (state is checkpointed at every step; a day is ~8,600 rows x 15 sensors).
The detect node re-slices the same window from the cached dataset instead.
"""

from __future__ import annotations

import uuid
from typing import Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from agents.anomaly import detect_anomalies, score_windows
from agents.diagnosis import diagnose
from agents.interfaces import AnomalyFlag, DiagnosisResult
from agents.recommendation import make_recommendation
from agents.retrieval import load_data, retrieve
from agents.router import route


class PipelineState(TypedDict, total=False):
    question: str
    parsed: dict
    data_shape: tuple
    retrieved_start: str | None
    retrieved_end: str | None
    flags: list[AnomalyFlag]
    diagnosis: DiagnosisResult | None
    recommendation: str | None
    decision: dict | None  # {"approved": bool, "note": str}


# ---------- nodes ----------
def route_node(state: PipelineState) -> dict:
    # MetroPT is historical: relative phrases ("last 24 hours") count back from the end of the data
    return {"parsed": route(state["question"], now=load_data().index.max())}


def retrieve_node(state: PipelineState) -> dict:
    data = retrieve(state["parsed"]["time_window"])
    empty = data.empty
    return {
        "data_shape": tuple(data.shape),
        "retrieved_start": None if empty else str(data.index.min()),
        "retrieved_end": None if empty else str(data.index.max()),
        # an empty window ends the run here: nothing to diagnose, nothing to approve
        "flags": [], "diagnosis": None, "recommendation": None, "decision": None,
    }


def detect_node(state: PipelineState) -> dict:
    return {"flags": detect_anomalies(retrieve(state["parsed"]["time_window"]))}


def diagnose_node(state: PipelineState) -> dict:
    # the router's subsystem guess is intentionally not passed in (issue #18)
    return {"diagnosis": diagnose(state["flags"])}


def recommend_node(state: PipelineState) -> dict:
    return {"recommendation": make_recommendation(state["diagnosis"], state["flags"])}


def approve_node(state: PipelineState) -> dict:
    decision = interrupt({"recommendation": state["recommendation"], "diagnosis": state["diagnosis"]})
    return {"decision": {"approved": bool(decision.get("approved")), "note": decision.get("note", "")}}


def has_data(state: PipelineState) -> str:
    return "detect" if state["data_shape"][0] > 0 else END


def build_graph(checkpointer=None):
    g = StateGraph(PipelineState)
    g.add_node("route", route_node)
    g.add_node("retrieve", retrieve_node)
    g.add_node("detect", detect_node)
    g.add_node("diagnose", diagnose_node)
    g.add_node("recommend", recommend_node)
    g.add_node("approve", approve_node)
    g.add_edge(START, "route")
    g.add_edge("route", "retrieve")
    g.add_conditional_edges("retrieve", has_data, ["detect", END])
    g.add_edge("detect", "diagnose")
    g.add_edge("diagnose", "recommend")
    g.add_edge("recommend", "approve")
    g.add_edge("approve", END)
    # our contract dataclasses travel through checkpoints; allow-list them explicitly
    serde = JsonPlusSerializer(allowed_msgpack_modules=[("agents.interfaces", "AnomalyFlag"),
                                                        ("agents.interfaces", "DiagnosisResult")])
    return g.compile(checkpointer=checkpointer or InMemorySaver(serde=serde))


GRAPH = build_graph()


# ---------- public API ----------
def _stages(values: dict, thread_id: str) -> dict[str, Any]:
    parsed, d = values.get("parsed", {}), values.get("diagnosis")
    asked = parsed.get("subsystem")
    return {
        "thread_id": thread_id,
        "question": values.get("question"),
        "parsed": parsed,
        "data_shape": tuple(values.get("data_shape", (0, 0))),
        "retrieved_start": values.get("retrieved_start"),
        "retrieved_end": values.get("retrieved_end"),
        "flags": values.get("flags", []),
        "diagnosis": d,
        "recommendation": values.get("recommendation"),
        "decision": values.get("decision"),
        "awaiting_approval": values.get("recommendation") is not None and values.get("decision") is None,
        # reported only: does the evidence point where the user was looking?
        "matches_subsystem_asked_about": None if asked is None or d is None else asked == d.subsystem,
    }


def start(question: str) -> dict:
    """Run until the human-approval pause (or the end, if there was no data)."""
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}
    GRAPH.invoke({"question": question}, config)
    return _stages(GRAPH.get_state(config).values, thread_id)


def decide(thread_id: str, approved: bool, note: str = "") -> dict:
    """Resume a paused run with the human decision; returns the final stages."""
    config = {"configurable": {"thread_id": thread_id}}
    GRAPH.invoke(Command(resume={"approved": approved, "note": note}), config)
    return _stages(GRAPH.get_state(config).values, thread_id)


run_stages = start


def evidence(stages: dict) -> dict | None:
    """The detector's view of a run's window, for charts: 30-min z-scores per
    sensor plus each sensor's threshold. None when the window had no data."""
    if not stages["data_shape"][0]:
        return None
    z, threshold = score_windows(retrieve(stages["parsed"]["time_window"]))
    return {"z": z, "threshold": threshold}
