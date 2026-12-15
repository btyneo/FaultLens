"""
Query router: plain-English question -> {time_window, subsystem}.

Time window
  - Explicit dates win: "between 2020-05-29 23:30 and 2020-05-30 06:00",
    "on 18 April 2020", "April 18, 2020". A single date means that whole day.
  - Relative phrases ("last 24 hours", "past week", "today") are measured back
    from `now`. MetroPT is historical (Feb-Sep 2020), so the pipeline passes
    the dataset's last timestamp as `now`; measuring from the wall clock would
    always retrieve an empty slice.

Subsystem (issue #18 decision)
  - Keywords map to the real component_graph subsystem names
    (Compressor, Air Control Panel, Air Dryer).
  - The guess is used for *reporting only*: the pipeline shows whether the
    diagnosed subsystem matches what the user asked about. It is NOT passed to
    diagnose(): the diagnosis must come from the flagged sensors alone, so a
    leading question can't bias it toward the subsystem the user suspected.
    (diagnose()'s shape in interfaces.py also takes only flags.)
"""

from datetime import datetime, timedelta
import re

import pandas as pd

MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
TIME = r"(?:[ T]?(?:at\s+)?\d{1,2}:\d{2}(?::\d{2})?)?"
DATE_PATTERNS = [
    rf"\d{{4}}-\d{{2}}-\d{{2}}{TIME}",                       # 2020-05-29 23:30
    rf"\d{{1,2}}\s+(?:{MONTHS})\s+\d{{4}}{TIME}",             # 18 April 2020
    rf"(?:{MONTHS})\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}{TIME}",  # April 18, 2020
]
DATE_RE = re.compile("|".join(f"(?:{p})" for p in DATE_PATTERNS), re.IGNORECASE)

RELATIVE_PATTERNS = [
    (r"(?:last|past) (\d+) hours?", lambda m: timedelta(hours=int(m.group(1)))),
    (r"(?:last|past) (\d+) days?", lambda m: timedelta(days=int(m.group(1)))),
    (r"(?:last|past) week", lambda m: timedelta(weeks=1)),
    (r"today", lambda m: timedelta(hours=24)),
]


def _parse(token: str) -> tuple[pd.Timestamp, bool]:
    """Parse one date token; also report whether it carried a time of day."""
    clean = re.sub(r"(\d)(st|nd|rd|th)", r"\1", token).replace(" at ", " ")
    return pd.Timestamp(pd.to_datetime(clean)), ":" in token


def _iso(ts) -> str:
    return pd.Timestamp(ts).strftime("%Y-%m-%dT%H:%M:%SZ")


def extract_time_window(question: str, now: datetime | None = None) -> dict:
    now = pd.Timestamp(now) if now is not None else pd.Timestamp(datetime.utcnow())
    tokens = DATE_RE.findall(question)

    if len(tokens) >= 2:
        (start, _), (end, end_has_time) = _parse(tokens[0]), _parse(tokens[1])
        if not end_has_time:
            end = end + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
        return {"start": _iso(start), "end": _iso(end), "matched_phrase": f"{tokens[0]} .. {tokens[1]}"}

    if len(tokens) == 1:
        day, _ = _parse(tokens[0])
        start = day.normalize()
        return {"start": _iso(start), "end": _iso(start + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)),
                "matched_phrase": tokens[0]}

    q = question.lower()
    for pattern, delta_fn in RELATIVE_PATTERNS:
        match = re.search(pattern, q)
        if match:
            return {"start": _iso(now - delta_fn(match)), "end": _iso(now), "matched_phrase": match.group(0)}

    # Fallback: no recognizable time phrase -> last 24h before `now`
    return {"start": _iso(now - timedelta(hours=24)), "end": _iso(now), "matched_phrase": None}


# Keyword -> real component_graph subsystem. Grounded in MetroPT's sensor
# descriptions (e.g. Motor_current / Oil_temperature / Oil_level are compressor
# sensors; TP3 / Reservoirs are pneumatic-panel pressures; DV_pressure / Towers
# belong to the air dryer). Order matters: more specific phrases come first.
SUBSYSTEM_KEYWORDS = {
    "air dryer": "Air Dryer",
    "dryer": "Air Dryer",
    "tower": "Air Dryer",
    "moisture": "Air Dryer",
    "control panel": "Air Control Panel",
    "pneumatic panel": "Air Control Panel",
    "reservoir": "Air Control Panel",
    "air leak": "Air Control Panel",  # ASSUMPTION: same judgment call as the graph's air-leak placement
    "leak": "Air Control Panel",
    "pressure": "Air Control Panel",
    "compressor": "Compressor",
    "motor": "Compressor",
    "oil": "Compressor",
    "temperature": "Compressor",  # the only temperature sensor is compressor oil temperature
    "temp": "Compressor",
    "valve": "Compressor",  # COMP / DV_eletric are compressor intake/outlet valves
}


def extract_subsystem(question: str) -> str | None:
    q = question.lower()
    for keyword, subsystem in SUBSYSTEM_KEYWORDS.items():
        if keyword in q:
            return subsystem
    return None


def route(question: str, now: datetime | None = None) -> dict:
    return {
        "time_window": extract_time_window(question, now),
        "subsystem": extract_subsystem(question),
    }
