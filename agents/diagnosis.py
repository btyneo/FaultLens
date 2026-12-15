"""
Graph reasoning / diagnosis agent: AnomalyFlags -> DiagnosisResult.

1. Map every flagged sensor to its subsystem via data/graph.py
   (sensors not in the graph are ignored rather than crashing).
2. Pick the root-cause subsystem: the one whose first flag came earliest,
   on the assumption that the root cause shows symptoms before the rest of
   the system reacts. Ties (common, since flags are 30-min windows) are broken
   by corroboration: more distinct flagged sensors, then higher total severity.
3. Confidence rises with corroboration: the share of that subsystem's sensors
   that are flagged, plus a 0.3 floor for having any evidence at all.
4. Failure type: the failure mode in that subsystem whose signature sensors
   overlap most with the flagged sensors.

Step 0, before all of that -- system-level patterns. Some failures don't show up
in the component that is broken but in the one that compensates for it. An air
leak is the clear case: air escapes somewhere downstream, so the compressor
never gets to unload. The detector reports that as a COMP flag ("loaded for over
an hour without a break", see agents/anomaly.py). When that flag is present the
earliest-onset rule would blame the Compressor, which is only reacting, so the
pattern takes priority and the leak is placed downstream of it.

Design note -- the router's subsystem guess is deliberately NOT an input here
(see agents/router.py and issue #18). The diagnosis is grounded only in what
the sensors show, so a leading question ("is the motor ok?") can't bias it.
"""

from collections import defaultdict

from agents.interfaces import AnomalyFlag, DiagnosisResult
from data.graph import sensor_to_subsystem, component_graph

NO_ANOMALY = DiagnosisResult(subsystem="None", likely_failure="No anomaly detected", confidence=0.0)

# Signature sensors per failure mode. These are domain-knowledge guesses built
# from MetroPT's sensor descriptions, NOT learned from data. MetroPT-3 only
# documents air-leak failures, so every other mode below is unvalidated.
# ASSUMPTION: the dataset does not say which component leaked; placing
# "air leak" under the Air Control Panel is our own judgment call.
failure_signatures = {
    "Compressor": {
        "motor overload": ["Motor_current"],
        "oil leak": ["Oil_level", "Oil_temperature"],
        "valve failure": ["DV_eletric", "MPG"],  # a COMP flag is handled by system_patterns
    },
    "Air Control Panel": {
        "air leak": ["TP3", "Reservoirs", "LPS"],
        "pressure regulation failure": ["H1", "Caudal_impulses"],
    },
    "Air Dryer": {
        "moisture carryover": ["DV_pressure"],
        "tower switching failure": ["Towers", "Pressure_switch"],
    },
}


# System-level patterns: a trigger sensor that defines the pattern, plus sensors
# whose flags corroborate it. ASSUMPTION (judgment call): sustained continuous load
# means demand exceeds supply, i.e. air is being lost; MetroPT's failure log names
# only the type ("Air leak"), not where, so "Air Control Panel" stays our placement.
# Corroborating sensors are the ones that physically follow from nonstop load:
# outlet pressure, motor current and oil temperature up; the load/unload valve
# signals stuck; dryer tower cycling disturbed; reservoir pressure sagging.
system_patterns = {
    "air leak": {
        "subsystem": "Air Control Panel",
        "trigger": "COMP",
        "supporting": {"TP2", "Motor_current", "Oil_temperature", "DV_eletric", "MPG",
                       "H1", "DV_pressure", "Towers", "TP3", "Reservoirs"},
    },
}


def diagnose(flags: list[AnomalyFlag]) -> DiagnosisResult:
    subsystem_flags = defaultdict(list)
    for flag in flags or []:
        subsystem = sensor_to_subsystem.get(flag.sensor)
        if subsystem is not None:
            subsystem_flags[subsystem].append(flag)

    if not subsystem_flags:
        return NO_ANOMALY

    flagged = {f.sensor for fs in subsystem_flags.values() for f in fs}
    for failure, pattern in system_patterns.items():
        if pattern["trigger"] in flagged:
            support = len(flagged & pattern["supporting"])
            # 0.6 for the trigger alone, +0.1 per corroborating sensor (capped)
            return DiagnosisResult(subsystem=pattern["subsystem"], likely_failure=failure,
                                   confidence=round(min(0.95, 0.6 + 0.1 * support), 2))

    def rank(subsystem):
        fs = subsystem_flags[subsystem]
        first_seen = min(str(f.timestamp) for f in fs)
        distinct = len({f.sensor for f in fs})
        total_severity = sum(f.severity for f in fs)
        return (first_seen, -distinct, -total_severity)

    top_subsystem = min(subsystem_flags, key=rank)
    flagged_sensors = {f.sensor for f in subsystem_flags[top_subsystem]}

    total_sensors = len(component_graph[top_subsystem]["sensors"])
    confidence = min(1.0, len(flagged_sensors) / total_sensors + 0.3)

    signatures = failure_signatures[top_subsystem]
    scores = {mode: len(flagged_sensors & set(sensors)) for mode, sensors in signatures.items()}
    likely_failure = max(scores, key=scores.get)
    if scores[likely_failure] == 0:
        likely_failure = component_graph[top_subsystem]["failure_modes"][0]

    return DiagnosisResult(
        subsystem=top_subsystem,
        likely_failure=likely_failure,
        confidence=round(confidence, 2),
    )
