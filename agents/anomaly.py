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

COMP is scored differently: by how long the compressor stays loaded without a break.
  Why: a leak shows up as the compressor never unloading (it can't keep up with the
  air escaping). A 30-min mean can't see that: a fully loaded half hour also happens
  in normal operation, and the reference period itself contains several multi-hour
  continuous-load episodes (12 Mar: 11.6 h, 28-29 Mar: 20.7 h -- undocumented, so
  "healthy" by our assumption above). So COMP's mean-based threshold equals the
  mean's upper bound and could never be exceeded.
  What: COMP is 1 when the compressor takes in no air (off / unloaded), 0 when it is
  loaded (MetroPT sensor description). For every window we take the longest time the
  compressor has been continuously loaded (COMP == 0), in hours, and flag windows
  above LOADED_RUN_LIMIT_H -- with the same 2-window persistence as every sensor.
  Threshold: in normal cycling a loaded phase lasts minutes (99% of all loaded phases
  in the dataset are under 6 min; the median full duty cycle is ~21 min). One hour
  is ~3 full cycles without a single unload. This is set from normal behaviour, not
  tuned on the failure dates.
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
LOADED_RUN_LIMIT_H = 1.0
MAX_SAMPLE_GAP = pd.Timedelta("60s")  # a longer gap in the data ends a loaded run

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
    threshold = ref["threshold"][cols].copy()
    if "COMP" in z.columns:
        z["COMP"] = loaded_run_hours(sensor_data).reindex(z.index).fillna(0.0)
        threshold["COMP"] = LOADED_RUN_LIMIT_H
    return z, threshold


def loaded_run_hours(sensor_data: pd.DataFrame) -> pd.Series:
    """Per WINDOW: the longest time (hours) the compressor had been loaded without a break."""
    ts = sensor_data.index.to_series()
    loaded = sensor_data["COMP"] < 0.5
    new_run = (loaded != loaded.shift()) | (ts.diff() > MAX_SAMPLE_GAP)
    run_start = ts.where(new_run).ffill()
    elapsed = ((ts - run_start).dt.total_seconds() / 3600).where(loaded, 0.0)
    return elapsed.resample(WINDOW).max()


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
