import os
import unittest
from copy import deepcopy

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from agromig.comparison import ComparisonDialog, _summary
from agromig.engine import predict


_INLET_TIME = "2026-12-01T09:10:00+03:00"
_OUTLET_TIME = "2026-12-01T10:01:00+03:00"
_CONDITIONS = {
    "machine_model": "B", "machine_id": "014", "crop": "Пшеница", "variant": "Мягкая",
    "purpose": "Пищевое", "use": "На помол", "density": 850, "ambient_temp": 20,
    "ambient_rh": 60, "layer_mm": 250,
}
_INLET = {
    "id": "in-1", "side": "in", "time": _INLET_TIME, "moisture": 19,
    "meter_error": 1.5, "grain_temp": 20,
}
_OUTLET = {
    "id": "out-1", "side": "out", "time": _OUTLET_TIME, "moisture": 15,
    "meter_error": 1.5, "grain_temp": 19,
}
_ACTUAL = {"speed_pct": 18, "air_temp": 72, "layer_mm": 250, "fan_pct": 100, "cooling_pct": 100}


class FixtureRepository:
    def __init__(self):
        run = dict(
            _CONDITIONS, id="run-1", revision=2, date="2026-12-01", lot="П-024", run_no=1,
            samples=[_INLET, _OUTLET], readings=[],
            intervals=[dict(_ACTUAL, start="2026-12-01T09:00:00+03:00", phase="steady")],
        )
        self.runs = [deepcopy(run), deepcopy(dict(run, revision=1, samples=[_INLET]))]
        inputs = dict(
            _CONDITIONS, moisture_in=19, meter_error=1.5, grain_temp=20,
            sample_id="in-1", input_origin="journal", target=14, tolerance=.2, air_limit=72,
        )
        scenario = dict(
            id="plan-1", revision=1, run_id="run-1", run_revision=1, mode="recommend", inputs=inputs,
            title="Уставки до сушки", saved_at="2026-12-01T09:20:00+03:00",
            result=predict(inputs, dict(_ACTUAL, speed_pct=16)),
        )
        self.scenarios = [dict(scenario, revision=2, saved_at="2026-12-01T10:40:00+03:00"), scenario]
        self.archive = []

    def list_runs(self):
        return self.runs[:1]

    def run_history(self, identity):
        return self.runs

    def list_scenario_revisions(self, run_id):
        return self.scenarios

    def input_snapshot(self, run_id, revision, sample_id):
        return dict(
            _CONDITIONS, moisture_in=19, meter_error=1.5, grain_temp=20, sample_id=sample_id,
            cutoff=_INLET_TIME, run_id=run_id, run_revision=revision,
        )

    def save_comparison(self, result):
        self.archive.insert(0, deepcopy(result))

    def list_comparisons(self):
        return list(self.archive)


class ComparisonUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.repo = FixtureRepository()
        self.dialog = ComparisonDialog(self.repo, run_id="run-1")
        self.addCleanup(self.dialog.close)

    def test_partial_run_and_fact_without_scenario(self):
        self.dialog.scenario_selector.setCurrentIndex(0)
        self.assertFalse(self.dialog.calculate_button.isEnabled())
        self.assertEqual(self.dialog.details.readings.item(3, 1).text(), "15,00 %")
        self.assertEqual(self.dialog.details.controls.item(0, 2).text(), "18")
        self.dialog.revision_selector.setCurrentIndex(1)
        self.assertIsNone(self.dialog.outlet_selector.currentData())
        self.assertEqual(self.dialog.details.readings.item(3, 1).text(), "—")
        self.assertFalse(self.dialog.same_portion.isEnabled())

    def test_confirmation_and_forecast_use_actual_speed(self):
        self.dialog.scenario_selector.setCurrentIndex(2)
        self.dialog.calculate_button.click()
        self.assertIn("не подтверждена", self.dialog.details.status_reasons.text())
        self.assertFalse(self.dialog._result["comparable"])
        self.dialog.same_portion.setChecked(True)
        self.dialog.calculate_button.click()
        result = self.dialog._result
        self.assertTrue(result["comparable"])
        self.assertFalse(result["retrospective"])
        self.assertEqual(self.dialog.details.controls.item(0, 3).text(), "+2,00 п. п.")
        self.assertEqual(result["actual_prediction"]["settings"]["speed_pct"], 18)
        self.assertAlmostEqual(result["actual_prediction"]["moisture_out"], 14.600, places=2)
        self.assertAlmostEqual(result["signed_error"], -0.400, places=2)
        self.assertAlmostEqual(result["elapsed_min"], 51)

    def test_summary_separates_timing_and_deduplicates_same_pair(self):
        self.dialog.same_portion.setChecked(True)
        for scenario in (2, 1):
            self.dialog.scenario_selector.setCurrentIndex(scenario)
            self.dialog.calculate_button.click()
            self.dialog.save_button.click()
        self.dialog.tabs.setCurrentIndex(2)
        self.assertEqual(self.dialog.summary_tables[False].rowCount(), 1)
        self.assertEqual(self.dialog.summary_tables[True].rowCount(), 1)
        saved = self.repo.archive[0]
        self.assertEqual(_summary([saved, dict(saved, scenario_id="plan-2")])[0][1], "1")


if __name__ == "__main__":
    unittest.main()
