"""
Anomaly detection agent.

Approach: score each sensor against a *fixed healthy reference period*, not a
rolling baseline of the data being examined.

Why not a rolling z-score (the v1 approach)?
  - A rolling baseline adapts to a sustained fault, so severity decays the
    longer the fault lasts (documented in the README's known limitations).
  - Most MetroPT signals are cyclic by design: the compressor loads/unloads
    roughly every ~21 minutes (median, measured on the full dataset), and the
    digital signals (COMP, MPG, DV_eletric, Towers, ...) flip 0/1 every cycle.
    A rolling z-score on raw 10s samples flags every one of those normal
    transitions: in testing, ordinary healthy days produced >1,000 flags each,
    which made a "nothing is wrong" answer impossible.

What this does instead:
  1. Aggregate each sensor to 30-minute means. 30 min covers at least one full
     compressor duty cycle, so normal cycling averages out, while sustained
     shifts (e.g. the compressor running more often because air is leaking)
     remain visible. For a 0/1 digital signal the mean is its duty fraction.
  2. Z-score each 30-min mean against the mean/std of the same aggregates over
     the reference period REFERENCE_START..REFERENCE_END.
  3. Per-sensor threshold = the 99.9th percentile of |z| *inside the reference
     period* (floored at MIN_THRESHOLD). This is calibrated only on healthy
     data -- no failure event is used to choose it -- and corresponds to a
     ~0.1% false-flag rate per sensor-window on healthy data.
  4. Persistence: a sensor is only flagged if it exceeds its threshold in at
     least MIN_CONSECUTIVE consecutive windows (1 hour). A single odd
     half-hour is not a fault.

ASSUMPTION (judgment call, flagged per project conventions): Feb 1 - Mar 31
2020 is treated as healthy because the dataset's documented failures start on
Apr 18 2020. The dataset does not certify that period as fault-free.
"""

from __future__ import annotations

import pandas as pd

from agents.interfaces import AnomalyFlag

REFERENCE_START = "2020-02-01"
REFERENCE_END = "2020-03-31 23:59:59"
WINDOW = "30min"
REFERENCE_QUANTILE = 0.999
MIN_THRESHOLD = 3.0
MIN_CONSECUTIVE = 2

_reference: dict | None = None


def build_reference(full_data: pd.DataFrame) -> dict:
    """Per-sensor mean/std/threshold of WINDOW aggregates over the reference period."""
    ref = full_data.loc[REFERENCE_START:REFERENCE_END].resample(WINDOW).mean().dropna(how="all")
    mean, std = ref.mean(), ref.std()
    z = ref.sub(mean).div(std).abs()
    threshold = z.quantile(REFERENCE_QUANTILE).clip(lower=MIN_THRESHOLD)
    return {"mean": mean, "std": std, "threshold": threshold}


def get_reference() -> dict:
    """Lazily build (once) the reference stats from the full cleaned dataset."""
    global _reference
    if _reference is None:
        from data.ingest import get_dataframe, RAW_DIR

        _reference = build_reference(get_dataframe(RAW_DIR))
    return _reference


def score_windows(sensor_data: pd.DataFrame, reference: dict | None = None) -> tuple[pd.DataFrame, pd.Series]:
    """WINDOW means of each scoreable sensor, z-scored against the reference.

    Returns (z, threshold): z has one row per window and one column per sensor;
    threshold is each sensor's calibrated |z| limit. Also used by the demo's charts.
    """
    ref = reference or get_reference()
    windows = sensor_data.resample(WINDOW).mean().dropna(how="all")
    # skip unknown sensors and sensors with no variation in the reference (can't score them)
    cols = [c for c in windows.columns if c in ref["mean"].index and ref["std"][c] != 0]
    z = (windows[cols] - ref["mean"][cols]) / ref["std"][cols]
    return z, ref["threshold"][cols]


def detect_anomalies(sensor_data: pd.DataFrame, reference: dict | None = None) -> list[AnomalyFlag]:
    if sensor_data is None or sensor_data.empty:
        return []
    z_all, thresholds = score_windows(sensor_data, reference)
    flags: list[AnomalyFlag] = []

    for sensor in z_all.columns:
        z = z_all[sensor]
        exceed = z.abs() > thresholds[sensor]

        # length of the consecutive run each window belongs to
        run_id = (exceed != exceed.shift()).cumsum()
        run_len = exceed.groupby(run_id).transform("sum")
        persistent = exceed & (run_len >= MIN_CONSECUTIVE)

        for ts, score in z[persistent].items():
            flags.append(AnomalyFlag(sensor=sensor, timestamp=ts.isoformat(), severity=round(float(abs(score)), 2)))

    flags.sort(key=lambda f: f.timestamp)
    return flags
