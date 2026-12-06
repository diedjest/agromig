"""Поля сценария, правила выбора культуры и преобразование ввода для расчёта."""

from __future__ import annotations

import math
from copy import deepcopy
from datetime import datetime
from typing import Any

from PySide6.QtCore import QDateTime, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QComboBox, QLineEdit, QVBoxLayout, QWidget

from . import catalog
from .advisor_widgets import (
    add_choice,
    add_field,
    button,
    date_edit,
    date_value,
    field_grid,
    horizontal,
    note,
    number,
    set_date,
    set_number,
)


_INPUT_FIELDS = {
    "moisture_in": ("Влажность входа, %", 0, 0, 0, 99.99),
    "target": ("Цель на выходе, %", 0, 1, 0, 99.99),
    "meter_error": ("Погрешность влагомера, п. п.", 1, 0, 0, 100),
    "tolerance": ("Допуск цели, п. п.", 1, 1, 0, 100),
    "grain_temp": ("Температура зерна, °C", 2, 0, -100, 150),
    "ambient_temp": ("Температура воздуха, °C", 2, 1, -100, 100),
    "ambient_rh": ("Отн. влажность воздуха, %", 3, 0, 0, 100),
    "density": ("Насыпная плотность, кг/м³", 3, 1, 0, None),
    "layer_mm": ("Толщина слоя, мм", 4, 0, 0, None),
    "outlet_temp_limit": ("Предел температуры выхода, °C", 4, 1, -100, 150),
}

_DETAIL_FIELDS = {
    "air_limit": ("Предел температуры агента, °C", 0, 0, 0, None),
    "grain_limit": ("Допустимый нагрев зерна, °C", 0, 1, 0, None),
    "max_drop": ("Максимальный съём, п. п.", 1, 0, 0, 100),
    "max_speed_mh": ("Скорость панели при 100 %, м/ч", 1, 1, 0, None),
    "pressure_kpa": ("Давление в камере, кПа", 2, 0, 0, None),
    "atmospheric_kpa": ("Атмосферное давление, кПа", 2, 1, 0, None),
    "fan_nominal_hz": ("Номинал горячих вентиляторов, Гц", 4, 0, 0, None),
    "cooling_nominal_hz": ("Номинал охлаждения, Гц", 4, 1, 0, None),
    "speed_step_pct": ("Шаг скорости панели, п. п.", 6, 0, 0.1, 100),
    "air_step_c": ("Шаг температуры панели, °C", 6, 1, 0.1, 100),
    "min_speed_pct": ("Мин. рабочая скорость, %", 7, 0, 0.1, 100),
    "max_speed_pct": ("Макс. рабочая скорость, %", 7, 1, 0.1, 100),
    "layer_step_mm": ("Шаг подбора слоя, мм", 8, 0, 1, 100),
    "recirculation_fraction": ("Доля возврата воздуха, 0–1", 8, 1, 0, 1),
    "min_air_temp": ("Мин. температура агента, °C", 10, 0, -80, 145),
}

_CONTROL_FIELDS = {
    "speed_pct": ("Транспортёр, %", 0, 0, 0, 100),
    "air_temp": ("Уставка температуры агента, °C", 0, 1, -100, 250),
    "fan_pct": ("Горячие вентиляторы, % номинала", 1, 0, 0, 100),
    "cooling_pct": ("Охлаждение, % номинала", 1, 1, 0, 100),
}

_MEASURED_FIELDS = (
    "moisture_in", "meter_error", "grain_temp", "ambient_temp", "ambient_rh", "density", "layer_mm",
    "measured_at", "source", "pressure_kpa", "atmospheric_kpa", "recirculation",
)

_FAN_OPTIONS = {
    "fan_options_pct": "Режимы горячих вентиляторов, %",
    "cooling_options_pct": "Режимы охлаждения, %",
}

_PRESSURE_FIELDS = {
    "pressure_kpa": ("Давление в камере, кПа", 0, 0, 0.01, 10),
    "fan_pct": ("Горячие вентиляторы, % номинала", 0, 1, 1, 100),
    "air_temp": ("Температура агента, °C", 1, 0, -80, 145),
    "layer_mm": ("Толщина слоя, мм", 1, 1, 1, 1000),
}


class AdvisorForm(QWidget):
    """Хранит ввод поверх снимка замеров и передаёт действия в главное окно."""
    changed = Signal()
    import_requested = Signal()
    limits_requested = Signal()
    reference_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("advisorForm")
        self.fields: dict[str, QLineEdit] = {}
        self.control_fields: dict[str, QLineEdit] = {}
        self.fan_options: dict[str, QLineEdit] = {}
        self.pressure_reference: dict[str, QLineEdit] = {}
        self._snapshot: dict[str, Any] = {}
        self._preferred_uses: dict[str, str | None] = {}
        self.legacy_use_cleared = False
        self._mode = "recommend"
        self._saved_controls: dict[str, dict[str, str]] = {}
        self._filling = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self._add_source(layout)
        self._add_identity(layout)
        self._add_measurements(layout)
        self._add_details(layout)
        self._add_controls(layout)
        limit_button = button("Ограничения культуры и машины")
        limit_button.clicked.connect(self.limits_requested.emit)
        layout.addWidget(limit_button)
        self._filling = False

    def _add_source(self, layout: QVBoxLayout) -> None:
        source_row = horizontal()
        self.source_summary = note("Ручной ввод условий")
        source_row.addWidget(self.source_summary, 1)
        import_button = button("Из журнала")
        import_button.clicked.connect(self.import_requested.emit)
        source_row.addWidget(import_button)
        layout.addLayout(source_row)

    def _add_identity(self, layout: QVBoxLayout) -> None:
        grid = field_grid()
        self.machine_model = QComboBox()
        self.machine_id = QLineEdit()
        self.machine_id.setPlaceholderText("Например, 014")
        self.crop = QComboBox()
        self.variant = QComboBox()
        self.purpose = QComboBox()
        self.use = QComboBox()
        self._set_choices()
        for row, column, label, widget in (
            (0, 0, "Модель сушилки", self.machine_model),
            (0, 1, "Номер экземпляра", self.machine_id),
            (1, 0, "Культура", self.crop),
            (1, 1, "Назначение", self.purpose),
            (2, 0, "Разновидность", self.variant),
            (2, 1, "Использование", self.use),
        ):
            add_field(grid, row, column, label, widget)
            if isinstance(widget, QComboBox):
                widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                widget.setMinimumContentsLength(12)
                widget.view().setTextElideMode(Qt.TextElideMode.ElideNone)
                if widget not in (self.crop, self.purpose, self.use):
                    widget.currentIndexChanged.connect(self._notify)
            else:
                widget.textChanged.connect(self._notify)
        self.crop.currentIndexChanged.connect(self._crop_changed)
        self.purpose.currentIndexChanged.connect(self._purpose_changed)
        self.use.currentIndexChanged.connect(self._use_changed)
        layout.addLayout(grid)

    def _set_choices(self, current: dict[str, Any] | None = None) -> None:
        current = current or {}
        self._choices(self.machine_model, catalog.MODELS, current.get("machine_model"), "Выберите модель", prefix="МИГ-")
        crop = current.get("crop")
        if crop:
            try:
                crop = catalog.crop_name(crop)
            except ValueError:
                pass
        self._choices(self.crop, catalog.CROPS, crop, "Выберите культуру")
        raw_purpose = current.get("purpose")
        purpose = catalog.purpose_name(raw_purpose) if raw_purpose else None
        self._choices(self.purpose, catalog.PURPOSES, purpose, "Выберите назначение")
        self._refresh_variant(current.get("variant"))
        crop = self.crop.currentData()
        use = catalog.use_name(current.get("use"))
        options = self._available_uses()
        self._preferred_uses = {crop: use} if crop and use in options else {}
        self.legacy_use_cleared = bool(use and use not in options)
        self._refresh_uses()

    @staticmethod
    def _choices(
        widget: QComboBox,
        values: Any,
        current: str | None,
        empty: str,
        *,
        prefix: str = "",
    ) -> None:
        rows = [(empty, None)]
        rows.extend((f"{prefix}{key}", key) for key in values if key)
        if current and current not in values:
            rows.append((f"{prefix}{current}", current))
        # Перезаполнение зависимого списка входит в текущую правку и не создаёт новую.
        with QSignalBlocker(widget):
            add_choice(widget, rows, selected=current)

    def _refresh_variant(self, current_variant: str | None) -> None:
        crop = self.crop.currentData()
        options = catalog.variants_for(crop) if crop else ()
        keep = current_variant if self._filling or current_variant in options else None
        self._choices(self.variant, options, keep, "Не указана")

    def _available_uses(self) -> tuple[str, ...]:
        crop = self.crop.currentData()
        purpose = self.purpose.currentData()
        if crop not in catalog.CROPS or purpose == "Семенное":
            return ()
        # Если назначение партии ещё неизвестно, подставляем правила пищевого профиля для списка применений.
        rule_purpose = "Пищевое" if purpose in (None, "Не указано") else purpose
        return tuple(
            use for use in catalog.USES if use and any(
                rule.use == use
                for rules in catalog.active_rules(crop, rule_purpose, use, 0, 100).values()
                for rule in rules
            )
        )

    def _refresh_uses(self) -> None:
        options = self._available_uses()
        current = self._preferred_uses.get(self.crop.currentData())
        empty_text = "Для семян не применяется" if self.purpose.currentData() == "Семенное" else "Без уточнения"
        self._choices(self.use, options, current if current in options else None, empty_text)
        self.use.setEnabled(bool(options))

    def _crop_changed(self, index: int) -> None:
        self._refresh_variant(self.variant.currentData())
        self._refresh_uses()
        self._notify()

    def _purpose_changed(self, index: int) -> None:
        self._refresh_uses()
        self._notify()

    def _use_changed(self, index: int) -> None:
        crop = self.crop.currentData()
        if crop:
            self._preferred_uses[crop] = self.use.currentData()
        self._notify()

    def _add_measurements(self, layout: QVBoxLayout) -> None:
        grid = field_grid()
        self._add_number_fields(grid, self.fields, _INPUT_FIELDS)
        self.fields["layer_mm"].setPlaceholderText("Пусто — подобрать")
        self.fields["outlet_temp_limit"].setPlaceholderText("При необходимости")
        self.input_time = date_edit()
        self.input_time.dateTimeChanged.connect(self._notify)
        add_field(grid, 5, 0, "Время измерения", self.input_time)
        self.source = QLineEdit()
        self.source.setPlaceholderText("Например, влагомер")
        self.source.textChanged.connect(self._notify)
        add_field(grid, 5, 1, "Источник замеров", self.source)
        layout.addLayout(grid)

    def _add_details(self, layout: QVBoxLayout) -> None:
        self.detail_button = button("Дополнительные условия")
        self.detail_button.setCheckable(True)
        layout.addWidget(self.detail_button)
        self.details = QWidget()
        details_layout = QVBoxLayout(self.details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.setSpacing(8)
        details_layout.addWidget(note("Укажите подтверждённые характеристики машины и пределы технологической карты."))
        detail_grid = field_grid()
        self._add_number_fields(detail_grid, self.fields, _DETAIL_FIELDS)
        self.recirculation = QComboBox()
        add_choice(self.recirculation, [
            ("По справочнику культуры", None),
            ("Канал открыт", True),
            ("Канал закрыт", False),
        ])
        self.recirculation.currentIndexChanged.connect(self._notify)
        add_field(detail_grid, 3, 0, "Рекуперация", self.recirculation, 2)
        self.limit_source = QLineEdit()
        self.limit_source.setPlaceholderText("Номер карты или другой источник")
        self.limit_source.textChanged.connect(self._notify)
        add_field(detail_grid, 5, 0, "Источник технологических пределов", self.limit_source, 2)
        for column, (key, title) in enumerate(_FAN_OPTIONS.items()):
            field = QLineEdit()
            field.setPlaceholderText("Например, 95 98 100")
            field.setToolTip("Перечислите поддерживаемые машиной режимы через пробел.")
            field.textChanged.connect(self._notify)
            self.fan_options[key] = field
            add_field(detail_grid, 9, column, title, field)
        details_layout.addLayout(detail_grid)
        details_layout.addWidget(note("Опорная точка давления при той же схеме продувки и культуре"))
        detail_grid = field_grid()
        self._add_number_fields(detail_grid, self.pressure_reference, _PRESSURE_FIELDS)
        details_layout.addLayout(detail_grid)
        self.reference_summary = note()
        self.reference_summary.hide()
        details_layout.addWidget(self.reference_summary)
        reference_button = button("Выбрать опорный проход")
        reference_button.clicked.connect(self.reference_requested.emit)
        details_layout.addWidget(reference_button)
        self.clear_reference_button = button("Очистить опорный проход")
        self.clear_reference_button.clicked.connect(self._clear_reference)
        self.clear_reference_button.hide()
        details_layout.addWidget(self.clear_reference_button)
        self.details.hide()
        self.detail_button.toggled.connect(self.details.setVisible)
        layout.addWidget(self.details)

    def _add_controls(self, layout: QVBoxLayout) -> None:
        self.controls_button = button("Зафиксировать уставки")
        self.controls_button.setCheckable(True)
        layout.addWidget(self.controls_button)
        self.controls = QWidget()
        controls_layout = QVBoxLayout(self.controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(8)
        self.control_hint = note()
        controls_layout.addWidget(self.control_hint)
        grid = field_grid()
        self._add_number_fields(grid, self.control_fields, _CONTROL_FIELDS)
        controls_layout.addLayout(grid)
        self.controls.hide()
        self.controls_button.toggled.connect(self.controls.setVisible)
        layout.addWidget(self.controls)
        self.set_mode("recommend")

    def _add_number_fields(self, grid: Any, fields: dict[str, QLineEdit], definitions: dict[str, Any]) -> None:
        for key, (title, row, column, _, _) in definitions.items():
            field = QLineEdit()
            field.setPlaceholderText("—")
            field.textChanged.connect(self._notify)
            fields[key] = field
            add_field(grid, row, column, title, field)

    def _notify(self, *_: Any) -> None:
        """Преобразует сигналы полей в событие редактирования сценария."""
        if not self._filling:
            if not self._snapshot.get("sample_id") and hasattr(self, "source"):
                self._show_manual_source()
            self.changed.emit()

    def _show_manual_source(self) -> None:
        self.source_summary.setText(
            "Ручной ввод замеров" if self.source.text().strip() else "Расчётный сценарий без указанного источника замеров"
        )

    def set_mode(self, mode: str) -> None:
        """Хранит отдельный ввод уставок для подбора и прямого прогноза."""
        if self._mode != mode:
            self._saved_controls[self._mode] = {key: field.text() for key, field in self.control_fields.items()}
            restored = self._saved_controls.get(mode, {})
            for key, field in self.control_fields.items():
                with QSignalBlocker(field):
                    field.setText(restored.get(key, ""))
            self._mode = mode
        direct = mode == "predict"
        self.controls_button.setText("Заданные уставки" if direct else "Зафиксировать уставки")
        if direct:
            self.controls_button.setChecked(True)
        elif not any(field.text().strip() for field in self.control_fields.values()):
            self.controls_button.setChecked(False)
        self.control_hint.setText(
            "Заполните скорость и температуру агента. Пустые поля вентиляции означают номинальный режим."
            if direct else
            "Подбор будет менять только незаполненные регуляторы."
        )
        self.fields["layer_mm"].setPlaceholderText("Задайте слой" if direct else "Пусто — подобрать")

    def load(
        self,
        inputs: dict[str, Any],
        settings: dict[str, Any],
        mode: str,
        *,
        source_label: str | None = None,
    ) -> None:
        """Заполняет форму из снимка, временно отключая реакцию на ввод."""
        self._filling = True
        try:
            self._mode = mode
            self._saved_controls = {}
            self._snapshot = deepcopy(inputs)
            self._snapshot.setdefault("planned_at", datetime.now().astimezone().isoformat())
            self._set_choices(inputs)
            self.machine_id.setText(str(inputs.get("machine_id") or ""))
            for key, field in self.fields.items():
                set_number(field, inputs.get(key))
            for key, field in self.control_fields.items():
                set_number(field, settings.get(key))
            for key, field in self.fan_options.items():
                field.setText(" ".join(str(value).replace(".", ",") for value in inputs.get(key) or []))
            pressure_reference = inputs.get("pressure_reference") or {}
            for key, field in self.pressure_reference.items():
                set_number(field, pressure_reference.get(key))
            self.source.setText(str(inputs.get("source") or ""))
            self.limit_source.setText(str(inputs.get("limit_source") or ""))
            if inputs:
                set_date(self.input_time, inputs.get("measured_at"))
            else:
                self.input_time.setDateTime(QDateTime.currentDateTime())
                set_number(self.fields["meter_error"], 1.5)
            index = self.recirculation.findData(inputs.get("recirculation"))
            self.recirculation.setCurrentIndex(max(0, index))
            if source_label:
                self.source_summary.setText(source_label)
            else:
                self._show_manual_source()
            if inputs.get("edited_measurements") and source_label:
                self.source_summary.setText(f"{source_label} · правки в сценарии")
            self.reference_summary.setText(str(inputs.get("reference_label") or ""))
            self.reference_summary.setVisible(bool(inputs.get("reference")))
            self.clear_reference_button.setVisible(bool(inputs.get("reference")))
        finally:
            self._filling = False

    @staticmethod
    def _parse_fan_options(field: QLineEdit) -> list[float] | None:
        raw = field.text().strip()
        if not raw:
            return None
        try:
            options = [float(value.replace(",", ".")) for value in raw.split()]
            if not all(math.isfinite(value) and 0 <= value <= 100 for value in options):
                raise ValueError
        except ValueError:
            raise ValueError(f"В поле «{field.accessibleName()}» введите значения от 0 до 100 через пробел.") from None
        return sorted(set(options))

    def set_reference(self, reference: dict[str, Any], label: str) -> None:
        self._snapshot["reference"] = reference
        self._snapshot["reference_label"] = label
        self.reference_summary.setText(label)
        self.reference_summary.show()
        self.clear_reference_button.show()
        self._notify()

    def _clear_reference(self) -> None:
        self._snapshot.pop("reference", None)
        self._snapshot.pop("reference_label", None)
        self.reference_summary.hide()
        self.clear_reference_button.hide()
        self._notify()

    def values(self, mode: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """Возвращает условия и уставки в формате расчётного модуля."""
        inputs = deepcopy(self._snapshot)
        inputs.update({
            "machine_model": self.machine_model.currentData(),
            "machine_id": self.machine_id.text().strip(),
            "crop": self.crop.currentData(),
            "variant": self.variant.currentData(),
            "purpose": self.purpose.currentData(),
            "use": self.use.currentData(),
            "source": self.source.text().strip(),
            "measured_at": date_value(self.input_time),
            "limit_source": self.limit_source.text().strip(),
            "recirculation": self.recirculation.currentData(),
        })
        for key, spec in (_INPUT_FIELDS | _DETAIL_FIELDS).items():
            inputs[key] = number(self.fields[key], minimum=spec[3], maximum=spec[4])
        for key, field in self.fan_options.items():
            inputs[key] = self._parse_fan_options(field)
        pressure_reference = {
            key: number(self.pressure_reference[key], minimum=spec[3], maximum=spec[4])
            for key, spec in _PRESSURE_FIELDS.items()
        }
        inputs["pressure_reference"] = pressure_reference if any(v is not None for v in pressure_reference.values()) else None
        if self._snapshot.get("sample_id"):
            # Правки замеров относятся к сценарию. Сохраняем их перечень и ссылку на пробу.
            edited = set(self._snapshot.get("edited_measurements") or ())
            edited.update(key for key in _MEASURED_FIELDS if inputs.get(key) != self._snapshot.get(key))
            inputs["edited_measurements"] = sorted(edited)
            inputs["input_origin"] = "journal"
        else:
            inputs["input_origin"] = "manual" if inputs["source"] else "assumed"
        settings = {}
        for key, spec in _CONTROL_FIELDS.items():
            value = number(self.control_fields[key], minimum=spec[3], maximum=spec[4])
            if value is not None:
                settings[key] = value
        if mode == "recommend":
            # При подборе заполненные регуляторы фиксируются на введённых значениях.
            inputs["fixed_settings"] = settings
            return inputs, {}
        settings["layer_mm"] = inputs["layer_mm"]
        inputs.pop("fixed_settings", None)
        return inputs, settings
