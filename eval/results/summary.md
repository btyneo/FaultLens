| system | diagnosis_accuracy | detection_accuracy | subsystem_accuracy | true_positives | false_negatives | true_negatives | false_positives |
|---|---|---|---|---|---|---|---|
| FaultLens pipeline | 100.0 | 100.0 | 100.0 | 9 | 0 | 11 | 0 |
| trivial: always_none | 55.0 | 55.0 | 55.0 | 0 | 9 | 11 | 0 |
| trivial: always_air_leak | 45.0 | 45.0 | 45.0 | 9 | 0 | 0 | 11 |

Naive LLM baseline not run yet: `python -m eval.baseline` (needs OPENAI_API_KEY).
