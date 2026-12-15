"""Terminal front end for the LangGraph pipeline in agents/pipeline.py.

    python run_pipeline.py "Were there any air leaks on April 18, 2020?"
"""

import sys

from agents.pipeline import start, decide, run_stages  # noqa: F401  (run_stages re-exported for older callers)
from agents.recommendation import request_approval


def run(question: str) -> dict:
    """Prints each stage, then asks for approval with input() and resumes the graph."""
    stages = start(question)
    print("Parsed:", stages["parsed"])
    print("Retrieved:", stages["data_shape"])

    if stages["recommendation"] is None:
        print("No sensor data in this window - cannot diagnose.")
        return stages

    flags = stages["flags"]
    print(f"Anomalies: {len(flags)} flags on {sorted({f.sensor for f in flags})}")
    print("Diagnose:", stages["diagnosis"])
    if stages["matches_subsystem_asked_about"] is False:
        print(f"Note: you asked about {stages['parsed']['subsystem']}, "
              f"but the evidence points to {stages['diagnosis'].subsystem}.")

    approved = request_approval(stages["recommendation"])
    final = decide(stages["thread_id"], approved)
    print("FINAL: recommendation approved." if approved
          else "REJECTED: recommendation discarded, nothing is final.")
    return final


if __name__ == "__main__":
    run(" ".join(sys.argv[1:]) or "Were there any air leaks on April 18, 2020?")
