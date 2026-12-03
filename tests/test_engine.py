import unittest

from agromig import catalog, engine


_WHEAT = {
    "machine_model": "B",
    "machine_id": "Машина-01",
    "crop": "Пшеница",
    "variant": "Мягкая",
    "purpose": "Пищевое",
    "use": "На помол",
    "moisture_in": 19,
    "meter_error": 1.5,
    "grain_temp": 20,
    "ambient_temp": 20,
    "ambient_rh": 60,
    "layer_mm": 250,
    "density": 850,
    "target": 14,
    "tolerance": 0.2,
    "air_limit": 72,
}
_SETTINGS = {
    "speed_pct": 16, "air_temp": 72, "fan_pct": 100, "cooling_pct": 100, "layer_mm": 250,
}


class EngineTest(unittest.TestCase):
    def test_selects_discrete_control_values_for_wheat_and_reports_meter_error(self):
        result = engine.recommend(_WHEAT)
        self.assertEqual(result["status"], "Номинальное попадание")
        for key, value in _SETTINGS.items():
            self.assertEqual(result["settings"][key], value)
        self.assertAlmostEqual(result["moisture_out"], 14.06578, places=4)
        self.assertAlmostEqual(result["grain_temp_out"], 19.59856, places=4)
        self.assertAlmostEqual(result["moisture_low"], 12.69016, places=4)
        self.assertAlmostEqual(result["moisture_high"], 15.53350, places=4)
        self.assertAlmostEqual(result["throughput"], 4.896)
        self.assertAlmostEqual(result["required_water_kg_t"], 58.1395349)
        actual = engine.predict(_WHEAT, {**_SETTINGS, "speed_pct": 18})
        self.assertGreater(actual["moisture_out"], result["moisture_out"])

    def test_regular_scan_preserves_authoritative_zone_geometries(self):
        examples = (
            ("B", 16, 72, 100, 14.07), ("C", 16, 72, 100, 13.99), ("D", 19, 68, 95, 13.96),
            ("F", 25, 72, 100, 14.14), ("H", 22, 72, 100, 14.16), ("I", 31, 72, 100, 14.19),
            ("J", 31, 72, 100, 14.17), ("K", 36, 72, 100, 14.18), ("L", 34, 72, 100, 14.12),
            ("M", 41, 72, 100, 14.12), ("N", 38, 72, 100, 14.16),
        )
        for model, speed, agent, fan, moisture in examples:
            with self.subTest(model=model):
                result = engine.predict(
                    {**_WHEAT, "machine_model": model},
                    {**_SETTINGS, "speed_pct": speed, "air_temp": agent, "fan_pct": fan},
                )
                self.assertAlmostEqual(round(result["moisture_out"], 2), moisture)
                self.assertEqual(len(result["zones"]), 3 if model == "N" else 2)
        self.assertEqual(result["zones"][1]["label"], "Досушка")
        self.assertEqual(result["zones"][1]["airflow_m3h"], 55000)

    def test_seed_and_oil_rules_are_distinct(self):
        seed = engine.resolve_limits({**_WHEAT, "purpose": "Семенное", "use": "", "air_limit": 55})
        self.assertEqual((seed["air_max"], seed["grain_limit"], seed["max_drop"]), (55, 45, 6))
        with self.assertRaises(ValueError):
            engine.resolve_limits({**_WHEAT, "purpose": "Семенное", "use": "", "air_limit": 72})
        oil = engine.resolve_limits({"crop": "Рапс", "purpose": "Пищевое", "use": "Для масла", "moisture_in": 10})
        rape_seed = engine.resolve_limits({"crop": "Рапс", "purpose": "Семенное", "moisture_in": 10})
        self.assertEqual((oil["air_max"], oil["grain_max"]), (70, 50))
        self.assertEqual((rape_seed["air_max"], rape_seed["grain_max"]), (50, 40))
        self.assertIsNone(oil["max_drop"])

    def test_layer_intersection_at_exact_or_uncertain_threshold(self):
        for crop, measured, error, layer in (("Пшеница", 17, 0, 300), ("Кукуруза", 29, 1.5, 250)):
            with self.subTest(crop=crop):
                limits = engine.resolve_limits({"crop": crop, "moisture_in": measured, "meter_error": error})
                self.assertEqual((limits["layer_min_mm"], limits["layer_max_mm"]), (layer, layer))

    def test_incomplete_passport_preserves_mechanical_values(self):
        self.assertEqual(len(catalog.MODELS), 25)
        self.assertNotEqual(catalog.MODELS["35(J)"].max_speed_mh, catalog.MODELS["35(J)"].counter.max_speed_mh)
        result = engine.predict({**_WHEAT, "machine_model": "6"}, _SETTINGS)
        self.assertIsNone(result["moisture_out"])
        self.assertAlmostEqual(result["throughput"], 4.896)
        self.assertAlmostEqual(result["speed_mh"], 11.52)

    def test_reference_uses_actual_prior_removal_to_rescale_speed(self):
        without_zones = {**_WHEAT, "machine_model": "A", "meter_error": 0}
        reference = {
            "inputs": without_zones, "settings": {**_SETTINGS, "speed_pct": 30},
            "moisture_out": 14, "outlet_meter_error": 0, "run_id": "опорный",
        }
        goal = {**without_zones, "reference": reference, "target": 15}
        result = engine.recommend(goal)
        self.assertEqual(result["basis"], "По опорному проходу")
        self.assertEqual(result["settings"]["speed_pct"], 37)
        self.assertEqual(result["reference_run_id"], "опорный")
        self.assertAlmostEqual(result["moisture_out"], 14.99274, places=5)
        self.assertIsNone(result["grain_temp_out"])
        other_machine = engine.recommend({**goal, "machine_id": "другая машина"})
        self.assertFalse(other_machine["settings"])

    def test_recuperation_and_pressure_use_distinct_input_units(self):
        inputs = {
            **_WHEAT, "crop": "Кукуруза", "variant": "", "purpose": "Фуражное", "use": "",
            "moisture_in": 28, "air_limit": 110,
            "pressure_reference": {"pressure_kpa": 0.55, "fan_pct": 100, "air_temp": 90, "layer_mm": 250},
        }
        setting = {**_SETTINGS, "air_temp": 90}
        open_duct = engine.predict(inputs, setting)
        closed_duct = engine.predict(inputs, {**setting, "recirculation": False})
        self.assertGreater(open_duct["recirculated_fraction"], 0)
        self.assertLess(open_duct["heating_kw"], closed_duct["heating_kw"])
        self.assertAlmostEqual(open_duct["pressure_kpa"], 0.55)
        self.assertAlmostEqual(engine.predict(inputs, {**setting, "fan_pct": 95})["pressure_kpa"], 0.55 * 0.95**2)

    def test_historical_readings_are_used_without_overwriting_operator_setpoints(self):
        baseline = engine.predict(_WHEAT, _SETTINGS)
        actual = engine.predict(
            _WHEAT, {**_SETTINGS, "air_temp_measured": 68, "pressure_kpa": 0.8, "grain_limit": 35},
        )
        self.assertEqual(actual["settings"]["air_temp"], 72)
        self.assertEqual(actual["settings"]["air_temp_measured"], 68)
        self.assertEqual(actual["settings"]["grain_limit"], 35)
        self.assertEqual(actual["pressure_source"], "Введённый замер")
        self.assertGreater(actual["moisture_out"], baseline["moisture_out"])
        self.assertIn("Измеренное давление выходит за ориентир продувки", actual["notes"])
        restricted = engine.predict(_WHEAT, {**_SETTINGS, "hot_damper_pct": 50})
        self.assertIsNone(restricted["moisture_out"])
        self.assertTrue(any("заслонки" in note for note in restricted["notes"]))

    def test_unknown_rapeseed_removal_limit_marks_candidate_as_preliminary(self):
        inputs = {
            **_WHEAT, "crop": "Рапс", "variant": "Канола", "use": "Для масла",
            "air_limit": 65, "layer_mm": 200, "moisture_in": 14, "meter_error": 0,
            "target": 10, "tolerance": 3,
        }
        open_limit = engine.recommend(inputs)
        self.assertEqual(open_limit["status"], "Предварительный прогноз. Требуется предел влагосъёма")
        self.assertIsNotNone(open_limit["moisture_out"])
        closed_limit = engine.recommend({**inputs, "max_drop": 7, "limit_source": "Карта партии"})
        self.assertEqual(closed_limit["status"], "Цель достигается во всём проверенном диапазоне")
        self.assertTrue(any(rule["source"] == "Карта партии" for rule in closed_limit["limits"]["rules"]))

    def test_saved_numeric_snapshot_captures_machine_and_isotherm(self):
        prediction = engine.predict({**_WHEAT, "machine_model": "35(J)", "max_speed_mh": 72}, _SETTINGS)
        snapshot = prediction["snapshots"]
        self.assertEqual(snapshot["passport"]["active_max_speed_mh"], 72)
        self.assertEqual(snapshot["passport"]["max_speed_mh"], 78)
        self.assertEqual(snapshot["passport"]["zones"][0]["nominal_air_m3h"], 116000)
        self.assertAlmostEqual(snapshot["kinetics"]["isotherm"]["a"], 0.000012299)

    def test_conflicting_counter_and_passport_speed_replay_both_calibrations(self):
        inputs = {**_WHEAT, "machine_model": "35(J)"}
        prediction = engine.predict(inputs, _SETTINGS)
        recommendation = engine.recommend(inputs)
        for result in (prediction, recommendation):
            with self.subTest(status=result["status"]):
                second = result["alternative"]
                self.assertTrue(result["conditional_on_speed_scale"])
                self.assertEqual(result["max_speed_mh"], 78)
                self.assertEqual(second["max_speed_mh"], 72)
                self.assertEqual(second["speed_scale_source"], catalog.COUNTER_SOURCE)
                self.assertIsNotNone(second["settings"]["speed_pct"])
                self.assertIsNotNone(second["moisture_out"])
                self.assertIsNotNone(second["throughput"])
                self.assertTrue(any("шкале счётчика 72" in note for note in result["notes"]))
        self.assertLess(prediction["alternative"]["throughput"], prediction["throughput"])
        self.assertLess(prediction["alternative"]["moisture_out"], prediction["moisture_out"])
        self.assertNotEqual(recommendation["settings"]["speed_pct"], recommendation["alternative"]["settings"]["speed_pct"])
        explicit = engine.predict({**inputs, "max_speed_mh": 72}, _SETTINGS)
        self.assertNotIn("alternative", explicit)
        self.assertFalse(explicit.get("conditional_on_speed_scale"))
        self.assertEqual(explicit["moisture_out"], prediction["alternative"]["moisture_out"])

    def test_invalid_or_stationary_data_produces_a_clear_outcome(self):
        with self.assertRaises(ValueError):
            engine.predict({**_WHEAT, "ambient_rh": 105}, _SETTINGS)
        stopped = engine.predict(_WHEAT, {"speed_pct": 0})
        self.assertEqual(stopped["throughput"], 0)
        self.assertIsNone(stopped["moisture_out"])
        result = engine.recommend({**_WHEAT, "layer_mm": 350})
        self.assertIn("Толщина слоя", result["status"])


if __name__ == "__main__":
    unittest.main()
