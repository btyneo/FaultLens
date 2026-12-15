"""
Naive single-shot LLM baseline (issue #21).

For each eval case: ONE LLM call that gets the question plus the raw sensor
readings for the same time window. No component graph, no anomaly detector,
no reference period, no agent pipeline. The model chooses from the same label
set the pipeline uses, and is scored by the same code (eval/scoring.py).

    python -m eval.baseline              # needs OPENAI_API_KEY (.env is read too)
    python -m eval.baseline --dry-run    # build prompts only, no API calls

Model: env var FAULTLENS_BASELINE_MODEL (default below). Results go to
eval/results/baseline_llm.json; re-run `python -m eval.run_eval` afterwards
to refresh the side-by-side table in eval/results/summary.md.

Fairness notes (so the comparison is not rigged either way):
  - Same time window as the ground truth / router (router precision is 1.0).
  - Raw 10s data is ~8,600 rows/day, too large for one prompt, so it is
    downsampled to 10-minute means. That is the only preprocessing.
  - The model sees column names but no sensor descriptions or subsystem map
    (that knowledge *is* the graph the baseline is meant to lack). It is told
    the equipment is a metro train's air production unit.
"""

import argparse
import json
import os

import pandas as pd

from agents.retrieval import load_data
from eval.scoring import score_case, summarize, save
from eval.test_cases import TEST_CASES
from eval.run_eval import resolve_gt_window

DEFAULT_MODEL = "gpt-4o-mini"
SUBSYSTEMS = ["Compressor", "Air Control Panel", "Air Dryer"]
FAILURES = ["motor overload", "oil leak", "valve failure", "air leak",
            "pressure regulation failure", "moisture carryover", "tower switching failure"]

SYSTEM = (
    "You are diagnosing the Air Production Unit (APU) of a metro train from its sensor log. "
    "Answer ONLY with a JSON object: "
    '{"anomaly": true|false, "subsystem": one of ' + json.dumps(SUBSYSTEMS + ["None"]) +
    ', "likely_failure": one of ' + json.dumps(FAILURES + ["No anomaly detected"]) +
    ', "reason": "<one sentence>"}. If the data looks normal, use "None" and "No anomaly detected".'
)


def build_prompt(case, df):
    start, end = resolve_gt_window(case, df)
    window = df.loc[start:end].resample("10min").mean().dropna(how="all").round(3)
    table = window.to_csv(date_format="%Y-%m-%d %H:%M")
    return f"Question: {case['question']}\n\nSensor readings (10-minute means):\n{table}"


def ask(client, model, prompt):
    resp = client.chat.completions.create(
        model=model,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
    )
    return json.loads(resp.choices[0].message.content)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

    model = os.getenv("FAULTLENS_BASELINE_MODEL", DEFAULT_MODEL)
    df = load_data()
    prompts = [(c, build_prompt(c, df)) for c in TEST_CASES]

    if args.dry_run or not os.getenv("OPENAI_API_KEY"):
        if not args.dry_run:
            print("OPENAI_API_KEY not set -- showing prompt sizes only (dry run).")
        for c, p in prompts:
            print(f"{c['id']}: {len(p):>7,} chars")
        return

    from openai import OpenAI
    client = OpenAI()
    rows = []
    for case, prompt in prompts:
        try:
            answer = ask(client, model, prompt)
        except Exception as exc:  # record failures instead of silently dropping cases
            answer = {"subsystem": "ERROR", "likely_failure": "ERROR", "reason": repr(exc)}
        sub, fail = answer.get("subsystem", "None"), answer.get("likely_failure", "No anomaly detected")
        row = {"id": case["id"], "question": case["question"],
               "expected_subsystem": case["expected_subsystem"], "expected_failure": case["expected_failure"],
               "predicted_subsystem": sub, "predicted_failure": fail, "reason": answer.get("reason"),
               **score_case(case, sub, fail)}
        rows.append(row)
        print(("OK " if row["diagnosis_correct"] else "XX ") + f"{case['id']} -> {sub}/{fail}")

    summary = summarize(rows)
    save("baseline_llm", {"model": model, "summary": summary, "cases": rows})
    print(summary)


if __name__ == "__main__":
    main()
