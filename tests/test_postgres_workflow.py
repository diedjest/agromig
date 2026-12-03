"""Сквозная проверка в отдельном временном PostgreSQL, включая оба окна."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from agromig.advisor import AdvisorWindow
from agromig.comparison import ComparisonDialog
from agromig.journal import JournalWindow
from agromig.localdb import local_dsn, stop_local
from agromig.repository import Repository, RevisionConflictError
from agromig.verification import compare


@unittest.skipUnless(os.environ.get("AGROMIG_TEST_POSTGRES") == "1",
                     "Для изолированной проверки PostgreSQL задайте AGROMIG_TEST_POSTGRES=1")
class PostgresWorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory(prefix="mig-db-test-")
        cls.addClassCleanup(folder.cleanup)
        home = Path(folder.name)
        cls.home = home
        cls.addClassCleanup(stop_local, home)
        cls.repo = Repository(local_dsn(home))
        cls.repo.initialize()
        cls.repo.initialize()

    def test_journal_to_suggestion_to_actual_speed(self):
        journal = JournalWindow(self.repo)
        advisor = AdvisorWindow(self.repo)
        self.addCleanup(journal.deleteLater)
        self.addCleanup(advisor.deleteLater)
        journal._new_run()
        form = journal.editor
        form.machine_model.setCurrentIndex(form.machine_model.findData("B"))
        form.machine_id.setEditText("Б-01")
        form.lot.setText("Контрольная партия")
        form.run_date.setText("02.11.2026")
        form.crop.setCurrentIndex(form.crop.findData("Пшеница"))
        form.purpose.setCurrentIndex(form.purpose.findData("Пищевое"))
        form.use.setCurrentIndex(form.use.findData("На помол"))
        form.variant.setCurrentIndex(form.variant.findData("Мягкая"))
        for key, value in (("ambient_temp", "20"), ("ambient_rh", "60"), ("layer_mm", "250"),
                           ("density", "850")):
            form.numbers[key].setText(value)
        for key, value in (("moisture", "19"), ("grain_temp", "20"), ("time", "02.11.2026 09:00+03:00")):
            form.sample_forms["in"].fields[key].setText(value)
        form._save()
        current = form.run
        self.assertEqual(current["status"], "Ожидает выходной пробы")
        inputs = self.repo.input_snapshot(current["id"], current["revision"])
        advisor._load({"title": "Проверка МИГ-В", "run_id": current["id"], "run_revision": current["revision"],
                       "inputs": {**inputs, "target": 14, "tolerance": 0.2, "air_limit": 72},
                       "mode": "recommend"})
        advisor._message = lambda title, message: self.fail(f"{title}: {message}")
        advisor._calculate()
        limit = time.monotonic() + 45
        while advisor._busy and time.monotonic() < limit:
            self.app.processEvents()
            time.sleep(.01)
        self.assertFalse(advisor._busy)
        self.assertEqual(advisor.result["settings"]["speed_pct"], 16)
        self.assertAlmostEqual(advisor.result["moisture_out"], 14.07, places=2)
        advisor._save()
        scenario = self.repo.get_scenario(advisor.record["id"])
        self.assertEqual(scenario["revision"], 1)
        self.assertEqual(self.repo.list_scenario_revisions(current["id"])[0]["id"], scenario["id"])

        outlet = form.sample_forms["out"].fields
        outlet["time"].setText("02.11.2026 09:47+03:00")
        QTest.keyClicks(outlet["moisture"], "15")
        outlet["grain_temp"].setText("20")
        form.intervals.append({"start": "2026-11-02T08:30:00+03:00", "phase": "steady",
                               "speed_pct": 18, "air_temp": 72, "fan_pct": 100, "cooling_pct": 100,
                               "recirculation": False})
        form._save()
        run = self.repo.get_run(current["id"])
        self.assertEqual((run["revision"], len(run["samples"])), (2, 2))
        self.assertEqual(len(self.repo.get_run(current["id"], 1)["samples"]), 1)
        self.assertEqual(len(self.repo.list_input_runs()[0]["samples"]), 1)
        self.assertNotIn("moisture_out", self.repo.input_snapshot(run["id"]))
        inlet, outlet = [next(s for s in run["samples"] if s["side"] == side) for side in ("in", "out")]
        report = compare(self.repo, run, scenario, inlet["id"], outlet["id"], True)
        self.assertTrue(report["comparable"], report["reasons"])
        self.assertEqual(report["actual"]["speed_pct"] - report["recommended"]["speed_pct"], 2)
        self.assertGreater(report["actual_prediction"]["moisture_out"], scenario["result"]["moisture_out"])
        self.assertAlmostEqual(report["signed_error"], report["actual_prediction"]["moisture_out"] - 15)
        self.assertAlmostEqual(report["interval_gap"], 0)
        self.assertEqual(self.repo.save_comparison(report), self.repo.save_comparison(report))
        self.assertEqual(len(self.repo.list_comparisons()), 1)
        self.assertEqual(self.repo.reference_snapshot(run["id"])["outlet_id"], outlet["id"])
        view = ComparisonDialog(self.repo, run["id"])
        self.addCleanup(view.deleteLater)
        view.scenario_selector.setCurrentIndex(1)
        view.same_portion.setChecked(True)
        view.calculate_button.click()
        self.assertTrue(view._result["comparable"])
        self.assertAlmostEqual(view._result["actual_prediction"]["moisture_out"], 14.60, places=2)
        reading_time = "2026-11-02T09:10:00+03:00"
        readings = [{"time": reading_time, "channel": "air_left", "unit": "°C", "value": 67},
                    {"time": reading_time, "channel": "air_right", "unit": "°C", "value": 69},
                    {"time": reading_time, "channel": "pressure", "unit": "кПа", "value": 0.55}]
        observed = compare(self.repo, {**run, "readings": readings}, scenario, inlet["id"], outlet["id"], True)
        self.assertEqual(observed["actual"]["air_temp"], 72)
        self.assertEqual(observed["actual"]["air_temp_measured"], 68)
        self.assertGreater(observed["actual_prediction"]["moisture_out"], report["actual_prediction"]["moisture_out"])
        for change in ({"source": "Имитация"}, {"intervals": [{**run["intervals"][0], "phase": "startup"}]}):
            excluded = compare(self.repo, {**run, **change}, scenario, inlet["id"], outlet["id"], True)
            self.assertFalse(excluded["comparable"])

    def test_retry_rollback_and_concurrent_revision(self):
        initial = {"lot": "Редакции", "machine_id": "Машина-2", "machine_model": "A", "date": "2026-11-01",
                   "run_no": 1, "samples": [], "intervals": [], "readings": []}
        token = str(uuid4())
        first = self.repo.save_run(initial, token)
        self.assertEqual(first, self.repo.save_run(initial, token))
        updated = self.repo.save_run({**first, "lot": "Номер уточнён"})
        with self.assertRaises(RevisionConflictError):
            self.repo.save_run({**first, "lot": "Устаревшая запись"})
        bad = deepcopy(updated)
        bad["samples"] = [{"side": "wrong", "moisture": 14}]
        with self.assertRaises(ValueError):
            self.repo.save_run(bad)
        self.assertEqual(self.repo.get_run(first["id"]), updated)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.repo.save_run, {**updated, "comment": text}) for text in ("А", "Б")]
            self.assertEqual(sum(f.exception() is None for f in futures), 1)
            self.assertEqual(sum(isinstance(f.exception(), RevisionConflictError) for f in futures), 1)

    def test_windows_entry_points(self):
        # Каждый ярлык запускает собственный процесс Qt и подключается к той же тестовой базе.
        check = """
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from agromig.__main__ import main
event_loop = QApplication.exec
def brief_loop(self):
    windows = [window for window in self.topLevelWidgets() if window.isVisible()]
    assert len(windows) == 1
    print(type(windows[0]).__name__)
    QTimer.singleShot(0, self.quit)
    return event_loop()
QApplication.exec = brief_loop
raise SystemExit(main([sys.argv[1]]))
"""
        env = {**os.environ, "AGROMIG_DATA_DIR": str(self.home), "QT_QPA_PLATFORM": "offscreen"}
        env.pop("AGROMIG_DSN", None)
        for command, window in (("journal", "JournalWindow"), ("advisor", "AdvisorWindow")):
            with self.subTest(command=command):
                result = subprocess.run([sys.executable, "-X", "utf8", "-c", check, command], env=env,
                                        capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
                self.assertIn(window.encode(), result.stdout)
