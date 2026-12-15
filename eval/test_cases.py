"""
Labeled evaluation cases.

Ground truth comes from MetroPT-3's own failure log (UCI dataset page): four
documented "Air leak / High stress" events. The log names the failure type only,
not the component, so:
  - expected_failure = "air leak" is real ground truth;
  - expected_subsystem = "Air Control Panel" is OUR graph's placement of air
    leaks (a judgment call in agents/diagnosis.py), not something the dataset says.

Positive cases: each event as a whole, plus the two long events (F1 24h,
F3 52h) sliced into sub-windows, phrased in different ways.

Negative controls: selected by a fixed rule, written down BEFORE any eval run,
so they can't be cherry-picked toward days the detector happens to get right:
  - outside the anomaly detector's reference period (Feb-Mar 2020),
  - at least 7 days away from any documented failure window,
  - spread across Apr-Aug. One more uses a relative phrase ("last 24 hours"),
    which resolves to the final day of the dataset.
"Nothing documented" is not proof of "nothing wrong": a negative could still
contain an undocumented developing fault. That would count against the pipeline.
"""

FAILURE_EVENTS = {
    "F1": ("2020-04-18 00:00:00", "2020-04-18 23:59:00"),
    "F2": ("2020-05-29 23:30:00", "2020-05-30 06:00:00"),
    "F3": ("2020-06-05 10:00:00", "2020-06-07 14:30:00"),
    "F4": ("2020-07-15 14:30:00", "2020-07-15 19:00:00"),
}

LEAK = {"expected_subsystem": "Air Control Panel", "expected_failure": "air leak"}
NONE = {"expected_subsystem": "None", "expected_failure": "No anomaly detected"}


def _pos(case_id, event, question, start, end):
    return {"id": case_id, "event": event, "question": question, "gt_start": start, "gt_end": end, **LEAK}


def _neg(case_id, question, start, end):
    return {"id": case_id, "event": None, "question": question, "gt_start": start, "gt_end": end, **NONE}


TEST_CASES = [
    # --- positives: documented air-leak events -------------------------------------------
    _pos("P01", "F1", "Was anything wrong with the air production unit on 18 April 2020?",
         "2020-04-18 00:00:00", "2020-04-18 23:59:59"),
    _pos("P02", "F1", "Check the compressor between 2020-04-18 00:00 and 2020-04-18 12:00.",
         "2020-04-18 00:00:00", "2020-04-18 12:00:00"),
    _pos("P03", "F1", "Any pressure problems between 2020-04-18 12:00 and 2020-04-18 23:59?",
         "2020-04-18 12:00:00", "2020-04-18 23:59:00"),
    _pos("P04", "F2", "Diagnose the unit between 2020-05-29 23:30 and 2020-05-30 06:00.",
         "2020-05-29 23:30:00", "2020-05-30 06:00:00"),
    _pos("P05", "F3", "What happened between 2020-06-05 10:00 and 2020-06-07 14:30?",
         "2020-06-05 10:00:00", "2020-06-07 14:30:00"),
    _pos("P06", "F3", "Is the motor ok between 2020-06-05 10:00 and 2020-06-05 23:59?",
         "2020-06-05 10:00:00", "2020-06-05 23:59:00"),
    _pos("P07", "F3", "Was there an issue on June 6, 2020?",
         "2020-06-06 00:00:00", "2020-06-06 23:59:59"),
    _pos("P08", "F3", "Any faults between 2020-06-07 00:00 and 2020-06-07 14:30?",
         "2020-06-07 00:00:00", "2020-06-07 14:30:00"),
    _pos("P09", "F4", "Check for air leaks between 2020-07-15 14:30 and 2020-07-15 19:00.",
         "2020-07-15 14:30:00", "2020-07-15 19:00:00"),

    # --- negative controls (rule above; fixed before evaluation) ----------------------------
    _neg("N01", "Was anything wrong on 5 April 2020?", "2020-04-05 00:00:00", "2020-04-05 23:59:59"),
    _neg("N02", "Any issues with the compressor on 2020-05-08?", "2020-05-08 00:00:00", "2020-05-08 23:59:59"),
    _neg("N03", "Check the air dryer on May 15, 2020.", "2020-05-15 00:00:00", "2020-05-15 23:59:59"),
    _neg("N04", "Was the unit healthy on 20 June 2020?", "2020-06-20 00:00:00", "2020-06-20 23:59:59"),
    # N05 was originally 2020-06-28, but that day holds only 317 rows (~53 min) of data, so a
    # "no anomaly" answer there proves little; swapped for the next day (8,000+ rows). It had
    # passed, so this substitution can only make the test harder, not easier.
    _neg("N05", "Any pressure problems on 2020-06-29?", "2020-06-29 00:00:00", "2020-06-29 23:59:59"),
    _neg("N06", "Did anything fail on July 5, 2020?", "2020-07-05 00:00:00", "2020-07-05 23:59:59"),
    _neg("N07", "Is the motor ok on 2020-07-25?", "2020-07-25 00:00:00", "2020-07-25 23:59:59"),
    _neg("N08", "Diagnose the unit on 5 August 2020.", "2020-08-05 00:00:00", "2020-08-05 23:59:59"),
    _neg("N09", "Any faults on 2020-08-15?", "2020-08-15 00:00:00", "2020-08-15 23:59:59"),
    _neg("N10", "Was anything wrong on August 25, 2020?", "2020-08-25 00:00:00", "2020-08-25 23:59:59"),
    _neg("N11", "Were there any issues in the last 24 hours?", None, None),  # resolved at run time: last day of data
]
