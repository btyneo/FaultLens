from agents.router import route
from agents.retrieval import retrieve, load_data
from agents.anomaly import detect_anomalies
from agents.diagnosis import diagnose


def run(question: str, verbose: bool = True) -> dict:
    """Run the full pipeline and return every intermediate step (the reasoning trace)."""
    # MetroPT is historical: "last 24 hours" means relative to the end of the data
    now = load_data().index.max()

    # router turns the question into a "request slip": time window (+ subsystem asked about)
    parsed = route(question, now=now)

    # retrieval turns the slip into the actual sensor rows for that window
    data = retrieve(parsed["time_window"])

    # anomaly detection on the sensor slice, then graph-based diagnosis on the flags
    flags = detect_anomalies(data)
    result = diagnose(flags)

    # router's subsystem guess is reported, never fed into diagnose() (issue #18)
    asked = parsed["subsystem"]
    trace = {
        "question": question,
        "parsed": parsed,
        "rows_retrieved": len(data),
        "retrieved_start": str(data.index.min()) if len(data) else None,
        "retrieved_end": str(data.index.max()) if len(data) else None,
        "flags": flags,
        "diagnosis": result,
        "matches_subsystem_asked_about": None if asked is None else asked == result.subsystem,
    }

    if verbose:
        print("Parsed:", parsed)
        print("Retrieved:", data.shape, "" if len(data) else "(no sensor data in this window)")
        print(f"Anomalies: {len(flags)} flags on {sorted({f.sensor for f in flags})}")
        print("Diagnosis:", result)
        if asked:
            print(f"Asked about {asked}; diagnosis points to {result.subsystem}")
    return trace


if __name__ == "__main__":
    run("Were there any issues with the air supply between 2020-05-29 23:30 and 2020-05-30 06:00?")
