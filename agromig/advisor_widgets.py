"""Общие виджеты расчёта и сравнения, форматирование чисел и времени."""

from __future__ import annotations

import math
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from PySide6.QtCore import QDateTime, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateTimeEdit,
    QFrame,
    QGridLayout,
    QHBoxLayout,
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


ADVISOR_STYLE = """
QWidget#advisor { background: #F2F1EB; color: #1B332F; }
QWidget#advisor QLabel { color: #1B332F; background: transparent; }
QWidget#advisor QLabel[muted="true"] { color: #536B63; }
QWidget#advisor QLabel[headline="true"] { font-size: 32px; font-weight: 700; }
QWidget#advisor QLabel[section="true"] { font-size: 20px; font-weight: 650; }
QWidget#advisor QLabel[metric="true"] { font-size: 27px; font-weight: 700; }
QWidget#advisor QLabel[notice="true"] { color: #784B19; }
QWidget#advisor QFrame#advisorRail { background: #17352F; }
QWidget#advisor QFrame#advisorRail QLabel { color: #E8F0EB; }
QWidget#advisor QFrame#advisorRail QLabel[brand="true"] { font-size: 31px; font-weight: 700; }
QWidget#advisor QFrame#advisorRail QLabel[muted="true"] { color: #B5CDC2; }
QWidget#advisor QFrame#advisorRail QPushButton {
    background: transparent; color: #DCE9E1; border: 0; border-radius: 6px;
    text-align: left; padding: 10px 12px; font-weight: 550;
}
QWidget#advisor QFrame#advisorRail QPushButton:checked,
QWidget#advisor QFrame#advisorRail QPushButton:hover { background: #295348; color: white; }
QWidget#advisor QFrame[card="true"] {
    background: #FFFFFF; border: 1px solid #D0DBD2; border-radius: 12px;
}
QWidget#advisor QFrame#advisorOutcome {
    background: #EBF3EE; border: 1px solid #D2E2D6; border-radius: 8px;
}
QWidget#advisor QFrame[separator="true"] { border: 0; background: #D5DDD4; }
QWidget#advisor QScrollArea { border: 0; background: transparent; }
QWidget#advisor QScrollArea QWidget#advisorScrollContents { background: transparent; }
QWidget#advisor QLineEdit, QWidget#advisor QComboBox, QWidget#advisor QDateTimeEdit {
    background: #F7F9F6; color: #1B332F; border: 1px solid #CDD9D0;
    border-radius: 6px; min-height: 30px; padding: 3px 8px;
    selection-background-color: #116657; selection-color: #FFFFFF;
}
QWidget#advisor QLineEdit:focus, QWidget#advisor QComboBox:focus,
QWidget#advisor QDateTimeEdit:focus { border-color: #177765; }
QWidget#advisor QLineEdit:disabled, QWidget#advisor QComboBox:disabled,
QWidget#advisor QDateTimeEdit:disabled { background: #EDF0EB; color: #51645C; }
QWidget#advisor QPushButton {
    background: #FFFFFF; color: #1B332F; border: 1px solid #B9CEC1;
    border-radius: 6px; min-height: 29px; padding: 5px 13px; font-weight: 600;
}
QWidget#advisor QPushButton:hover { background: #EAF3ED; }
QWidget#advisor QPushButton[primary="true"] {
    background: #116657; color: white; border-color: #116657;
}
QWidget#advisor QPushButton[primary="true"]:hover { background: #0D574A; }
QWidget#advisor QPushButton:disabled {
    background: #E9EDE7; color: #64746E; border-color: #D3DDD3;
}
QWidget#advisor QPushButton:focus { border-color: #278272; }
QWidget#advisor QPushButton[tab="true"] {
    background: transparent; border: 0; border-radius: 0;
    color: #536B63; padding: 8px 0; margin-right: 22px;
}
QWidget#advisor QPushButton[tab="true"]:checked {
    border-bottom: 3px solid #116657; color: #116657;
}
QWidget#advisor QTableWidget {
    background: white; alternate-background-color: #F7F9F6; color: #1B332F;
    gridline-color: #D5DDD4; border: 1px solid #D0DBD2;
    selection-background-color: #DCEDE3; selection-color: #15362B;
}
QWidget#advisor QHeaderView::section {
    color: #274B3E; background: #EBF3EE; padding: 6px; border: 0;
    border-bottom: 1px solid #D5DDD4; font-weight: 600;
}
""" + COMBO_POPUP_STYLE


def heading(text: str, kind: str = "section") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setProperty(kind, True)
    return label


def note(text: str = "", *, warning: bool = False) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setProperty("notice" if warning else "muted", True)
    label.setWordWrap(True)
    return label


def button(text: str, *, primary: bool = False) -> QPushButton:
    widget = QPushButton(text)
    widget.setProperty("primary", primary)
    return widget


def card(title: str) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setProperty("card", True)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 15, 18, 15)
    layout.setSpacing(12)
    layout.addWidget(heading(title))
    return frame, layout


def horizontal() -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    return layout


def field_grid() -> QGridLayout:
    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(12)
    grid.setVerticalSpacing(9)
    grid.setColumnStretch(0, 1)
    grid.setColumnStretch(1, 1)
    return grid


def add_field(grid: QGridLayout, row: int, column: int, title: str, widget: QWidget, span: int = 1) -> None:
    layout = QVBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    label = QLabel(title)
    label.setProperty("muted", True)
    label.setBuddy(widget)
    widget.setAccessibleName(title)
    layout.addWidget(label)
    layout.addWidget(widget)
    grid.addLayout(layout, row, column, 1, span)


def add_choice(combo: QComboBox, rows: Iterable[tuple[str, Any]], selected: Any = None) -> None:
    """Заполняет список видимыми названиями и значениями для логики приложения."""
    combo.clear()
    for label, key in rows:
        combo.addItem(label, key)
    index = combo.findData(selected)
    combo.setCurrentIndex(index if index >= 0 else 0)


def text(value: Any, suffix: str = "", precision: int | None = None) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, (int, float)):
        if precision is None:
            value = f"{value:.3f}".rstrip("0").rstrip(".")
        else:
            value = f"{value:.{precision}f}"
        value = value.replace(".", ",")
    return f"{value}{suffix}"


def set_number(field: QLineEdit, value: Any) -> None:
    """Выводит число в редактируемое поле с запятой и без округления."""
    if isinstance(value, float):
        rendered = repr(value).replace(".", ",")
        if rendered.endswith(",0"):
            rendered = rendered[:-2]
    else:
        rendered = "" if value is None else str(value)
    field.setText(rendered)


def number(field: QLineEdit, *, minimum: float | None = None, maximum: float | None = None) -> float | None:
    """Разбирает конечное число. Пустое поле возвращает None."""
    source = field.text().strip()
    if not source:
        return None
    title = field.accessibleName()
    try:
        value = float(source.replace("−", "-").replace(",", "."))
    except ValueError:
        raise ValueError(f"Введите число в поле «{title}».") from None
    if not math.isfinite(value):
        raise ValueError(f"Введите конечное число в поле «{title}».")
    if minimum is not None and value < minimum:
        raise ValueError(f"Минимум для поля «{title}» — {text(minimum)}.")
    if maximum is not None and value > maximum:
        raise ValueError(f"Максимум для поля «{title}» — {text(maximum)}.")
    return value


def date_edit() -> QDateTimeEdit:
    field = QDateTimeEdit(QDateTime.currentDateTime())
    field.setCalendarPopup(True)
    field.setDisplayFormat("dd.MM.yyyy HH:mm")
    # Минимальное значение хранит состояние «Время не указано».
    field.setMinimumDateTime(QDateTime.fromString("1900-01-01T00:00:00", Qt.DateFormat.ISODate))
    field.setSpecialValueText("Время не указано")
    return field


def set_date(field: QDateTimeEdit, value: Any) -> None:
    if isinstance(value, datetime):
        value = value.isoformat()
    parsed = QDateTime.fromString(value or "", Qt.DateFormat.ISODate)
    field.setDateTime(parsed.toLocalTime() if parsed.isValid() else field.minimumDateTime())


def date_value(field: QDateTimeEdit) -> str | None:
    """Возвращает введённое время в ISO 8601 с местным смещением."""
    dt = field.dateTime()
    if dt == field.minimumDateTime():
        return None
    return dt.toPython().astimezone().isoformat()


def display_date(value: Any) -> str:
    if isinstance(value, datetime):
        value = value.isoformat()
    if not value:
        return "—"
    parsed = QDateTime.fromString(str(value), Qt.DateFormat.ISODate)
    return parsed.toLocalTime().toString("dd.MM.yyyy HH:mm") if parsed.isValid() else str(value)


def table(headers: list[str], *, stretch: int | None = None) -> QTableWidget:
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.verticalHeader().hide()
    widget.setAlternatingRowColors(True)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    header = widget.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    if stretch is not None:
        header.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    else:
        header.setStretchLastSection(True)
    return widget


def fill_table(widget: QTableWidget, rows: list[list[str]]) -> None:
    widget.clearContents()
    widget.setRowCount(len(rows))
    for row_index, row in enumerate(rows):
        for column, value in enumerate(row):
            widget.setItem(row_index, column, QTableWidgetItem(value))


def scroll_area() -> tuple[QScrollArea, QWidget]:
    area = QScrollArea()
    area.setWidgetResizable(True)
    contents = QWidget()
    contents.setObjectName("advisorScrollContents")
    area.setWidget(contents)
    return area, contents


def font() -> QFont:
    return QFont("Segoe UI", 10)
