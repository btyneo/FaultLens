"""
Run the full pipeline on every labeled case and score it.

    python -m eval.run_eval

Writes eval/results/pipeline.json (per-case trace + metrics) and
eval/results/summary.md (side-by-side table with whatever baselines have been
run: the trivial ones always, the LLM one if eval/results/baseline_llm.json exists).
"""

import pandas as pd

from agents.retrieval import load_data
from eval.scoring import score_case, summarize, save, load, RESULTS_DIR
from eval.test_cases import TEST_CASES
from agents.diagnosis import NO_ANOMALY
from agents.pipeline import run_stages


def resolve_gt_window(case, df):
    if case["gt_start"] is None:  # relative-phrase case: last 24h of the dataset
        end = df.index.max()
        return end - pd.Timedelta(hours=24), end
    return pd.Timestamp(case["gt_start"]), pd.Timestamp(case["gt_end"])


def retrieval_scores(retrieved_index, gt_start, gt_end, df):
    relevant = df.loc[gt_start:gt_end].index
    hit = retrieved_index.intersection(relevant)
    precision = len(hit) / len(retrieved_index) if len(retrieved_index) else 0.0
    recall = len(hit) / len(relevant) if len(relevant) else 0.0
    return round(precision, 3), round(recall, 3)


def trivial_baselines():
    """Floors any real system should beat: always say 'none', always say 'air leak'."""
    out = {}
    for name, (sub, fail) in {"always_none": ("None", "No anomaly detected"),
                              "always_air_leak": ("Air Control Panel", "air leak")}.items():
        rows = [{**c, **score_case(c, sub, fail)} for c in TEST_CASES]
        out[name] = summarize(rows)
    return out


def write_summary(pipeline_summary):
    systems = {"FaultLens pipeline": pipeline_summary, **{f"trivial: {k}": v for k, v in trivial_baselines().items()}}
    llm = load("baseline_llm")
    if llm:
        systems[f"naive LLM ({llm['model']})"] = llm["summary"]
    cols = ["diagnosis_accuracy", "detection_accuracy", "subsystem_accuracy",
            "true_positives", "false_negatives", "true_negatives", "false_positives"]
    lines = ["| system | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for name, s in systems.items():
        lines.append(f"| {name} | " + " | ".join(str(s[c]) for c in cols) + " |")
    if not llm:
        lines.append("\nNaive LLM baseline not run yet: `python -m eval.baseline` (needs OPENAI_API_KEY).")
    (RESULTS_DIR / "summary.md").write_text("\n".join(lines) + "\n")
    return "\n".join(lines)


def alarm_sweep(df, min_gap_days=7):
    """
    Robustness check beyond the 11 hand-fixed negatives: run detection+diagnosis on
    EVERY full day from Apr 1 to Aug 31 and report how often it raises an alarm,
    split by distance to the nearest documented failure.
    """
    from agents.anomaly import detect_anomalies
    from agents.diagnosis import diagnose
    from eval.test_cases import FAILURE_EVENTS

    events = [(pd.Timestamp(s), pd.Timestamp(e)) for s, e in FAILURE_EVENTS.values()]
    buckets = {"failure day": [], f"within {min_gap_days}d of a failure": [], f">{min_gap_days}d from any failure": []}
    for day in pd.date_range("2020-04-01", "2020-08-31", freq="D"):
        data = df.loc[day: day + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)]
        if len(data) < 1000:  # skip days that are mostly a data gap
            continue
        alarm = diagnose(detect_anomalies(data)).subsystem != "None"
        day_end = day + pd.Timedelta(days=1)
        gap = min(max((s - day_end).days, (day - e).days, 0) for s, e in events)
        overlaps = any(s < day_end and e >= day for s, e in events)
        key = "failure day" if overlaps else (f"within {min_gap_days}d of a failure" if gap < min_gap_days
                                               else f">{min_gap_days}d from any failure")
        buckets[key].append((str(day.date()), alarm))
    return {k: {"days": len(v), "alarm_days": sum(a for _, a in v),
                "alarm_rate_pct": round(100 * sum(a for _, a in v) / len(v), 1) if v else None,
                "alarm_dates": [d for d, a in v if a]} for k, v in buckets.items()}


def main():
    df = load_data()
    rows = []
    for case in TEST_CASES:
        trace = run_stages(case["question"])  # the same LangGraph pipeline the demo runs, up to the approval pause
        d = trace["diagnosis"] or NO_ANOMALY  # no rows in the window -> nothing diagnosed
        gt_start, gt_end = resolve_gt_window(case, df)
        start = pd.Timestamp(trace["parsed"]["time_window"]["start"]).tz_localize(None)
        end = pd.Timestamp(trace["parsed"]["time_window"]["end"]).tz_localize(None)
        precision, recall = retrieval_scores(df.loc[start:end].index, gt_start, gt_end, df)
        row = {
            "id": case["id"], "event": case["event"], "question": case["question"],
            "expected_subsystem": case["expected_subsystem"], "expected_failure": case["expected_failure"],
            "predicted_subsystem": d.subsystem, "predicted_failure": d.likely_failure, "confidence": d.confidence,
            "n_flags": len(trace["flags"]), "flagged_sensors": sorted({f.sensor for f in trace["flags"]}),
            "router_window": trace["parsed"]["time_window"], "rows_retrieved": trace["data_shape"][0],
            "recommendation": trace["recommendation"],
            "retrieval_precision": precision, "retrieval_recall": recall,
            **score_case(case, d.subsystem, d.likely_failure),
        }
        rows.append(row)
        mark = "OK " if row["diagnosis_correct"] else "XX "
        print(f"{mark}{row['id']}  expected={case['expected_failure']:<20} got={d.subsystem}/{d.likely_failure} "
              f"(conf {d.confidence}, {row['n_flags']} flags {row['flagged_sensors']}) "
              f"retrieval P={precision} R={recall}")

    summary = summarize(rows)
    summary["mean_retrieval_precision"] = round(sum(r["retrieval_precision"] for r in rows) / len(rows), 3)
    summary["mean_retrieval_recall"] = round(sum(r["retrieval_recall"] for r in rows) / len(rows), 3)
    sweep = alarm_sweep(df)
    print("Day-level alarm sweep:")
    for k, v in sweep.items():
        print(f"  {k}: {v['alarm_days']}/{v['days']} days alarmed ({v['alarm_rate_pct']}%)")
    save("pipeline", {"summary": summary, "alarm_sweep": sweep, "cases": rows})
    print("\n", summary, "\n")
    print(write_summary(summary))


if __name__ == "__main__":
    main()
