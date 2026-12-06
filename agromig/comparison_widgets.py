"""Форматирование фактических измерений, прогноза и уставок в сравнении."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QHeaderView, QTableWidget, QVBoxLayout, QWidget

from .advisor_widgets import card, display_date, fill_table, note, table, text


CONTROLS = (
    ("speed_pct", "Скорость транспортёра, %", " п. п."),
    ("air_temp", "Температура агента, °C", " °C"),
    ("grain_limit", "Предел нагрева продукта, °C", " °C"),
    ("layer_mm", "Толщина слоя, мм", " мм"),
    ("fan_pct", "Горячие вентиляторы, % номинала", " п. п."),
    ("cooling_pct", "Охлаждение, % номинала", " п. п."),
    ("fan_hz", "Горячая группа, Гц", " Гц"),
    ("cooling_hz", "Группа охлаждения, Гц", " Гц"),
    ("hot1_hz", "Горячий вентилятор 1, Гц", " Гц"),
    ("hot2_hz", "Горячий вентилятор 2, Гц", " Гц"),
    ("cool1_hz", "Вентилятор охлаждения 1, Гц", " Гц"),
    ("cool2_hz", "Вентилятор охлаждения 2, Гц", " Гц"),
    ("hot_damper_pct", "Горячая заслонка, % открытия", " п. п."),
    ("recirculation", "Канал рекуперации", ""),
)

_INPUT_NAMES = {
    "machine_model": "модель", "machine_id": "экземпляр", "crop": "культура",
    "variant": "разновидность", "purpose": "назначение", "use": "использование",
    "density": "плотность", "moisture_in": "входная влажность", "meter_error": "погрешность входа",
    "grain_temp": "входная температура зерна", "ambient_temp": "температура наружного воздуха",
    "ambient_rh": "относительная влажность воздуха", "layer_mm": "толщина слоя",
}


def signed(value: Any, suffix: str) -> str:
    if value is None:
        return "—"
    return ("+" if value > 0 else "") + text(value, suffix, 2)


def measurement_range(value: Any, error: Any) -> str:
    if value is None or error is None:
        return "—"
    return f"{text(max(0, value - error), precision=2)}–{text(min(100, value + error), ' %', 2)}"


def forecast_range(low: Any, high: Any) -> str:
    if low is None or high is None:
        return "—"
    return f"{text(low, precision=2)}–{text(high, ' %', 2)}"


def regime_rows(recommended: dict[str, Any], actual: dict[str, Any]) -> list[list[str]]:
    """Для числовой пары показывает фактическое значение минус выбранное."""
    rows = []
    for key, title, unit in CONTROLS:
        left, right = recommended.get(key), actual.get(key)
        if key == "recirculation":
            state = {True: "Открыт", False: "Закрыт", None: "—"}
            delta = "Совпадает" if left is not None and left == right else "Различается"
            rows.append([title, state.get(left, "—"), state.get(right, "—"), delta if None not in (left, right) else "—"])
        elif key in ("speed_pct", "air_temp", "grain_limit", "layer_mm", "fan_pct", "cooling_pct") or left is not None or right is not None:
            delta = right - left if None not in (left, right) else None
            rows.append([title, text(left), text(right), signed(delta, unit)])
    return rows


class ComparisonDetails(QWidget):
    """Использует один формат для просмотра факта, расчёта и архива."""
    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(11)
        status_card, status_layout = card("Сопоставимость")
        self.status = note()
        self.status.setProperty("emphasis", True)
        status_layout.addWidget(self.status)
        self.status_note = note()
        status_layout.addWidget(self.status_note)
        self.status_reasons = note(warning=True)
        status_layout.addWidget(self.status_reasons)
        layout.addWidget(status_card)

        outcome_card, outcome = card("Пробы и прогноз")
        self.readings = table(["Показатель", "Значение"], stretch=0)
        outcome.addWidget(self.readings)
        layout.addWidget(outcome_card)

        settings_card, settings = card("Уставки")
        settings.addWidget(note("Разница равна фактическому значению минус выбранное в сценарии."))
        self.controls = table(["Параметр", "В сценарии", "Выставлено", "Разница"], stretch=0)
        settings.addWidget(self.controls)
        layout.addWidget(settings_card)

        sampling_card, sampling = card("Отбор проб и время прохода")
        self.sampling = table(["Показатель", "Значение"], stretch=0)
        sampling.addWidget(self.sampling)
        layout.addWidget(sampling_card)
        layout.addStretch(1)

    @staticmethod
    def _fit(widget: QTableWidget, rows: list[list[str]]) -> None:
        fill_table(widget, rows)
        header = widget.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        widget.verticalHeader().setMinimumSectionSize(20)
        for row in range(widget.rowCount()):
            widget.setRowHeight(row, 25)
        content = widget.horizontalHeader().height() + 2 * widget.frameWidth()
        content += sum(widget.rowHeight(row) for row in range(widget.rowCount()))
        widget.setMinimumHeight(content + 4)
        widget.setMaximumHeight(content + 4)

    def render(self, result: dict[str, Any]) -> None:
        """Показывает обе оценки влажности, замер, интервалы и причины исключения."""
        actual = result.get("actual") or {}
        recommended = result.get("recommended") or {}
        predicted = result.get("actual_prediction") or {}
        planned = result.get("scenario_prediction") or {}
        measured = result.get("measured")
        error = result.get("meter_error_out")
        target = result.get("target")
        tolerance = result.get("tolerance")
        if result.get("comparable"):
            status = "Сопоставимо"
        elif result.get("pending"):
            status = result["pending"]
        else:
            status = "Исключено из сводки точности"
        self.status.setText(status)
        retro = result.get("retrospective")
        if retro is True:
            timing = "Архивное сравнение"
        elif retro is False:
            timing = "Сценарий сохранён до выходной пробы"
        else:
            timing = ""
        if result.get("scenario_saved_at"):
            stamp = display_date(result["scenario_saved_at"])
            timing = f"{timing}  ·  Сценарий сохранён {stamp}" if timing else f"Сценарий сохранён {stamp}"
        self.status_note.setText(timing)
        self.status_note.setVisible(bool(timing))
        reasons = list(result.get("reasons") or [])
        if result.get("changed_inputs"):
            changed = ", ".join(_INPUT_NAMES.get(key, str(key)) for key in result["changed_inputs"])
            reasons.append(f"Входы сценария отличаются от измерений прохода ({changed}). Прямой прогноз использует факт.")
        if predicted.get("status"):
            reasons.append(f"Проверка фактического режима · {predicted['status']}")
        self.status_reasons.setText("\n".join(dict.fromkeys(reasons)))
        self.status_reasons.setVisible(bool(reasons))

        times = [display_date(result.get(key)) for key in ("inlet_time", "outlet_time")]
        target_text = text(target, " %", 2)
        if target is not None and tolerance is not None:
            target_text += f"  ± {text(tolerance, ' п. п.')}"
        target_hit = result.get("target_hit")
        if target_hit is not None:
            target_text += " · замер в допуске" if target_hit else " · замер вне допуска"
        gap = result.get("interval_gap")
        overlap = ("Интервалы пересекаются" if gap == 0 else f"Разрыв {text(gap, ' п. п.', 2)}") if gap is not None else "—"
        # До проверки режима доступна разница между временем отбора проб.
        actual_time = result.get("elapsed_min")
        if actual_time is None:
            actual_time = result.get("sample_delta_min")
        reading_rows = [
            ["Цель после охлаждения", target_text],
            ["Сценарный прогноз влажности", text(planned.get("moisture_out"), " %", 2)],
            ["Прогноз при выставленных уставках", text(predicted.get("moisture_out"), " %", 2)],
            ["Замер влажности после охлаждения", text(measured, " %", 2)],
            ["Ошибка модели (прогноз минус замер)", signed(result.get("signed_error"), " п. п.")],
            ["Интервал прогноза по входной пробе", forecast_range(predicted.get("moisture_low"), predicted.get("moisture_high"))],
            ["Интервал выходной пробы", measurement_range(measured, error)],
            ["Сопоставление интервалов", overlap],
        ]
        meter_text = f"± {text(error, ' п. п.')}" if error is not None else "—"
        if result.get("meter_error_out_assumed"):
            meter_text += " · принято для расчёта"
        sampling_rows = [
            ["Время входной пробы", times[0]],
            ["Входная влажность", text(result.get("inlet_measured"), " %", 2)],
            ["Время выходной пробы", times[1]],
            ["Между пробами", text(actual_time, " мин", 1)],
            ["Расчётное время прохода", text(predicted.get("minutes"), " мин", 1)],
            ["Погрешность выходной пробы", meter_text],
            ["Прогноз температуры после охлаждения", text(predicted.get("grain_temp_out"), " °C", 1)],
            ["Замер температуры после охлаждения", text(result.get("measured_temp"), " °C", 1)],
        ]
        self._fit(self.readings, reading_rows)
        self._fit(self.controls, regime_rows(recommended, actual))
        self._fit(self.sampling, sampling_rows)
