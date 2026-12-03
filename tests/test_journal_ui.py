import os
import unittest
from copy import deepcopy
from datetime import datetime
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from agromig.journal import JournalWindow
from agromig.journal_editors import TemperatureDialog
from agromig.repository import RepositoryError, RevisionConflictError


class JournalRepository:
    def __init__(self):
        self.revisions = []
        self.operations = {}
        self.lose_reply = False

    def list_runs(self):
        return deepcopy(self.revisions[-1:])

    def get_run(self, run_id, revision=None):
        latest = self.revisions[(revision - 1) if revision else -1]
        assert latest["id"] == run_id
        return deepcopy(latest)

    def run_history(self, run_id):
        return deepcopy(
            [item for item in reversed(self.revisions) if item["id"] == run_id]
        )

    def save_run(self, run, operation_id=None):
        if operation_id in self.operations:
            request, result = self.operations[operation_id]
            assert request == run
            return deepcopy(result)
        if run["revision"] != len(self.revisions):
            raise RevisionConflictError("Карточка уже изменена.")
        item = deepcopy(run)
        item.update(
            id=run.get("id") or str(uuid4()),
            revision=run["revision"] + 1,
            saved_at=datetime.now().astimezone().isoformat(),
        )
        self.revisions.append(item)
        self.operations[operation_id] = (deepcopy(run), deepcopy(item))
        if self.lose_reply:
            self.lose_reply = False
            raise RepositoryError("Соединение прервано.")
        return deepcopy(item)


class JournalUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.repo = JournalRepository()
        self.window = JournalWindow(self.repo)
        self.window._new_run()
        editor = self.window.editor
        editor.machine_model.setCurrentIndex(editor.machine_model.findData("B"))
        editor.machine_id.setEditText("Сушилка Б-1")
        editor.lot.setText("П-024")
        editor.run_date.setText("02.12.2026")
        editor.source.setCurrentIndex(editor.source.findData("Имитация"))
        editor.crop.setCurrentIndex(editor.crop.findData("Пшеница"))
        editor.purpose.setCurrentIndex(editor.purpose.findData("Пищевое"))
        editor.use.setCurrentIndex(editor.use.findData("На помол"))
        editor.numbers["layer_mm"].setText("0,25 м")
        editor.numbers["density"].setText("0,85 т/м³")
        sample = editor.sample_forms["in"].fields
        QTest.keyClicks(sample["moisture"], "19,0")
        sample["time"].setText("02.12.2026 09:10+03:00")

    def tearDown(self):
        self.window.deleteLater()

    def test_inlet_outlet_and_immutable_history(self):
        editor = self.window.editor
        self.assertTrue(editor.dirty)
        editor._save()
        self.assertEqual(editor.status.text(), "Ожидает выходной пробы")
        inlet = editor.run["samples"][0]
        self.assertEqual(inlet["time"], "2026-12-02T09:10:00+03:00")
        self.assertEqual(inlet["meter_error"], 1.5)
        self.assertEqual(editor.run["density"], 850)
        self.assertEqual(editor.run["layer_mm"], 250)

        outlet = editor.sample_forms["out"].fields
        QTest.keyClicks(outlet["moisture"], "14,2")
        editor._save()
        self.assertEqual(editor.status.text(), "Выходная проба внесена")
        self.assertEqual(editor.history.rowCount(), 2)
        self.assertEqual(editor.run["samples"][0]["id"], inlet["id"])
        self.assertEqual(len(self.repo.get_run(editor.run["id"], 1)["samples"]), 1)

        self.window._show_passes()
        self.assertIn("Имитация", self.window.table.item(0, 5).text())
        self.window._open_selected(0)
        self.assertEqual(
            self.window.editor.sample_forms["out"].fields["moisture"].text(), "14,2"
        )

    def test_retry_and_conflict_keep_unsaved_values(self):
        editor = self.window.editor
        self.repo.lose_reply = True
        editor._save()
        self.assertTrue(editor.dirty)
        self.assertIn("Не сохранено", editor.notice.text())
        editor._save()
        self.assertEqual(len(self.repo.revisions), 1)

        self.repo.save_run({**editor.run, "author": "Дежурный"}, str(uuid4()))
        QTest.keyClicks(editor.sample_forms["out"].fields["moisture"], "15,0")
        editor._save()
        self.assertFalse(editor.conflict.isHidden())
        self.assertTrue(editor.dirty)
        self.assertIn("Дежурный", editor.notice.text())
        self.assertEqual(editor.sample_forms["out"].fields["moisture"].text(), "15,0")

    def test_paired_temperatures_keep_raw_source_values(self):
        editor = self.window.editor
        dialog = TemperatureDialog("air", [], editor)
        dialog.temps["left"].setText("76")
        self.assertIn("известно только среднее", dialog.average.text())
        dialog.temps["right"].setText("68")
        self.assertIn("72 °C", dialog.average.text())
        values = dialog.collect()
        self.assertEqual([row["value"] for row in values], [76, 68])
        self.assertEqual(values[0]["reading_group"], values[1]["reading_group"])


if __name__ == "__main__":
    unittest.main()
