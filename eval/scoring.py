"""Shared scoring so the pipeline and every baseline are judged identically."""

import json
from pathlib import Path

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def score_case(case: dict, predicted_subsystem: str, predicted_failure: str) -> dict:
    positive = case["expected_failure"] != "No anomaly detected"
    predicted_anomaly = predicted_subsystem not in (None, "None")
    if positive:
        failure_ok = predicted_failure == case["expected_failure"]
        subsystem_ok = predicted_subsystem == case["expected_subsystem"]
    else:
        failure_ok = subsystem_ok = not predicted_anomaly
    return {
        "detection_correct": predicted_anomaly == positive,
        "diagnosis_correct": failure_ok,      # headline metric: right failure type (or correctly "none")
        "subsystem_correct": subsystem_ok,    # depends on our air-leak -> Air Control Panel assumption
    }


def summarize(rows: list[dict]) -> dict:
    pos = [r for r in rows if r["expected_failure"] != "No anomaly detected"]
    neg = [r for r in rows if r["expected_failure"] == "No anomaly detected"]
    pct = lambda xs, k: round(100 * sum(x[k] for x in xs) / len(xs), 1) if xs else None
    return {
        "n_cases": len(rows), "n_positive": len(pos), "n_negative": len(neg),
        "diagnosis_accuracy": pct(rows, "diagnosis_correct"),
        "detection_accuracy": pct(rows, "detection_correct"),
        "subsystem_accuracy": pct(rows, "subsystem_correct"),
        "true_positives": sum(r["detection_correct"] for r in pos),
        "false_negatives": sum(not r["detection_correct"] for r in pos),
        "true_negatives": sum(r["detection_correct"] for r in neg),
        "false_positives": sum(not r["detection_correct"] for r in neg),
        "failure_type_correct_on_positives": sum(r["diagnosis_correct"] for r in pos),
    }


def save(name: str, payload: dict):
    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / f"{name}.json").write_text(json.dumps(payload, indent=2, default=str))


def load(name: str):
    p = RESULTS_DIR / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None
