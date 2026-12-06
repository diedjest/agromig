"""Представление результата численной модели в карточке сценария."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QVBoxLayout, QWidget

from .advisor_widgets import heading, horizontal, note, text


_SETTING_ROWS = (
    ("speed_pct", "Скорость транспортёра", " %"),
    ("air_temp", "Температура агента", " °C"),
    ("grain_limit", "Предел нагрева зерна", " °C"),
    ("fan_pct", "Горячие вентиляторы", " % номинала"),
    ("cooling_pct", "Охлаждение", " % номинала"),
    ("layer_mm", "Толщина слоя", " мм"),
)


class ResultPanel(QWidget):
    """Показывает уставки, прогноз после охлаждения и значения по зонам."""
    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.settings = QWidget()
        settings_layout = QVBoxLayout(self.settings)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        settings_layout.setSpacing(5)
        self.setting_labels: dict[str, QLabel] = {}
        for key, title, _ in _SETTING_ROWS:
            row = horizontal()
            row.addWidget(note(title), 2)
            label = QLabel("—")
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            label.setStyleSheet("font-weight: 650;")
            row.addWidget(label, 2)
            self.setting_labels[key] = label
            settings_layout.addLayout(row)
            separator = QFrame()
            separator.setProperty("separator", True)
            separator.setFixedHeight(1)
            settings_layout.addWidget(separator)
        layout.addWidget(self.settings)

        outcome = QFrame()
        outcome.setObjectName("advisorOutcome")
        outcome_layout = QVBoxLayout(outcome)
        outcome_layout.setContentsMargins(14, 12, 14, 12)
        outcome_layout.setSpacing(8)
        outcome_layout.addWidget(note("После охлаждения"))
        row = horizontal()
        self.moisture = heading("—", "metric")
        row.addWidget(self.moisture)
        self.secondary = note()
        row.addWidget(self.secondary, 1)
        outcome_layout.addLayout(row)
        self.interval = note()
        outcome_layout.addWidget(self.interval)
        self.status = note("Введите условия и запустите расчёт.")
        outcome_layout.addWidget(self.status)
        layout.addWidget(outcome)

        self.supplement = QLabel()
        self.supplement.setTextFormat(Qt.TextFormat.PlainText)
        self.supplement.setWordWrap(True)
        self.supplement.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.supplement)
        self.zones = QWidget()
        self.zones_layout = QGridLayout(self.zones)
        self.zones_layout.setContentsMargins(0, 0, 0, 0)
        self.zones_layout.setHorizontalSpacing(10)
        self.zones_layout.setVerticalSpacing(5)
        layout.addWidget(self.zones)
        self.clear()

    def clear(self) -> None:
        self.render({})

    def render(self, result: dict[str, Any]) -> None:
        """Форматирует словарь модели. Пустой результат очищает прежний прогноз."""
        settings = result.get("settings") or {}
        limits = result.get("limits") or {}
        self.settings.setVisible(bool(settings))
        for key, _, suffix in _SETTING_ROWS:
            value = settings.get(key)
            if key == "grain_limit" and value is None:
                value = limits.get("grain_limit")
            display = text(value, suffix)
            if key in {"fan_pct", "cooling_pct"}:
                frequency = settings.get("fan_hz" if key == "fan_pct" else "cooling_hz")
                if frequency is not None:
                    display = f"{display} · {text(frequency, ' Гц')}" if value is not None else text(frequency, " Гц")
            self.setting_labels[key].setText(display)
        self.moisture.setText(text(result.get("moisture_out"), " %", 2))
        secondary = [
            text(result[key], suffix, precision)
            for key, suffix, precision in (
                ("grain_temp_out", " °C", 1),
                ("throughput", " т/ч на входе", 2),
            )
            if result.get(key) is not None
        ]
        self.secondary.setText("  ·  ".join(secondary))
        low, high = result.get("moisture_low"), result.get("moisture_high")
        self.interval.setVisible(low is not None and high is not None)
        self.interval.setText(f"По входной пробе  {text(low, precision=2)}–{text(high, ' %', 2)}")
        self.status.setText(str(result.get("status") or "Введите условия и запустите расчёт."))
        extra: list[str] = []
        if result.get("peak_temp") is not None:
            extra.append(f"Пик нагрева зерна  {text(result['peak_temp'], ' °C', 1)}")
        if result.get("pressure_kpa") is not None:
            pressure = f"Давление в камере  {text(result['pressure_kpa'], ' кПа', 2)}"
            if result.get("pressure_source"):
                pressure += f" · {result['pressure_source']}"
            extra.append(pressure)
        if result.get("required_water_kg_t") is not None:
            extra.append(f"Требуется удалить  {text(result['required_water_kg_t'], ' кг воды/т', 1)}")
        if result.get("heating_kw") is not None:
            extra.append(f"Мощность для нагрева агента  {text(result['heating_kw'], ' кВт', 0)}")
        extra.extend(str(value) for value in result.get("notes") or [] if value)
        self.supplement.setText("\n".join(extra))
        self.supplement.setVisible(bool(extra))
        self._show_zones(result.get("zones") or [])

    def _show_zones(self, zones: list[dict[str, Any]]) -> None:
        while self.zones_layout.count():
            item = self.zones_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.zones.setVisible(bool(zones))
        if not zones:
            return
        for column, title in enumerate(("Участок", "Время, мин", "Влажность, %", "Зерно, °C")):
            self.zones_layout.addWidget(note(title), 0, column)
        for row, zone in enumerate(zones, 1):
            values = (
                zone.get("label"),
                zone.get("duration_min"),
                zone.get("moisture_pct"),
                zone.get("grain_temp"),
            )
            for column, value in enumerate(values):
                self.zones_layout.addWidget(note(text(value)), row, column)
