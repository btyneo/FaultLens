"""Fast checks for the agents.  Run:  python -m unittest discover tests

Tests that need the MetroPT CSV in data/raw/ are skipped when it is absent.
"""

import unittest
from pathlib import Path

import pandas as pd

from agents.diagnosis import diagnose, NO_ANOMALY
from agents.interfaces import AnomalyFlag, DiagnosisResult
from agents.recommendation import make_recommendation
from agents.router import route

DATA_END = pd.Timestamp("2020-09-01 03:59:50")
HAVE_DATA = any((Path(__file__).resolve().parent.parent / "data" / "raw").glob("*.csv"))


class RouterTests(unittest.TestCase):
    def window(self, q):
        tw = route(q, now=DATA_END)["time_window"]
        return tw["start"], tw["end"]

    def test_single_dates_cover_the_whole_day(self):
        for q in ["on 2020-04-18", "on 18 April 2020", "on April 18, 2020", "april 18 2020"]:
            self.assertEqual(self.window(q), ("2020-04-18T00:00:00Z", "2020-04-18T23:59:59Z"), q)

    def test_explicit_range_with_times(self):
        self.assertEqual(self.window("between 2020-05-29 23:30 and 2020-05-30 06:00"),
                         ("2020-05-29T23:30:00Z", "2020-05-30T06:00:00Z"))

    def test_relative_phrases_count_back_from_end_of_data(self):
        self.assertEqual(self.window("anything in the last 24 hours?"),
                         ("2020-08-31T03:59:50Z", "2020-09-01T03:59:50Z"))

    def test_subsystem_keywords_use_graph_names(self):
        self.assertEqual(route("is the motor ok?")["subsystem"], "Compressor")
        self.assertEqual(route("check the air dryer towers")["subsystem"], "Air Dryer")
        self.assertEqual(route("any reservoir pressure drop?")["subsystem"], "Air Control Panel")
        self.assertIsNone(route("anything odd?")["subsystem"])


class DiagnosisTests(unittest.TestCase):
    def test_nothing_flagged(self):
        self.assertEqual(diagnose([]), NO_ANOMALY)

    def test_unknown_sensors_are_ignored(self):
        self.assertEqual(diagnose([AnomalyFlag("vibration_motor_3", "2020-01-01T00:00:00", 2.0)]), NO_ANOMALY)

    def test_confidence_rises_with_corroboration(self):
        one = diagnose([AnomalyFlag("Oil_level", "t1", 5)])
        two = diagnose([AnomalyFlag("Oil_level", "t1", 5), AnomalyFlag("Oil_temperature", "t1", 5)])
        self.assertEqual(two.subsystem, "Compressor")
        self.assertEqual(two.likely_failure, "oil leak")
        self.assertGreater(two.confidence, one.confidence)

    def test_earliest_subsystem_wins(self):
        d = diagnose([AnomalyFlag("TP3", "2020-04-18T02:00:00", 9), AnomalyFlag("DV_pressure", "2020-04-18T01:00:00", 9)])
        self.assertEqual(d.subsystem, "Air Dryer")

    def test_nonstop_compressor_load_means_air_leak_downstream(self):
        # the compressor flags first, but it is only compensating -> the leak pattern wins
        d = diagnose([AnomalyFlag("COMP", "2020-04-18T01:00:00", 3.0),
                      AnomalyFlag("DV_pressure", "2020-04-18T02:00:00", 9)])
        self.assertEqual((d.subsystem, d.likely_failure), ("Air Control Panel", "air leak"))
        alone = diagnose([AnomalyFlag("COMP", "2020-04-18T01:00:00", 3.0)])
        self.assertLess(alone.confidence, d.confidence)


class DetectorTests(unittest.TestCase):
    def loaded_hours(self, comp):
        from agents.anomaly import loaded_run_hours
        idx = pd.date_range("2020-04-18", periods=len(comp), freq="10s")
        return loaded_run_hours(pd.DataFrame({"COMP": comp}, index=idx))

    def test_normal_cycling_never_reaches_an_hour(self):
        cycle = [0] * 30 + [1] * 96            # 5 min loaded, 16 min unloaded
        self.assertLess(self.loaded_hours(cycle * 20).max(), 0.1)

    def test_nonstop_load_is_measured_in_hours(self):
        self.assertAlmostEqual(self.loaded_hours([0] * 6 * 60 * 3).max(), 3.0, places=2)


class RecommendationTests(unittest.TestCase):
    def test_no_anomaly_means_no_action(self):
        self.assertIn("No action needed", make_recommendation(NO_ANOMALY, []))

    def test_mentions_failure_and_subsystem(self):
        rec = make_recommendation(DiagnosisResult("Compressor", "oil leak", 0.8), [AnomalyFlag("Oil_level", "t", 5)])
        self.assertIn("oil leak", rec)
        self.assertIn("Compressor", rec)


@unittest.skipUnless(HAVE_DATA, "MetroPT CSV not in data/raw/")
class PipelineTests(unittest.TestCase):
    def test_leak_day_pauses_for_approval_then_finishes(self):
        from agents.pipeline import start, decide
        s = start("Were there any air leaks on April 18, 2020?")
        self.assertNotEqual(s["diagnosis"].subsystem, "None")
        self.assertTrue(s["awaiting_approval"])
        final = decide(s["thread_id"], approved=False, note="test")
        self.assertEqual(final["decision"], {"approved": False, "note": "test"})
        self.assertFalse(final["awaiting_approval"])

    def test_healthy_day_is_clean(self):
        from agents.pipeline import start
        self.assertEqual(start("Any faults on 2020-08-15?")["diagnosis"], NO_ANOMALY)

    def test_window_without_data_stops_early(self):
        from agents.pipeline import start
        s = start("Any issues on January 5, 2021?")
        self.assertEqual(s["data_shape"][0], 0)
        self.assertIsNone(s["recommendation"])
        self.assertFalse(s["awaiting_approval"])


if __name__ == "__main__":
    unittest.main()
