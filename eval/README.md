# Evaluation

```
python -m eval.run_eval    # pipeline on all cases, day-level alarm sweep, writes eval/results/
python -m eval.baseline    # naive single-shot LLM baseline (needs OPENAI_API_KEY; --dry-run without)
```

## What counts as ground truth

MetroPT-3's failure log (UCI dataset page) lists four events, all "Air leak, High stress":

| Event | Start | End |
|---|---|---|
| F1 | 2020-04-18 00:00 | 2020-04-18 23:59 |
| F2 | 2020-05-29 23:30 | 2020-05-30 06:00 |
| F3 | 2020-06-05 10:00 | 2020-06-07 14:30 |
| F4 | 2020-07-15 14:30 | 2020-07-15 19:00 |

The log gives the **failure type only**. The expected subsystem ("Air Control Panel") is our own graph's placement of air leaks, not something the dataset states. That's why the headline metric is failure type, and subsystem accuracy is reported separately.

## Cases (`test_cases.py`)

- **9 positives:** each event as a whole, plus the long events (F1, F3) split into sub-windows, with varied phrasing (ISO ranges, "on 18 April 2020", "June 6, 2020", leading questions like "Is the motor ok…").
- **11 negative controls**, chosen by a rule written down before any run: outside the detector's reference period (Feb–Mar), at least 7 days from any documented failure, and spread across April–August. N11 uses "last 24 hours" to exercise relative-time routing (it resolves to the last day of the dataset). One substitution was made after the first run: N05's original day (Jun 28) had only 53 minutes of data, so it was moved to Jun 29. It had passed, so the swap can only make the test harder.

## Metrics

- **Diagnosis accuracy (headline):** for positives, the predicted failure type is "air leak"; for negatives, the answer is "no anomaly".
- **Detection accuracy:** anomaly vs. none, ignoring which failure was named.
- **Subsystem accuracy:** depends on the air-leak → Air Control Panel assumption.
- **Retrieval precision / recall:** of the rows the router + retrieval pulled, the share that fall in the labeled window, and vice versa.
- **Day-level alarm sweep:** every full day from April 1 to August 31 is run through detection + diagnosis, and alarm rates are reported by distance to the nearest documented failure.

## Results

| system | diagnosis acc. | detection acc. | subsystem acc. | TP | FN | TN | FP |
|---|---|---|---|---|---|---|---|
| **FaultLens pipeline** | **55.0%** | **100%** | 55.0% | 9 | 0 | 11 | 0 |
| trivial: always "none" | 55.0% | 55.0% | 55.0% | 0 | 9 | 11 | 0 |
| trivial: always "air leak" | 45.0% | 45.0% | 45.0% | 9 | 0 | 0 | 11 |
| naive single-shot LLM | *not run yet: needs OPENAI_API_KEY* | | | | | | |

Retrieval: mean precision 1.0, mean recall 1.0 (all 20 questions resolved to exactly the labeled window).

Day-level alarm sweep (April 1 – August 31, days with at least 1,000 rows):

| days | alarmed |
|---|---|
| failure days | 7 / 7 (100%) |
| within 7 days of a failure | 14 / 45 (31.1%): Apr 12–13, 17, 19–21; May 26–28; Jun 3, 8, 12; Jul 21–22 |
| more than 7 days from any failure | 8 / 95 (8.4%): May 13–14, 19–20; Jun 22–25 |

Per case:

| id | event | question | prediction | conf. | flagged sensors (flags) | correct |
|---|---|---|---|---|---|---|
| P01 | F1 | Was anything wrong with the air production unit on 18 April 2020? | Air Dryer / moisture carryover | 0.63 | DV_pressure (47) | no |
| P02 | F1 | Check the compressor between 2020-04-18 00:00 and 2020-04-18 12:00. | Air Dryer / moisture carryover | 0.63 | DV_pressure (23) | no |
| P03 | F1 | Any pressure problems between 2020-04-18 12:00 and 2020-04-18 23:59? | Air Dryer / moisture carryover | 0.63 | DV_pressure (24) | no |
| P04 | F2 | Diagnose the unit between 2020-05-29 23:30 and 2020-05-30 06:00. | Air Dryer / moisture carryover | 0.63 | DV_pressure (13) | no |
| P05 | F3 | What happened between 2020-06-05 10:00 and 2020-06-07 14:30? | Air Dryer / moisture carryover | 0.63 | DV_pressure (97) | no |
| P06 | F3 | Is the motor ok between 2020-06-05 10:00 and 2020-06-05 23:59? | Air Dryer / moisture carryover | 0.63 | DV_pressure (28) | no |
| P07 | F3 | Was there an issue on June 6, 2020? | Air Dryer / moisture carryover | 0.63 | DV_pressure (41) | no |
| P08 | F3 | Any faults between 2020-06-07 00:00 and 2020-06-07 14:30? | Air Dryer / moisture carryover | 0.63 | DV_pressure (28) | no |
| P09 | F4 | Check for air leaks between 2020-07-15 14:30 and 2020-07-15 19:00. | Compressor / motor overload | 0.44 | TP2 (2) | no |
| N01 | — | Was anything wrong on 5 April 2020? | None / No anomaly detected | 0.0 | — (0) | yes |
| N02 | — | Any issues with the compressor on 2020-05-08? | None / No anomaly detected | 0.0 | — (0) | yes |
| N03 | — | Check the air dryer on May 15, 2020. | None / No anomaly detected | 0.0 | — (0) | yes |
| N04 | — | Was the unit healthy on 20 June 2020? | None / No anomaly detected | 0.0 | — (0) | yes |
| N05 | — | Any pressure problems on 2020-06-29? | None / No anomaly detected | 0.0 | — (0) | yes |
| N06 | — | Did anything fail on July 5, 2020? | None / No anomaly detected | 0.0 | — (0) | yes |
| N07 | — | Is the motor ok on 2020-07-25? | None / No anomaly detected | 0.0 | — (0) | yes |
| N08 | — | Diagnose the unit on 5 August 2020. | None / No anomaly detected | 0.0 | — (0) | yes |
| N09 | — | Any faults on 2020-08-15? | None / No anomaly detected | 0.0 | — (0) | yes |
| N10 | — | Was anything wrong on August 25, 2020? | None / No anomaly detected | 0.0 | — (0) | yes |
| N11 | — | Were there any issues in the last 24 hours? | None / No anomaly detected | 0.0 | — (0) | yes |

## Reading the results honestly

1. **Detection works; attribution doesn't.** Every leak case was flagged and every negative stayed clean, but the failure *type* was wrong in all 9 leak cases. Headline diagnosis accuracy (55%) equals the trivial "always none" baseline, so on this metric the graph-reasoning step currently adds nothing over saying "nothing is wrong".
2. **Why attribution fails.** Against the healthy reference, the leaks show up almost entirely in `DV_pressure` (8 of 9 cases; F4's 4.5-hour window shows only `TP2`). The graph puts `DV_pressure` under the Air Dryer → "moisture carryover". The graph's air-leak signature (`TP3`, `Reservoirs`, `LPS`) almost never fires. A plausible (unverified) reason is that those pressures are actively regulated: the compressor works harder to hold their *average* steady, so a 30-minute mean barely moves.
3. **We did not "fix" the signature to match.** Adding `DV_pressure` to the air-leak signature would make the leak cases score, but the signature would then be fit to the same 4 events it is scored on. The defensible next step is new ground truth with other failure types (other MetroPT releases are the first place to check).
4. **Confidence is uninformative.** It is driven only by how many of a subsystem's sensors are flagged, so 8 of 9 leak cases sit at exactly 0.63.
5. **The negatives may be easier than real life.** The sweep shows alarms clustering in the days *before* documented failures (e.g. Apr 12–17 before F1, May 26–28 before F2), which fits leaks developing before they were logged, and an 8.4% alarm rate on days far from any failure. A real deployment would see those alarms, and we can't say whether they are true early warnings or false positives.
6. **Before this rework,** the rolling-z-score detector flagged over 1,000 points on ordinary healthy days (it scored every normal compressor load/unload transition), so all negatives would have failed. The diagnosis heuristic, evaluated by hand earlier, matched 1 of 4 events.

## Baseline comparison (issue #21)

`baseline.py` makes one LLM call per case: the question plus the same window's raw sensors (10-minute means; raw 10-second data is about 8,600 rows a day), with no graph, no detector and no pipeline. It is scored with the same `scoring.py`. The model is set with `FAULTLENS_BASELINE_MODEL` (default `gpt-4o-mini`). It has not been run yet because no API key was available in the environment where this harness was built. After running it, re-run `python -m eval.run_eval` to refresh the side-by-side table in `results/summary.md`.
