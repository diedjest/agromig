"""Редакторы проб, интервалов уставок и отдельных показаний журнала.

Подтверждённое значение диалога попадает в карточку прохода. Запись всех
изменений в репозиторий выполняет кнопка сохранения карточки.
"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from .journal_widgets import (
    action, add_field, card, display, field_grid, label, line, number, read_time,
    show_time,
)


FIELD_TIME = "ДД.ММ.ГГГГ ЧЧ:ММ"
SIDES = {"in": "На входе", "out": "После охлаждения"}
PHASES = {
    "steady": "Установившийся режим",
    "startup": "Пуск",
    "transition": "Смена режима",
    "shutdown": "Остановка",
}
TEMPERATURE_GROUPS = {
    "air": "Сушильный агент",
    "grain_top": "Зерно, верхнее ложе",
    "grain_bottom": "Зерно, нижнее ложе",
}
TEMPERATURE_SIDES = {"left": "слева", "right": "справа", "avg": "среднее с панели"}
OBSERVATIONS = {
    "grain_out": ("Зерно после охлаждения", "°C", None, None),
    "pressure": ("Давление в камере", "кПа", None, None),
    "conveyor_speed": ("Скорость ленты", "м/ч", 0, None),
    "throughput": ("Производительность по счётчику", "т/ч", 0, None),
    "hot_1_hz": ("Горячий вентилятор 1, частота", "Гц", 0, None),
    "hot_2_hz": ("Горячий вентилятор 2, частота", "Гц", 0, None),
    "hot_1_rpm": ("Горячий вентилятор 1, обороты", "об/мин", 0, None),
    "hot_2_rpm": ("Горячий вентилятор 2, обороты", "об/мин", 0, None),
    "cool_1_hz": ("Вентилятор охлаждения 1, частота", "Гц", 0, None),
    "cool_2_hz": ("Вентилятор охлаждения 2, частота", "Гц", 0, None),
    "cool_1_rpm": ("Вентилятор охлаждения 1, обороты", "об/мин", 0, None),
    "cool_2_rpm": ("Вентилятор охлаждения 2, обороты", "об/мин", 0, None),
    "ambient_temp": ("Температура наружного воздуха", "°C", None, None),
    "ambient_rh": ("Относительная влажность воздуха", "%", 0, 100),
}
MODE_NUMBERS = {
    "speed_pct": ("Скорость транспортёра, %", 0, 100),
    "air_temp": ("Уставка агента, °C", None, None),
    "grain_limit": ("Предел температуры зерна, °C", None, None),
    "fan_pct": ("Горячие вентиляторы, % номинала", 0, 100),
    "cooling_pct": ("Охлаждение, % номинала", 0, 100),
    "hot_damper_pct": ("Заслонки горячих вентиляторов, %", 0, 100),
    "hot1_hz": ("Горячий вентилятор 1, уставка Гц", 0, None),
    "hot2_hz": ("Горячий вентилятор 2, уставка Гц", 0, None),
    "cool1_hz": ("Охлаждение 1, уставка Гц", 0, None),
    "cool2_hz": ("Охлаждение 2, уставка Гц", 0, None),
    "layer_mm": ("Слой, мм", 0, None),
}


def combo(options: dict, value=None) -> QComboBox:
    field = QComboBox()
    field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    field.setMinimumContentsLength(8)
    for key, name in options.items():
        field.addItem(name, key)
    index = field.findData(value)
    if index >= 0:
        field.setCurrentIndex(index)
    return field


def reading_name(channel: str) -> str:
    if channel in OBSERVATIONS:
        return OBSERVATIONS[channel][0]
    group, separator, side = channel.rpartition("_")
    if separator and group in TEMPERATURE_GROUPS and side in TEMPERATURE_SIDES:
        return f"{TEMPERATURE_GROUPS[group]}, {TEMPERATURE_SIDES[side]}"
    return channel


class SampleFields(QWidget):
    """Повторно используемые поля основной или дополнительной пробы зерна."""
    changed = Signal()

    def __init__(self, side: str, *, detailed: bool = False):
        super().__init__()
        self.side = side
        self.sample: dict = {}
        self.fields = {
            "moisture": line("Введите значение"),
            "meter_error": line("± 1,5"),
            "time": line(FIELD_TIME),
            "grain_temp": line("Введите значение"),
            "location": line("Например, у загрузочного бункера"),
            "source": line("Например, влагомер"),
        }
        self.fields["meter_error"].setToolTip("При неизвестной погрешности используется ±1,5 п. п.")
        self.repeat = QCheckBox("Повторный замер")
        for field in self.fields.values():
            field.textEdited.connect(lambda _text: self.changed.emit())
        self.repeat.toggled.connect(lambda _checked: self.changed.emit())
        box, box_layout = card("")
        self.title = box_layout.itemAt(0).widget()
        self.set_side(side)
        wrap = QVBoxLayout(self)
        wrap.setContentsMargins(0, 0, 0, 0)
        wrap.addWidget(box)
        grid = field_grid()
        for index, (key, caption) in enumerate((
            ("moisture", "Влажность зерна, %"),
            ("meter_error", "Погрешность ±, п. п."),
            ("time", "Время отбора"),
            ("grain_temp", "Температура зерна, °C"),
        )):
            add_field(grid, index // 2, index % 2, caption, self.fields[key])
        box_layout.addLayout(grid)
        if detailed:
            extras = field_grid()
            add_field(extras, 0, 0, "Место отбора", self.fields["location"])
            add_field(extras, 0, 1, "Источник", self.fields["source"])
            box_layout.addLayout(extras)
            box_layout.addWidget(self.repeat)

    def set_side(self, side: str) -> None:
        self.side = side
        self.title.setText("Проба на входе" if side == "in" else "Проба после охлаждения")

    def load(self, sample: dict | None) -> None:
        self.sample = dict(sample or {})
        if not self.sample.get("id"):
            self.sample["id"] = str(uuid4())
        for key, field in self.fields.items():
            value = self.sample.get(key)
            field.setText(show_time(value) if key == "time" else display(value))
        self.repeat.setChecked(bool(self.sample.get("repeat")))

    def collect(self) -> dict | None:
        """Возвращает данные пробы или None, если значимые поля пусты."""
        moisture = number(self.fields["moisture"], "Влажность зерна", 0, 100, open_upper=True)
        grain_temp = number(self.fields["grain_temp"], "Температура зерна")
        at = read_time(self.fields["time"], "Время отбора")
        error = number(self.fields["meter_error"], "Погрешность влагомера", 0, 100, open_upper=True)
        location = self.fields["location"].text().strip()
        source = self.fields["source"].text().strip()
        if moisture is None and grain_temp is None and at is None and not location:
            return None
        # Для записанной влажности берём 1,5 п. п., если погрешность не введена.
        if moisture is not None and error is None:
            error = 1.5
        return {
            **self.sample, "side": self.side, "time": at, "moisture": moisture,
            "meter_error": error, "grain_temp": grain_temp,
            "location": location, "source": source, "repeat": self.repeat.isChecked(),
        }


class _Editor(QDialog):
    """Сохраняет результат проверки в payload и держит диалог открытым при ошибке."""
    def __init__(self, title: str, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(530)
        self.setStyleSheet(parent.window().styleSheet())
        self.content = QVBoxLayout(self)
        self.content.setContentsMargins(22, 18, 22, 18)
        self.content.setSpacing(13)
        self.content.addWidget(label(title, "cardTitle"))
        self.payload = None

    def actions(self) -> None:
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = action("Отмена")
        cancel.clicked.connect(self.reject)
        apply = action("Применить к карточке", primary=True)
        apply.clicked.connect(self._apply)
        buttons.addWidget(cancel)
        buttons.addWidget(apply)
        self.content.addLayout(buttons)

    def _apply(self) -> None:
        try:
            self.payload = self.collect()
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        self.accept()


class SampleDialog(_Editor):
    """Редактирует отдельную пробу вместе с местом отбора, источником и типом."""
    def __init__(self, sample: dict | None, parent: QWidget):
        super().__init__("Проба зерна", parent)
        self.side = combo(SIDES, sample.get("side") if sample else "in")
        grid = field_grid()
        add_field(grid, 0, 0, "Место в процессе", self.side)
        self.content.addLayout(grid)
        self.entry = SampleFields(self.side.currentData(), detailed=True)
        self.side.currentIndexChanged.connect(lambda: self.entry.set_side(self.side.currentData()))
        self.entry.load(sample)
        self.content.addWidget(self.entry)
        self.actions()

    def collect(self) -> dict:
        entry = self.entry.collect()
        if entry is None:
            raise ValueError("Укажите известное время, влажность, температуру или место отбора.")
        return {**entry, "side": self.side.currentData()}


class ModeDialog(_Editor):
    """Редактирует интервал фактически выставленных уставок и фазу работы."""
    def __init__(self, value: dict | None, parent: QWidget):
        super().__init__("Фактически выставленные уставки", parent)
        self.setMinimumWidth(740)
        self.original = value or {}
        self.start = line(FIELD_TIME)
        self.end = line(FIELD_TIME)
        self.start.setText(show_time(self.original.get("start")))
        self.end.setText(show_time(self.original.get("end")))
        self.phase = combo(PHASES, self.original.get("phase", "steady"))
        self.recirculation = combo(
            {None: "Не записано", True: "Канал открыт", False: "Канал закрыт"},
            self.original.get("recirculation"),
        )
        self.stopped = QCheckBox("Транспортёр остановлен")
        self.stopped.setChecked(bool(self.original.get("stopped")))
        self.source = line("Например, панель СП310")
        self.source.setText(self.original.get("source") or "")
        self.note = line("Дополнительные сведения о режиме")
        self.note.setText(self.original.get("note") or "")
        fields = field_grid()
        self.numbers = {}
        inputs = [
            ("Начало интервала", self.start), ("Конец интервала", self.end),
            ("Фаза работы", self.phase),
        ]
        for key, (caption, _minimum, _maximum) in MODE_NUMBERS.items():
            field = line()
            field.setText(display(self.original.get(key)))
            self.numbers[key] = field
            inputs.append((caption, field))
        inputs.extend((("Рекуперация", self.recirculation), ("Источник", self.source), ("Примечание", self.note)))
        for index, (caption, field) in enumerate(inputs):
            add_field(fields, index // 3, index % 3, caption, field)
        self.content.addLayout(fields)
        self.content.addWidget(self.stopped)
        self.actions()

    def collect(self) -> dict:
        start = read_time(self.start, "Начало интервала")
        end = read_time(self.end, "Конец интервала")
        if start is not None and end is not None and datetime.fromisoformat(end) <= datetime.fromisoformat(start):
            raise ValueError("Конец интервала должен быть позже начала.")
        values = {
            key: number(self.numbers[key], caption, minimum, maximum)
            for key, (caption, minimum, maximum) in MODE_NUMBERS.items()
        }
        source = self.source.text().strip()
        note = self.note.text().strip()
        stopped = self.stopped.isChecked()
        phase = self.phase.currentData()
        recirculation = self.recirculation.currentData()
        if not (start or end or note or stopped or phase != "steady" or recirculation is not None
                or any(value is not None for value in values.values())):
            raise ValueError("Укажите хотя бы время или известные параметры режима.")
        return {
            **self.original, **values, "start": start, "end": end, "phase": phase,
            "recirculation": recirculation, "stopped": stopped, "source": source, "note": note,
        }


class TemperatureDialog(_Editor):
    """Вводит показания левого, правого датчиков и отдельное среднее с панели."""
    def __init__(self, group: str | None, values: list[dict], parent: QWidget):
        super().__init__("Парные датчики температуры", parent)
        original = values[0] if values else {}
        # Один идентификатор позволяет повторно открыть показания как одну группу.
        self.record_group = original.get("reading_group") or str(uuid4())
        self.original = {value["channel"].rpartition("_")[2]: value for value in values}
        self.group = combo(TEMPERATURE_GROUPS, group)
        self.at = line(FIELD_TIME)
        self.at.setText(show_time(original.get("time")))
        self.source = line("Например, панель СП310")
        self.source.setText(original.get("source") or "")
        self.temps = {
            side: line("°C")
            for side in TEMPERATURE_SIDES
        }
        grid = field_grid()
        add_field(grid, 0, 0, "Группа датчиков", self.group)
        add_field(grid, 0, 1, "Время показания", self.at)
        add_field(grid, 0, 2, "Источник показания", self.source)
        for col, (side, caption) in enumerate(TEMPERATURE_SIDES.items()):
            field = self.temps[side]
            add_field(grid, 1, col, f"Температура {caption}, °C", field)
            field.setText(display(self.original.get(side, {}).get("value")))
            field.textChanged.connect(self._show_average)
        self.content.addLayout(grid)
        self.average = label("")
        self._show_average()
        self.content.addWidget(self.average)
        self.actions()

    def _show_average(self) -> None:
        """Показывает вычисленное среднее для справки рядом с исходными числами."""
        try:
            left = number(self.temps["left"], "Слева")
            right = number(self.temps["right"], "Справа")
        except ValueError:
            self.average.setText("")
            return
        if left is None or right is None:
            self.average.setText("Если известно только среднее с панели, впишите его в отдельное поле.")
        else:
            self.average.setText(f"Среднее двух датчиков  {display((left + right) / 2)} °C")

    def collect(self) -> list[dict]:
        group = self.group.currentData()
        at = read_time(self.at, "Время показания")
        values = []
        for side, field in self.temps.items():
            value = number(field, f"Температура {TEMPERATURE_SIDES[side]}")
            if value is not None:
                values.append({
                    **self.original.get(side, {}), "time": at, "channel": f"{group}_{side}",
                    "value": value, "unit": "°C", "source": self.source.text().strip(),
                    "reading_group": self.record_group,
                })
        if not values:
            raise ValueError("Укажите хотя бы одно показание температуры.")
        return values


class ObservationDialog(_Editor):
    """Вводит значение прибора с единицей, временем, источником и местом замера."""
    def __init__(self, value: dict | None, parent: QWidget):
        super().__init__("Фактическое показание", parent)
        self.original = value or {}
        choices = {key: meta[0] for key, meta in OBSERVATIONS.items()}
        key = self.original.get("channel")
        if key and key not in choices:
            choices[key] = key
        self.channel = combo(choices, key)
        self.at = line(FIELD_TIME)
        self.source = line("Например, панель СП310")
        self.location = line("Например, индикатор горячей камеры")
        self.value = line("Измеренное число")
        self.unit_hint = QLabel()
        self.source.setText(display(self.original.get("source")))
        self.location.setText(display(self.original.get("location")))
        old_value = self.original.get("value")
        if key == "pressure" and old_value is not None and self.original.get("unit") == "Па":
            old_value /= 1000
        self.value.setText(display(old_value))
        self.at.setText(show_time(self.original.get("time")))
        fields = field_grid()
        add_field(fields, 0, 0, "Канал", self.channel)
        add_field(fields, 0, 1, "Время показания", self.at)
        add_field(fields, 1, 0, "Значение", self.value)
        add_field(fields, 1, 1, "Единица", self.unit_hint)
        add_field(fields, 2, 0, "Источник", self.source)
        add_field(fields, 2, 1, "Место измерения", self.location)
        self.content.addLayout(fields)
        self.channel.currentIndexChanged.connect(self._show_unit)
        self._show_unit()
        self.actions()

    def _show_unit(self) -> None:
        info = OBSERVATIONS.get(self.channel.currentData())
        self.unit_hint.setText(info[1] if info else self.original.get("unit") or "")
        self.value.setToolTip(
            "Можно ввести 0,55 кПа или 550 Па." if self.channel.currentData() == "pressure" else "",
        )

    def collect(self) -> dict:
        key = self.channel.currentData()
        caption, unit, low, high = OBSERVATIONS.get(
            key, (key, self.original.get("unit") or "", None, None),
        )
        pressure_units = {"кпа": 1, "па": 0.001} if key == "pressure" else None
        value = number(self.value, caption, low, high, units=pressure_units)
        if value is None:
            raise ValueError("Укажите измеренное значение.")
        return {
            **self.original, "channel": key, "unit": unit, "value": value,
            "time": read_time(self.at, "Время показания"),
            "source": self.source.text().strip(), "location": self.location.text().strip(),
        }
