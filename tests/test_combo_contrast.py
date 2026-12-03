import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from agromig.advisor import AdvisorWindow
from agromig.comparison import ComparisonDialog
from agromig.journal import JournalWindow


class EmptyRepository:
    def list_runs(self):
        return []

    def list_scenarios(self):
        return []


class ComboContrastTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        old_palette = self.app.palette()
        old_style = self.app.style().objectName()
        self.addCleanup(self.app.setPalette, old_palette)
        if old_style:
            self.addCleanup(self.app.setStyle, old_style)
        self.app.setStyle("Fusion")
        # A dark system palette must never provide one half of a custom colour pair.
        bad = QPalette(old_palette)
        for role in (QPalette.Window, QPalette.Base, QPalette.WindowText, QPalette.Text,
                     QPalette.Button, QPalette.ButtonText, QPalette.Highlight, QPalette.HighlightedText):
            bad.setColor(role, QColor("#151515"))
        self.app.setPalette(bad)

    def _rendered_colours(self, view, row):
        area = view.visualRect(view.model().index(row, 0))
        picture = view.viewport().grab().toImage().copy(area)
        return {picture.pixelColor(x, y).name()
                for y in range(picture.height()) for x in range(picture.width())}

    def _check_dropdown(self, window, combo):
        window.show()
        combo.setFocus()
        self.app.processEvents()
        closed = combo.palette()
        self.assertIn(closed.color(QPalette.ButtonText).name(), ("#203732", "#1b332f"))
        combo.showPopup()
        self.app.processEvents()
        view = combo.view()
        self.assertTrue(view.isVisible())
        try:
            for group in (QPalette.Active, QPalette.Inactive):
                palette = view.palette()
                self.assertEqual(palette.color(group, QPalette.Base).name(), "#ffffff")
                self.assertEqual(palette.color(group, QPalette.Text).name(), "#203732")
                self.assertEqual(palette.color(group, QPalette.Highlight).name(), "#116657")
                self.assertEqual(palette.color(group, QPalette.HighlightedText).name(), "#ffffff")
            self.assertIn("#116657", self._rendered_colours(view, 0))
            self.assertIn("#ffffff", self._rendered_colours(view, 1))

            QTest.keyClick(view, Qt.Key_Down)
            self.assertEqual(view.currentIndex().row(), 1)
            self.assertTrue({"#116657", "#ffffff"} <= self._rendered_colours(view, 1))
            QTest.keyClick(view, Qt.Key_Return)
            self.assertEqual(combo.currentIndex(), 1)

            combo.showPopup()
            self.app.processEvents()
            third_row = view.visualRect(view.model().index(2, 0)).center()
            QTest.mouseMove(view.viewport(), third_row)
            self.app.processEvents()
            self.assertEqual(view.currentIndex().row(), 2)
            self.assertIn("#116657", self._rendered_colours(view, 2))
            QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=third_row)
            self.assertEqual(combo.currentIndex(), 2)
        finally:
            combo.hidePopup()
            window.hide()

    def test_journal_advisor_and_comparison_draw_readable_dropdowns(self):
        repository = EmptyRepository()
        journal = JournalWindow(repository)
        journal._new_run()
        advisor = AdvisorWindow(repository)
        comparison = ComparisonDialog(repository)
        comparison.scenario_selector.addItems(["Сценарий 1", "Сценарий 2", "Сценарий 3"])
        for window, combo in ((journal, journal.editor.machine_model),
                              (advisor, advisor.form.machine_model),
                              (comparison, comparison.scenario_selector)):
            self.addCleanup(window.deleteLater)
            with self.subTest(window=window.windowTitle()):
                self._check_dropdown(window, combo)
