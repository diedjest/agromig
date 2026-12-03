import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from agromig.advisor import AdvisorWindow
from agromig.advisor_form import AdvisorForm
from agromig.engine import resolve_limits


_WHEAT = {
    "machine_model": "B", "crop": "Пшеница", "variant": "Мягкая", "purpose": "Пищевое",
    "use": "На помол", "moisture_in": 19, "meter_error": 1.5,
}


class AdvisorFormTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.form = AdvisorForm()
        self.form.load(_WHEAT, {}, "recommend")
        self.addCleanup(self.form.close)

    def test_seed_switch_clears_usage_and_food_restores_it(self):
        self.assertEqual(self.form.use.currentText(), "На помол")
        self.form.purpose.setCurrentIndex(self.form.purpose.findData("Семенное"))
        self.assertFalse(self.form.use.isEnabled())
        self.assertEqual(self.form.use.currentText(), "Для семян не применяется")
        inputs, _ = self.form.values("recommend")
        self.assertEqual(inputs["purpose"], "Семенное")
        self.assertIsNone(inputs["use"])
        self.assertEqual(resolve_limits(inputs)["air_max"], 55)
        self.form.purpose.setCurrentIndex(self.form.purpose.findData("Пищевое"))
        self.assertTrue(self.form.use.isEnabled())
        self.assertEqual(self.form.use.currentText(), "На помол")
        inputs, _ = self.form.values("recommend")
        self.assertEqual(inputs["use"], "На помол")
        self.assertEqual(resolve_limits(inputs)["air_max"], 72)

    def test_crop_changes_usage_options_and_clears_incompatible_variant(self):
        self.form.crop.setCurrentIndex(self.form.crop.findData("Ячмень"))
        self.assertEqual(self.form.use.findData("На помол"), -1)
        self.assertGreater(self.form.use.findData("На солод"), 0)
        inputs, _ = self.form.values("predict")
        self.assertIsNone(inputs["use"])
        self.assertIsNone(inputs["variant"])
        self.form.crop.setCurrentIndex(self.form.crop.findData("Рапс"))
        self.form.purpose.setCurrentIndex(self.form.purpose.findData("Не указано"))
        self.assertGreater(self.form.use.findData("Для масла"), 0)

    def test_legacy_scenario_does_not_display_inapplicable_prediction(self):
        window = AdvisorWindow(None)
        self.addCleanup(window.close)
        window._load({
            "inputs": dict(_WHEAT, purpose="семенной", use="помол"),
            "result": {"settings": {"air_temp": 72}, "moisture_out": 14.07},
        })
        inputs, _ = window.form.values("recommend")
        self.assertEqual(inputs["purpose"], "Семенное")
        self.assertIsNone(inputs["use"])
        self.assertTrue(window._stale)
        self.assertEqual(window.result_panel.moisture.text(), "—")
        self.assertEqual(window.result["moisture_out"], 14.07)


if __name__ == "__main__":
    unittest.main()
