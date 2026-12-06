"""Стиль журнала, общие поля ввода и преобразование измерений для хранения."""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .combo_style import COMBO_POPUP_STYLE


JOURNAL_STYLE = """
QMainWindow, QWidget#body, QWidget#scrollContent, QScrollArea, QWidget#qt_scrollarea_viewport {
    background: #f3f2ec;
    color: #203732;
}
QWidget { font: 10pt "Segoe UI"; color: #203732; }
QWidget#sidebar { background: #17352f; }
QWidget#sidebar QLabel { color: #eaf3ed; }
QLabel#brand { font-size: 30pt; font-weight: 700; }
QLabel#appName { font-size: 12pt; font-weight: 600; }
QLabel#asideNote { color: #b7cfc2; }
QPushButton[nav="true"] {
    background: transparent; color: #e5eee8;
    border: 0; border-radius: 6px; padding: 10px 12px; text-align: left;
}
QPushButton[nav="true"]:checked { background: #284c43; font-weight: 600; }
QPushButton[nav="true"]:hover { background: #315449; }
QLabel#heading { font-size: 27pt; font-weight: 700; }
QLabel#muted { color: #536a60; }
QLabel#badge {
    background: #e4eee6; color: #265a48; padding: 5px 11px;
    border-radius: 9px; font-weight: 600;
}
QLabel#notice { color: #815919; }
QFrame[card="true"] { background: #fff; border: 1px solid #d6e0d8; border-radius: 10px; }
QFrame[card="true"] QLabel { background: transparent; }
QLabel#cardTitle { font-size: 15pt; font-weight: 650; }
QLineEdit, QComboBox, QSpinBox {
    background: #fafbf8; color: #203732; border: 1px solid #d2ded5; border-radius: 5px;
    padding: 6px 8px; selection-background-color: #116657; selection-color: #FFFFFF;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QTableWidget:focus {
    border: 1px solid #116657;
}
QComboBox:disabled { background: #edf1ec; color: #51645c; }
QPushButton {
    background: #fff; border: 1px solid #bfd0c5; border-radius: 6px;
    padding: 7px 12px; font-weight: 600;
}
QPushButton:hover { background: #ecf4ec; }
QPushButton:pressed { background: #dcece1; }
QPushButton[primary="true"] { background: #116657; border-color: #116657; color: white; }
QPushButton[primary="true"]:hover { background: #0c584c; }
QPushButton:disabled { background: #edf1ec; border-color: #dce3db; color: #6b7c73; }
QPushButton[nav="true"]:focus { border: 1px solid #a7c8b7; }
QPushButton:focus { border: 1px solid #237865; }
QTabWidget::pane { border: 0; border-top: 1px solid #d1ded5; }
QTabBar::tab { background: transparent; color: #536a60; padding: 10px 12px; margin-right: 7px; }
QTabBar::tab:selected { border-bottom: 3px solid #116657; color: #116657; font-weight: 600; }
QScrollArea { border: 0; }
QTableWidget {
    background: #fff; alternate-background-color: #f8faf7; border: 1px solid #d6e0d8;
    border-radius: 6px; selection-background-color: #dcece2; selection-color: #203732;
    outline: 0;
}
QHeaderView::section {
    background: #edf2eb; color: #304941; font-weight: 600; padding: 7px 8px;
    border: 0; border-bottom: 1px solid #d6e0d8;
}
""" + COMBO_POPUP_STYLE


def action(text: str, *, primary: bool = False) -> QPushButton:
    button = QPushButton(text)
    if primary:
        button.setProperty("primary", True)
    return button


def label(text: str, role: str = "muted") -> QLabel:
    widget = QLabel(text)
    widget.setObjectName(role)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def line(placeholder: str = "") -> QLineEdit:
    field = QLineEdit()
    field.setPlaceholderText(placeholder)
    return field


def card(title: str) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setProperty("card", True)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(17, 14, 17, 17)
    layout.setSpacing(12)
    layout.addWidget(label(title, "cardTitle"))
    return frame, layout


def field_grid() -> QGridLayout:
    grid = QGridLayout()
    grid.setHorizontalSpacing(14)
    grid.setVerticalSpacing(6)
    return grid


def add_field(grid: QGridLayout, row: int, column: int, caption: str, field: QWidget) -> None:
    field_label = label(caption)
    field_label.setWordWrap(True)
    field_label.setBuddy(field)
    field.setAccessibleName(caption)
    grid.addWidget(field_label, row * 2, column)
    grid.addWidget(field, row * 2 + 1, column)
    grid.setColumnStretch(column, 1)


def scroll(content: QWidget) -> QScrollArea:
    scrolling = QScrollArea()
    content.setObjectName("scrollContent")
    scrolling.setWidgetResizable(True)
    scrolling.setWidget(content)
    return scrolling


def number(field: QLineEdit, caption: str, minimum: float | None = None,
           maximum: float | None = None, *, open_upper: bool = False,
           units: dict[str, float] | None = None) -> float | None:
    """Читает число, пересчитывает введённую единицу и проверяет допустимый диапазон."""
    value = field.text().strip().casefold()
    if not value:
        return None
    scale = 1.0
    for symbol, factor in (units or {}).items():
        if value.endswith(symbol):
            value = value.removesuffix(symbol).strip()
            scale = factor
            break
    try:
        result = float(value.replace(",", ".")) * scale
    except ValueError:
        result = math.nan
    if not math.isfinite(result):
        raise ValueError(f"В поле «{caption}» введите конечное число.")
    if minimum is not None and result < minimum:
        raise ValueError(f"В поле «{caption}» должно быть не меньше {display(minimum)}.")
    if maximum is not None and (result > maximum or open_upper and result == maximum):
        condition = "меньше" if open_upper else "не больше"
        raise ValueError(f"В поле «{caption}» должно быть {condition} {display(maximum)}.")
    return result


def display(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, float):
        return f"{value:.12g}".replace(".", ",")
    return str(value)


def read_date(field: QLineEdit) -> str:
    value = field.text().strip()
    for form in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, form).date().isoformat()
        except ValueError:
            continue
    raise ValueError("Укажите дату прохода в формате ДД.ММ.ГГГГ.")


def read_time(field: QLineEdit, caption: str) -> str | None:
    """Возвращает время в ISO 8601 со смещением. Без смещения берёт местное время."""
    value = field.text().strip()
    if not value:
        return None
    for form in (
        "%d.%m.%Y %H:%M", "%d.%m.%Y %H:%M:%S",
        "%d.%m.%Y %H:%M%z", "%d.%m.%Y %H:%M:%S%z",
    ):
        try:
            parsed = datetime.strptime(value, form)
            return (parsed if parsed.utcoffset() is not None else parsed.astimezone()).isoformat(timespec="seconds")
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(value)
        if "T" in value or " " in value:
            return (parsed if parsed.utcoffset() is not None else parsed.astimezone()).isoformat()
    except ValueError:
        pass
    raise ValueError(f"Укажите «{caption}» в формате ДД.ММ.ГГГГ ЧЧ:ММ.")


def show_date(value: str | date | None) -> str:
    if not value:
        return ""
    try:
        parsed = date.fromisoformat(value) if isinstance(value, str) else value
        return parsed.strftime("%d.%m.%Y")
    except ValueError:
        return str(value)


def show_time(value: str | datetime | None) -> str:
    """Показывает сохранённое время в часовом поясе компьютера."""
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
        local = parsed.astimezone()
        form = "%d.%m.%Y %H:%M:%S" if local.second else "%d.%m.%Y %H:%M"
        return local.strftime(form)
    except (ValueError, AttributeError):
        return str(value)


class RecordTable(QTableWidget):
    """Таблица просмотра, которая при двойном щелчке передаёт номер строки."""
    row_opened = Signal(int)

    def __init__(self, headers: list[str], *, min_height: int = 170):
        super().__init__(0, len(headers))
        self.setHorizontalHeaderLabels(headers)
        self.setMinimumHeight(min_height)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(34)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.cellDoubleClicked.connect(lambda row, _column: self.row_opened.emit(row))

    def set_records(self, records: list[list[Any]]) -> None:
        self.clearContents()
        self.setRowCount(len(records))
        for row, values in enumerate(records):
            for column, value in enumerate(values):
                literal = display(value)
                item = QTableWidgetItem(literal)
                item.setToolTip(literal)
                self.setItem(row, column, item)
