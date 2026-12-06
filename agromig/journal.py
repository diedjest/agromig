"""Окно оператора для регистрации проходов, проб, показаний и уставок.

JournalWindow показывает проходы из репозитория и открывает PassCard.
Карточка собирает изменения в форме и сохраняет их одной редакцией.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import catalog
from .journal_editors import (
    PHASES, SIDES, TEMPERATURE_GROUPS, ModeDialog, ObservationDialog,
    SampleDialog, SampleFields, TemperatureDialog, combo, reading_name,
)
from .journal_widgets import (
    JOURNAL_STYLE, RecordTable, action, add_field, card, display, field_grid,
    label, line, number, read_date, scroll, show_date, show_time,
)
from .repository import RevisionConflictError


STATUS_NEW = "Входная проба не внесена"
STATUS_PENDING = "Ожидает выходной пробы"
STATUS_FINISHED = "Выходная проба внесена"
STATUS_CLOSED = "Закрыт"
PASS_SOURCES = ("Рабочий журнал", "Бумажный журнал", "Имитация")
PASS_NUMBERS = {
    "ambient_temp": ("Температура воздуха, °C", None, None),
    "ambient_rh": ("Отн. влажность воздуха, %", 0, 100),
    "layer_mm": ("Толщина слоя, мм", 0, None),
    "density": ("Насыпная плотность, кг/м³", 0, None),
}
PANEL_UNITS = {
    "layer_mm": {"мм": 1, "м": 1000},
    "density": {"кг/м³": 1, "кг/м3": 1, "т/м³": 1000, "т/м3": 1000},
}


def pass_status(run: dict) -> str:
    """Определяет этап прохода по влажности в пробах и отметке о закрытии."""
    sides = {s["side"] for s in run.get("samples", []) if s.get("moisture") is not None}
    if run.get("closed"):
        return STATUS_CLOSED
    if "out" in sides:
        return STATUS_FINISHED
    return STATUS_PENDING if "in" in sides else STATUS_NEW


def model_name(code: str) -> str:
    return f"МИГ-{code}" if code else ""


def catalog_choice(choices, *, blank: str | None = None, label_of=str) -> QComboBox:
    options = {value: label_of(value) for value in choices}
    if blank is not None:
        options = {"": blank, **{key: text for key, text in options.items() if key}}
    return combo(options)


def select_choice(field: QComboBox, value: str | None) -> None:
    index = field.findData(value)
    if index < 0 and value not in (None, ""):
        field.addItem(str(value), value)
        index = field.count() - 1
    field.setCurrentIndex(max(0, index))


class JournalWindow(QMainWindow):
    """Переключает журнал, карточку и справочники, открывает диалог сравнения."""
    def __init__(self, repository):
        super().__init__()
        self.repo = repository
        self.runs: list[dict] = []
        self.visible_runs: list[dict] = []
        self.editor: PassCard | None = None
        self.setWindowTitle("МИГ · Журнал измерений")
        self.resize(1380, 890)
        self.setMinimumSize(980, 660)
        self.setStyleSheet(JOURNAL_STYLE)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(central)

        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(214)
        aside = QVBoxLayout(sidebar)
        aside.setContentsMargins(16, 25, 16, 23)
        aside.setSpacing(8)
        aside.addWidget(label("МИГ", "brand"))
        aside.addWidget(label("Журнал измерений", "appName"))
        aside.addSpacing(25)
        self.pages = QStackedWidget()
        self.nav_group = QButtonGroup(self)
        self.nav = {}
        for title, fun in (
            ("Проходы", self._return_to_work),
            ("Сравнение", lambda: self._compare()),
            ("Справочники", self._show_reference),
        ):
            button = action(title)
            button.setProperty("nav", True)
            button.setCheckable(True)
            button.clicked.connect(fun)
            self.nav_group.addButton(button)
            self.nav[title] = button
            aside.addWidget(button)
        aside.addStretch(1)
        aside.addWidget(label("Рабочее место", "asideNote"))
        aside.addWidget(label("Оператор", "appName"))
        layout.addWidget(sidebar)
        layout.addWidget(self.pages, 1)

        self.passes = self._build_passes()
        self.reference = self._build_reference()
        self.pages.addWidget(self.passes)
        self.pages.addWidget(self.reference)
        self.nav["Проходы"].setChecked(True)
        self._refresh_runs()

    def _body(self) -> tuple[QWidget, QVBoxLayout]:
        panel = QWidget()
        panel.setObjectName("body")
        content = QVBoxLayout(panel)
        content.setContentsMargins(31, 25, 31, 25)
        content.setSpacing(15)
        return panel, content

    def _build_passes(self) -> QWidget:
        panel, content = self._body()
        heading = QHBoxLayout()
        heading.addWidget(label("Журнал проходов", "heading"), 1)
        new = action("Новый проход", primary=True)
        new.clicked.connect(self._new_run)
        heading.addWidget(new)
        content.addLayout(heading)

        filters = field_grid()
        self.filter_search = line("Партия, машина или номер прохода")
        self.filter_model = catalog_choice(catalog.MODELS, blank="Все модели", label_of=model_name)
        self.filter_crop = catalog_choice(catalog.CROPS, blank="Все культуры")
        self.filter_status = combo({
            "": "Все проходы",
            STATUS_PENDING: STATUS_PENDING,
            STATUS_FINISHED: STATUS_FINISHED,
            STATUS_NEW: STATUS_NEW,
            STATUS_CLOSED: STATUS_CLOSED,
        })
        self.filter_from = line("ДД.ММ.ГГГГ")
        self.filter_to = line("ДД.ММ.ГГГГ")
        for i, (caption, field) in enumerate((
            ("Поиск", self.filter_search), ("Модель", self.filter_model),
            ("Культура", self.filter_crop), ("Статус проб", self.filter_status),
            ("Дата с", self.filter_from), ("Дата по", self.filter_to),
        )):
            add_field(filters, i // 4, i % 4, caption, field)
        content.addLayout(filters)
        for field in (self.filter_model, self.filter_crop, self.filter_status):
            field.currentIndexChanged.connect(self._filter_runs)
        for field in (self.filter_search, self.filter_from, self.filter_to):
            field.textChanged.connect(self._filter_runs)
        self.table = RecordTable(
            ["Дата", "Партия", "Сушилка", "Проход", "Культура", "Статус"], min_height=360,
        )
        self.table.row_opened.connect(self._open_selected)
        content.addWidget(self.table, 1)
        bottom = QHBoxLayout()
        self.list_status = label("")
        bottom.addWidget(self.list_status, 1)
        refresh = action("Обновить")
        refresh.clicked.connect(self._refresh_runs)
        open_pass = action("Открыть проход")
        open_pass.clicked.connect(lambda: self._open_selected(self.table.currentRow()))
        bottom.addWidget(refresh)
        bottom.addWidget(open_pass)
        content.addLayout(bottom)
        return panel

    def _build_reference(self) -> QWidget:
        panel, content = self._body()
        content.addWidget(label("Справочники", "heading"))
        fields = field_grid()
        crops = catalog_choice(catalog.CROPS, blank="Выберите культуру")
        purposes = catalog_choice(catalog.PURPOSES, blank="Выберите назначение")
        uses = catalog_choice(catalog.USES, blank="Без уточнения")
        moisture = line("Например, 19,0")
        for index, (caption, field) in enumerate((
            ("Культура", crops), ("Назначение", purposes),
            ("Использование", uses), ("Влажность входа, %", moisture),
        )):
            add_field(fields, 0, index, caption, field)
        content.addLayout(fields)
        table = RecordTable(["Показатель", "Ограничение", "Источник"], min_height=350)
        content.addWidget(table, 1)
        note = label("Правила руководства МИГ.00.00.000 РЭ, раздел 5.")
        note.setWordWrap(True)
        content.addWidget(note)

        def display_limits() -> None:
            if not crops.currentData():
                note.setText("Выберите культуру для просмотра ограничений.")
                table.set_records([])
                return
            try:
                w_in = number(moisture, "Влажность входа", 0, 100, open_upper=True)
                limits = _resolve(crops.currentData(), purposes.currentData(), uses.currentData(), w_in, 1.5)
            except ValueError as exc:
                note.setText(str(exc))
                table.set_records([])
                return
            table.set_records([
                [rule.get("label"), rule.get("value"), rule.get("source")]
                for rule in limits.get("rules", [])
            ])
            note.setText(" ".join(limits.get("notes", [])) or "Руководство МИГ.00.00.000 РЭ, раздел 5.")

        for field in (crops, purposes, uses):
            field.currentIndexChanged.connect(display_limits)
        moisture.textChanged.connect(display_limits)
        display_limits()
        return panel

    def _refresh_runs(self) -> None:
        try:
            self.runs = self.repo.list_runs()
        except Exception as exc:
            self.list_status.setText(f"Журнал не обновлён. {exc}")
            return
        self._filter_runs()

    def _filter_runs(self) -> None:
        """Фильтрует загруженные проходы и сохраняет соответствие строк записям."""
        search = self.filter_search.text().strip().casefold()
        try:
            first = read_date(self.filter_from) if self.filter_from.text().strip() else ""
            last = read_date(self.filter_to) if self.filter_to.text().strip() else "9999-12-31"
        except ValueError:
            self.list_status.setText("Для отбора по дате укажите ДД.ММ.ГГГГ.")
            return
        if first > last:
            self.list_status.setText("Начальная дата должна быть не позже конечной.")
            return
        selected_model = self.filter_model.currentData()
        selected_crop = self.filter_crop.currentData()
        selected_status = self.filter_status.currentData()
        self.visible_runs = [
            row for row in self.runs
            if first <= str(row.get("date") or "") <= last
            and (not selected_model or row.get("machine_model") == selected_model)
            and (not selected_crop or row.get("crop") == selected_crop)
            and (not selected_status or pass_status(row) == selected_status)
            and search in " ".join(
                display(value).casefold() for value in (
                    row.get("lot"), row.get("machine_id"), model_name(row.get("machine_model", "")),
                    row.get("run_no"),
                )
            )
        ]
        self.table.set_records([
            [
                show_date(row.get("date")), row.get("lot"),
                " · ".join(filter(None, (model_name(row.get("machine_model", "")), row.get("machine_id")))),
                row.get("run_no"), row.get("crop"),
                f"{pass_status(row)} · Имитация" if row.get("source") == "Имитация" else pass_status(row),
            ]
            for row in self.visible_runs
        ])
        self.list_status.setText(f"Проходов  {len(self.visible_runs)}")

    def _new_run(self) -> None:
        self._edit_run({"date": date.today().isoformat(), "revision": 0})

    def _open_selected(self, row: int) -> None:
        if not 0 <= row < len(self.visible_runs):
            return
        try:
            run = self.repo.get_run(self.visible_runs[row]["id"])
        except Exception as exc:
            QMessageBox.warning(self, "Проход не открыт", str(exc))
            return
        self._edit_run(run)

    def _edit_run(self, run: dict) -> None:
        if self.editor is not None and not self.editor.can_leave():
            return
        if self.editor is not None:
            self.pages.removeWidget(self.editor)
            self.editor.deleteLater()
        self.editor = PassCard(self.repo, run, self.runs, self)
        self.pages.addWidget(self.editor)
        self.pages.setCurrentWidget(self.editor)
        self.nav["Проходы"].setChecked(True)

    def _show_passes(self) -> None:
        if self.editor is not None:
            if not self.editor.can_leave():
                self.nav["Проходы"].setChecked(True)
                return
            self.pages.removeWidget(self.editor)
            self.editor.deleteLater()
            self.editor = None
        self.pages.setCurrentWidget(self.passes)
        self.nav["Проходы"].setChecked(True)
        self._refresh_runs()

    def _return_to_work(self) -> None:
        if self.editor is not None:
            self.pages.setCurrentWidget(self.editor)
        else:
            self._show_passes()

    def _show_reference(self) -> None:
        self.pages.setCurrentWidget(self.reference)
        self.nav["Справочники"].setChecked(True)

    def _compare(self, *, run_id: str | None = None) -> None:
        from .comparison import ComparisonDialog

        active = self.pages.currentWidget()
        if run_id is None and active is self.editor:
            run_id = self.editor.run.get("id")
        current_row = self.table.currentRow()
        if run_id is None and active is self.passes and 0 <= current_row < len(self.visible_runs):
            run_id = self.visible_runs[current_row]["id"]
        try:
            ComparisonDialog(self.repo, run_id=run_id, parent=self).exec()
        except Exception as exc:
            QMessageBox.warning(self, "Сравнение не открыто", str(exc))
        finally:
            self.nav["Справочники" if active is self.reference else "Проходы"].setChecked(True)

    def closeEvent(self, event) -> None:
        if self.editor is not None and not self.editor.can_leave():
            event.ignore()
        else:
            event.accept()


class PassCard(QWidget):
    """Редактирует рабочую копию прохода с привязкой к сохранённой редакции."""
    def __init__(self, repo, run: dict, runs: list[dict], parent: JournalWindow):
        super().__init__()
        self.setObjectName("body")
        self.repo = repo
        self.run = run
        self.runs = runs
        self.journal = parent
        self.dirty = False
        self.operation_id: str | None = None
        # Диалоги меняют локальные списки. self.run остаётся основанием для сохранения.
        self.intervals = [dict(record) for record in run.get("intervals", [])]
        self.readings = [dict(record) for record in run.get("readings", [])]
        self.additional_samples: list[dict] = []

        content = QVBoxLayout(self)
        content.setContentsMargins(30, 20, 30, 20)
        content.setSpacing(12)
        back = action("К журналу проходов")
        back.clicked.connect(parent._show_passes)
        content.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)
        heading = QHBoxLayout()
        heading.addWidget(label("Измерения прохода", "heading"), 1)
        self.status = label("Новый проход", "badge")
        heading.addWidget(self.status)
        content.addLayout(heading)
        self.context = label("")
        content.addWidget(self.context)

        self.tabs = QTabWidget()
        self.tabs.addTab(scroll(self._samples_page()), "Пробы и условия")
        self.tabs.addTab(scroll(self._settings_page()), "Уставки и датчики")
        self.tabs.addTab(scroll(self._history_page()), "История прохода")
        self.tabs.currentChanged.connect(lambda page: self._refresh_events() if page == 2 else None)
        content.addWidget(self.tabs, 1)

        bottom = QHBoxLayout()
        self.notice = label("")
        self.notice.setWordWrap(True)
        bottom.addWidget(self.notice, 1)
        self.conflict = action("Сверить редакцию")
        self.conflict.hide()
        self.conflict.clicked.connect(lambda: self._open_revision(0))
        bottom.addWidget(self.conflict)
        save = action("Сохранить проход", primary=True)
        save.clicked.connect(self._save)
        bottom.addWidget(save)
        content.addLayout(bottom)
        self._populate()

    def _samples_page(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 14, 9, 6)
        layout.setSpacing(14)
        self.sample_forms = {side: SampleFields(side) for side in SIDES}
        samples = QHBoxLayout()
        for entry in self.sample_forms.values():
            samples.addWidget(entry, 1)
            entry.changed.connect(self._mark_dirty)
        layout.addLayout(samples)

        condition_box, condition_layout = card("Условия на входе")
        conditions = field_grid()
        self.numbers = {}
        for index, (key, (caption, _minimum, _maximum)) in enumerate(PASS_NUMBERS.items()):
            field = line()
            if key == "layer_mm":
                field.setToolTip("Можно ввести 250 мм или 0,25 м.")
            if key == "density":
                field.setToolTip("Можно ввести 850 кг/м³ или 0,85 т/м³.")
            field.textEdited.connect(self._mark_dirty)
            add_field(conditions, 0, index, caption, field)
            self.numbers[key] = field
        condition_layout.addLayout(conditions)
        layout.addWidget(condition_box)

        pass_box, pass_layout = card("Партия и сушилка")
        self.machine_model = catalog_choice(catalog.MODELS, blank="Выберите модель", label_of=model_name)
        self.machine_id = QComboBox()
        self.machine_id.setEditable(True)
        self.machine_id.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.machine_id.setMinimumContentsLength(8)
        self.machine_id.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.machine_id.lineEdit().setPlaceholderText("Серийный или инвентарный номер")
        self.lot = line("Номер или название партии")
        self.run_no = QSpinBox()
        self.run_no.setRange(1, 999999)
        self.run_date = line("ДД.ММ.ГГГГ")
        self.crop = catalog_choice(catalog.CROPS, blank="Не указана")
        self.variant = catalog_choice((), blank="Не указана")
        self.purpose = catalog_choice(catalog.PURPOSES)
        select_choice(self.purpose, "Не указано")
        self.use = catalog_choice(catalog.USES, blank="Без уточнения")
        self.max_speed = line("Значение из настроек СП310")
        self.previous = QComboBox()
        self.previous.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.previous.setMinimumContentsLength(8)
        self.author = line("Имя оператора")
        self.source = catalog_choice(PASS_SOURCES)
        self.configure_fields = {
            "atmospheric_kpa": ("Атмосферное давление, кПа", line()),
            "fan_nominal_hz": ("Номинальная частота нагрева, Гц", line()),
            "cooling_nominal_hz": ("Номинальная частота охлаждения, Гц", line()),
        }
        self.machine_model.currentIndexChanged.connect(self._machine_choices)
        self.crop.currentIndexChanged.connect(self._variant_choices)
        self.lot.textChanged.connect(self._previous_choices)
        self.run_no.valueChanged.connect(self._previous_choices)
        details = field_grid()
        for index, (caption, field) in enumerate((
            ("Модель", self.machine_model), ("Экземпляр", self.machine_id),
            ("Партия", self.lot), ("Номер прохода", self.run_no),
            ("Дата прохода", self.run_date), ("Скорость при 100 %, м/ч", self.max_speed),
            ("Предыдущий проход партии", self.previous), ("Оператор", self.author),
            ("Культура", self.crop), ("Разновидность", self.variant),
            ("Назначение", self.purpose), ("Использование", self.use),
            *self.configure_fields.values(),
            ("Источник карточки", self.source),
        )):
            add_field(details, index // 4, index % 4, caption, field)
            if isinstance(field, QComboBox):
                field.currentIndexChanged.connect(self._mark_dirty)
            elif isinstance(field, QSpinBox):
                field.valueChanged.connect(self._mark_dirty)
            else:
                field.textEdited.connect(self._mark_dirty)
        self.machine_id.lineEdit().textEdited.connect(self._mark_dirty)
        pass_layout.addLayout(details)
        layout.addWidget(pass_box)

        sample_box, sample_layout = card("Дополнительные пробы")
        self.repeats = RecordTable(["Место в процессе", "Время", "Влажность, %", "Погрешность, п. п.", "Описание"], min_height=128)
        self.repeats.row_opened.connect(lambda row: self._edit_sample(row))
        sample_layout.addWidget(self.repeats)
        buttons = QHBoxLayout()
        add = action("Добавить пробу")
        add.clicked.connect(lambda: self._edit_sample())
        edit = action("Изменить пробу")
        edit.clicked.connect(lambda: self._edit_sample(self.repeats.currentRow()))
        remove = action("Убрать пробу")
        remove.clicked.connect(lambda: self._remove(self.additional_samples, self.repeats, self._refresh_samples))
        primary_details = action("Основная проба")
        primary_details.setToolTip("Место отбора и источник основной пробы")
        primary_details.clicked.connect(self._primary_sample_details)
        for button in (add, edit, remove, primary_details):
            buttons.addWidget(button)
        buttons.addStretch(1)
        sample_layout.addLayout(buttons)
        layout.addWidget(sample_box)
        layout.addStretch(1)
        return panel

    def _settings_page(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 14, 9, 6)
        layout.setSpacing(12)
        intervals_box, intervals_layout = card("Интервалы фактических уставок")
        self.modes = RecordTable(["Начало и конец", "Фаза", "Лента, %", "Агент, °C", "Вентиляция и охлаждение"], min_height=165)
        self.modes.row_opened.connect(self._edit_mode)
        intervals_layout.addWidget(self.modes)
        intervals_buttons = QHBoxLayout()
        add = action("Добавить интервал")
        add.clicked.connect(lambda: self._edit_mode())
        edit = action("Изменить")
        edit.clicked.connect(lambda: self._edit_mode(self.modes.currentRow()))
        remove = action("Убрать")
        remove.clicked.connect(lambda: self._remove(self.intervals, self.modes, self._refresh_modes))
        for button in (add, edit, remove):
            intervals_buttons.addWidget(button)
        intervals_buttons.addStretch(1)
        intervals_layout.addLayout(intervals_buttons)
        layout.addWidget(intervals_box)

        readings_box, readings_layout = card("Показания датчиков")
        self.observations = RecordTable(["Время", "Канал", "Значение", "Источник и точка отбора"], min_height=182)
        self.observations.row_opened.connect(self._edit_reading)
        readings_layout.addWidget(self.observations)
        reading_buttons = QHBoxLayout()
        add_temperatures = action("Парные температуры")
        add_temperatures.clicked.connect(lambda: self._edit_temperatures())
        add_observation = action("Отдельное показание")
        add_observation.clicked.connect(lambda: self._edit_reading())
        edit = action("Изменить")
        edit.clicked.connect(lambda: self._edit_reading(self.observations.currentRow()))
        remove = action("Убрать")
        remove.clicked.connect(lambda: self._remove(self.readings, self.observations, self._refresh_readings))
        for button in (add_temperatures, add_observation, edit, remove):
            reading_buttons.addWidget(button)
        reading_buttons.addStretch(1)
        readings_layout.addLayout(reading_buttons)
        layout.addWidget(readings_box)
        layout.addStretch()
        return panel

    def _history_page(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 14, 9, 6)
        layout.setSpacing(12)
        events_box, events_layout = card("Ход прохода")
        self.events = RecordTable(["Время", "Событие", "Показание или подробности"], min_height=178)
        events_layout.addWidget(self.events)
        layout.addWidget(events_box)
        history_box, history_layout = card("Сохранённые редакции")
        self.history = RecordTable(["Редакция", "Время записи", "Оператор", "Причина"], min_height=158)
        self.history.row_opened.connect(self._open_revision)
        history_layout.addWidget(self.history)
        buttons = QHBoxLayout()
        inspect = action("Просмотреть редакцию")
        inspect.clicked.connect(lambda: self._open_revision(self.history.currentRow()))
        compare = action("Открыть сравнение")
        compare.clicked.connect(lambda: self.journal._compare(run_id=self.run.get("id")))
        buttons.addWidget(inspect)
        refresh = action("Обновить историю")
        refresh.clicked.connect(self._refresh_history)
        buttons.addWidget(refresh)
        buttons.addWidget(compare)
        buttons.addStretch()
        history_layout.addLayout(buttons)
        layout.addWidget(history_box)

        notes_box, notes_layout = card("Примечания к проходу")
        self.archived = QCheckBox("Закрыть архивный проход с пропусками")
        self.comment = line("Например, время отбора выходной пробы не записано")
        self.reason = line("Причина исправления (при наличии)")
        fields = field_grid()
        add_field(fields, 0, 0, "Что известно о проходе", self.comment)
        add_field(fields, 0, 1, "Причина новой редакции", self.reason)
        notes_layout.addWidget(self.archived)
        notes_layout.addLayout(fields)
        self.archived.toggled.connect(self._mark_dirty)
        self.comment.textEdited.connect(self._mark_dirty)
        self.reason.textEdited.connect(self._mark_dirty)
        layout.addWidget(notes_box)
        layout.addStretch()
        return panel

    def _populate(self) -> None:
        run = self.run
        select_choice(self.machine_model, run.get("machine_model"))
        self.machine_id.setEditText(run.get("machine_id") or "")
        self.lot.setText(run.get("lot") or "")
        self.run_no.setValue(run.get("run_no") or 1)
        self.run_date.setText(show_date(run.get("date")))
        select_choice(self.crop, run.get("crop"))
        select_choice(self.variant, run.get("variant"))
        select_choice(self.purpose, run.get("purpose") or "Не указано")
        select_choice(self.use, run.get("use"))
        self.max_speed.setText(display(run.get("max_speed_mh")))
        select_choice(self.previous, run.get("previous_id"))
        self.comment.setText(run.get("comment") or "")
        self.reason.clear()
        self.author.setText(run.get("author") or "")
        select_choice(self.source, run.get("source") or PASS_SOURCES[0])
        self.archived.setChecked(bool(run.get("closed")))
        for key, field in self.numbers.items():
            field.setText(display(run.get(key)))
        for key, (_caption, field) in self.configure_fields.items():
            field.setText(display(run.get(key)))
        for entry in self.sample_forms.values():
            entry.load(None)
        # В основных полях показываем по первой неповторной пробе с каждой стороны.
        found_sides = set()
        for sample in run.get("samples", []):
            side = sample.get("side")
            if side in self.sample_forms and side not in found_sides and not sample.get("repeat"):
                self.sample_forms[side].load(sample)
                found_sides.add(side)
            else:
                self.additional_samples.append(dict(sample))
        self._refresh_samples()
        self._refresh_modes()
        self._refresh_readings()
        self._refresh_history()
        self._show_saved()

    def _mark_dirty(self, *_args) -> None:
        """Отмечает правку и сбрасывает ключ повтора для прежнего набора данных."""
        self.operation_id = None
        self.dirty = True
        if hasattr(self, "notice"):
            self.notice.setText("Несохранённые изменения")
        self._refresh_context()

    def _refresh_context(self) -> None:
        if not hasattr(self, "use"):
            return
        text = " · ".join(part for part in (
            model_name(self.machine_model.currentData()),
            f"Партия {self.lot.text().strip()}" if self.lot.text().strip() else "",
            " ".join(filter(None, (self.crop.currentData(), (self.use.currentData() or "").lower()))),
            f"Проход {self.run_no.value()}",
            self.source.currentData() if self.source.currentData() == "Имитация" else "",
        ) if part)
        self.context.setText(text)

    def _machine_choices(self) -> None:
        current = self.machine_id.currentText()
        model = self.machine_model.currentData()
        unique = sorted({
            row["machine_id"] for row in self.runs
            if row.get("machine_model") == model and row.get("machine_id")
        }, key=str.casefold)
        with_update = self.machine_id.blockSignals(True)
        self.machine_id.clear()
        self.machine_id.addItems(unique)
        self.machine_id.setEditText(current)
        self.machine_id.blockSignals(with_update)

    def _variant_choices(self) -> None:
        value = self.variant.currentData()
        self.variant.clear()
        self.variant.addItem("Не указана", "")
        variants = [item for item in catalog.variants_for(self.crop.currentData()) if item]
        for variant in variants:
            self.variant.addItem(variant, variant)
        if value in variants:
            select_choice(self.variant, value)

    def _previous_choices(self) -> None:
        value = self.previous.currentData()
        self.previous.clear()
        self.previous.addItem("Без привязки", None)
        lot = self.lot.text().strip().casefold()
        for row in self.runs:
            if (display(row.get("lot")).casefold() == lot and row.get("id") != self.run.get("id")
                    and (row.get("run_no") or 0) < self.run_no.value()):
                self.previous.addItem(
                    f"{show_date(row.get('date'))} · {model_name(row.get('machine_model', ''))} · проход {row['run_no']}",
                    row["id"],
                )
        if self.previous.findData(value) >= 0:
            select_choice(self.previous, value)

    def _refresh_samples(self) -> None:
        self.repeats.set_records([
            [SIDES.get(row.get("side"), ""), show_time(row.get("time")), row.get("moisture"),
             row.get("meter_error"), " · ".join(filter(None, (
                 row.get("location"), row.get("source"), "Повтор" if row.get("repeat") else "",
             )))]
            for row in self.additional_samples
        ])
        self._refresh_events()

    def _edit_sample(self, row: int | None = None) -> None:
        if row is not None and not 0 <= row < len(self.additional_samples):
            return
        original = self.additional_samples[row] if row is not None else {"repeat": True}
        dialog = SampleDialog(original, self)
        if not dialog.exec():
            return
        if row is None:
            self.additional_samples.append(dialog.payload)
        else:
            self.additional_samples[row] = dialog.payload
        self._mark_dirty()
        self._refresh_samples()

    def _primary_sample_details(self) -> None:
        side_dialog = QDialog(self)
        side_dialog.setWindowTitle("Основная проба")
        layout = QVBoxLayout(side_dialog)
        layout.addWidget(label("Выберите пробу для уточнения места и источника"))
        for side, caption in SIDES.items():
            button = action(caption)
            button.clicked.connect(lambda _checked=False, key=side: side_dialog.done(1 if key == "in" else 2))
            layout.addWidget(button)
        result = side_dialog.exec()
        if not result:
            return
        side = "in" if result == 1 else "out"
        entry = self.sample_forms[side]
        try:
            sample = entry.collect() or {**entry.sample, "side": side}
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте основную пробу", str(exc))
            return
        dialog = SampleDialog(sample, self)
        dialog.side.setEnabled(False)
        dialog.entry.repeat.setEnabled(False)
        if dialog.exec():
            entry.load(dialog.payload)
            self._mark_dirty()
            self._refresh_events()

    def _refresh_modes(self) -> None:
        self.modes.set_records([
            [
                " — ".join(filter(None, (show_time(row.get("start")), show_time(row.get("end"))))),
                "Остановка ленты" if row.get("stopped") else PHASES.get(row.get("phase"), ""),
                row.get("speed_pct"), row.get("air_temp"),
                " · ".join(display(row.get(k)) + " %" for k in ("fan_pct", "cooling_pct") if row.get(k) is not None),
            ]
            for row in self.intervals
        ])
        self._refresh_events()

    def _edit_mode(self, row: int | None = None) -> None:
        if row is not None and not 0 <= row < len(self.intervals):
            return
        dialog = ModeDialog(self.intervals[row] if row is not None else None, self)
        if not dialog.exec():
            return
        if row is None:
            self.intervals.append(dialog.payload)
        else:
            self.intervals[row] = dialog.payload
        self._mark_dirty()
        self._refresh_modes()

    def _refresh_readings(self) -> None:
        self.observations.set_records([
            [show_time(row.get("time")), reading_name(row.get("channel") or ""),
             f"{display(row.get('value'))} {row.get('unit') or ''}".strip(),
             " · ".join(filter(None, (row.get("source"), row.get("location"))))]
            for row in self.readings
        ])
        self._refresh_events()

    def _edit_reading(self, row: int | None = None) -> None:
        if row is not None and not 0 <= row < len(self.readings):
            return
        original = self.readings[row] if row is not None else None
        if original is not None:
            group = original.get("channel", "").rpartition("_")[0]
            if group in TEMPERATURE_GROUPS:
                self._edit_temperatures(group, row)
                return
        dialog = ObservationDialog(original, self)
        if not dialog.exec():
            return
        if row is None:
            self.readings.append(dialog.payload)
        else:
            self.readings[row] = dialog.payload
        self._mark_dirty()
        self._refresh_readings()

    def _edit_temperatures(self, group: str | None = None, row: int | None = None) -> None:
        """Открывает связанные строки одной пары датчиков в общем редакторе."""
        matching = []
        if row is not None:
            old = self.readings[row]
            record_group = old.get("reading_group")
            matching = [
                i for i, reading in enumerate(self.readings)
                if i == row or (
                    record_group and reading.get("reading_group") == record_group
                    and reading.get("channel", "").rpartition("_")[0] == group
                )
            ]
        dialog = TemperatureDialog(group, [self.readings[i] for i in matching], self)
        if dialog.exec():
            untouched = [reading for i, reading in enumerate(self.readings) if i not in matching]
            self.readings = [*untouched, *dialog.payload]
            self._mark_dirty()
            self._refresh_readings()

    def _remove(self, rows: list[dict], table: RecordTable, refresh) -> None:
        selected = table.currentRow()
        if 0 <= selected < len(rows):
            rows.pop(selected)
            self._mark_dirty()
            refresh()

    def _refresh_events(self) -> None:
        """Сводит текущие поля проб, интервалы и показания в одну хронологию."""
        if not hasattr(self, "events"):
            return
        samples = [*self.additional_samples]
        for form in self.sample_forms.values():
            try:
                sample = form.collect()
            except ValueError:
                sample = None
            if sample:
                samples.append(sample)
        rows = [
            (s.get("time"), f"Проба · {SIDES.get(s.get('side'), '')}",
             f"{display(s.get('moisture'))} %" if s.get("moisture") is not None else "Влажность не записана")
            for s in samples
        ]
        rows.extend(
            (r.get("start"), PHASES.get(r.get("phase")) or "Уставки",
             r.get("note") or ("Лента остановлена" if r.get("stopped") else "Изменение уставок"))
            for r in self.intervals
        )
        rows.extend(
            (r.get("time"), reading_name(r.get("channel", "")), f"{display(r.get('value'))} {r.get('unit') or ''}".strip())
            for r in self.readings
        )
        rows.sort(key=lambda row: _chronology(row[0]))
        self.events.set_records([[show_time(ts), event, details] for ts, event, details in rows])

    def _refresh_history(self) -> None:
        self.versions = []
        if self.run.get("id"):
            try:
                self.versions = self.repo.run_history(self.run["id"])
            except Exception as exc:
                self.history.setToolTip(f"История не загружена. {exc}")
        self.history.set_records([
            [row.get("revision"), show_time(row.get("saved_at")), row.get("author"), row.get("reason")]
            for row in self.versions
        ])

    def _open_revision(self, row: int) -> None:
        """Показывает сохранённый снимок редакции в отдельном окне."""
        if not 0 <= row < len(self.versions):
            return
        version = self.versions[row]["revision"]
        try:
            saved = self.repo.get_run(self.run["id"], revision=version)
        except Exception as exc:
            QMessageBox.warning(self, "Редакция не открыта", str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Редакция {version}")
        dialog.resize(780, 560)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(f"Редакция {version}", "heading"))
        layout.addWidget(label(
            f"{saved.get('lot') or ''} · {model_name(saved.get('machine_model', ''))} "
            f"· проход {saved.get('run_no') or ''} · {show_time(saved.get('saved_at'))}"
        ))
        details = RecordTable(["Раздел", "Время или поле", "Сохранённое значение"], min_height=360)
        fields = {
            "machine_id": "Экземпляр", "crop": "Культура", "variant": "Разновидность",
            "purpose": "Назначение", "use": "Использование", "author": "Оператор",
            "reason": "Причина", "comment": "Примечание", "source": "Источник карточки",
            "max_speed_mh": "Скорость при 100 %, м/ч",
            **{key: meta[0] for key, meta in PASS_NUMBERS.items()},
            **{key: meta[0] for key, meta in self.configure_fields.items()},
        }
        rows = [["Карточка", name, saved.get(key)] for key, name in fields.items() if saved.get(key) is not None]
        for entry in saved.get("samples", []):
            side = SIDES.get(entry.get("side"), "")
            data = " · ".join(filter(None, (
                _with_unit(entry.get("moisture"), "%"), _with_unit(entry.get("grain_temp"), "°C"),
                _with_unit(entry.get("meter_error"), "п. п."), entry.get("location"), entry.get("source"),
            )))
            rows.append([side, show_time(entry.get("time")), data])
        for entry in saved.get("intervals", []):
            data = " · ".join(filter(None, (
                _with_unit(entry.get("speed_pct"), "% ленты"), _with_unit(entry.get("air_temp"), "°C"),
                _with_unit(entry.get("fan_pct"), "% номинала"), entry.get("note"),
            )))
            rows.append(["Уставки", show_time(entry.get("start")), data])
        for entry in saved.get("readings", []):
            rows.append([reading_name(entry.get("channel", "")), show_time(entry.get("time")),
                         _with_unit(entry.get("value"), entry.get("unit") or "")])
        details.set_records(rows)
        layout.addWidget(details)
        close = action("Закрыть")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()

    def _collect(self) -> dict:
        """Собирает значения формы, сохраняя идентификатор и номер исходной редакции."""
        model = self.machine_model.currentData()
        machine = self.machine_id.currentText().strip()
        lot = self.lot.text().strip()
        if not model or not machine or not lot:
            raise ValueError("Укажите модель, экземпляр сушилки и номер партии.")
        samples = [s for field in self.sample_forms.values() if (s := field.collect()) is not None]
        samples.extend(self.additional_samples)
        return {
            **self.run, "machine_model": model, "machine_id": machine, "lot": lot,
            "run_no": self.run_no.value(), "date": read_date(self.run_date),
            "crop": self.crop.currentData() or "", "variant": self.variant.currentData() or "",
            "purpose": self.purpose.currentData() or "Не указано", "use": self.use.currentData() or "",
            "max_speed_mh": number(self.max_speed, "Скорость при 100 %", 0),
            "previous_id": self.previous.currentData(), "author": self.author.text().strip(),
            "source": self.source.currentData() or PASS_SOURCES[0],
            "reason": self.reason.text().strip() or self._default_reason(samples),
            "closed": self.archived.isChecked(), "comment": self.comment.text().strip(),
            "samples": samples, "intervals": self.intervals, "readings": self.readings,
            **{key: number(self.numbers[key], caption, low, high, units=PANEL_UNITS.get(key))
               for key, (caption, low, high) in PASS_NUMBERS.items()},
            **{key: number(field, caption, 0) for key, (caption, field) in self.configure_fields.items()},
        }

    def _default_reason(self, new_samples: list[dict]) -> str:
        if not self.run.get("revision"):
            return "Создан проход"
        has_out = lambda samples: any(s.get("side") == "out" and s.get("moisture") is not None for s in samples)
        if has_out(new_samples) and not has_out(self.run.get("samples", [])):
            return "Добавлена выходная проба"
        return "Обновлены данные прохода"

    def _save(self) -> None:
        """Сохраняет редакцию. При ошибке введённые данные остаются в карточке."""
        if self.run.get("revision") and not self.dirty:
            self._show_saved()
            return
        try:
            data = self._collect()
        except ValueError as exc:
            self.notice.setText(str(exc))
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        # Повтор без правок использует тот же ключ, если ответ базы потерялся.
        if self.operation_id is None:
            self.operation_id = str(uuid4())
        try:
            saved = self.repo.save_run(data, operation_id=self.operation_id)
        except RevisionConflictError as exc:
            self.notice.setText(f"Не сохранено. {exc}")
            self._show_revision_conflict()
            return
        except Exception as exc:
            self.notice.setText(f"Не сохранено. {exc}")
            return
        self.run = {**data, **saved}
        self.operation_id = None
        self.reason.clear()
        self._refresh_events()
        self._refresh_history()
        self._show_saved()

    def _show_saved(self) -> None:
        self.dirty = False
        self.conflict.hide()
        revision = self.run.get("revision") or 0
        if revision:
            self.status.setText(pass_status(self.run))
            warnings = _reference_warnings(self.run)
            if self.run.get("closed") and not self.run.get("comment"):
                present = {row["side"] for row in self.run.get("samples", []) if row.get("moisture") is not None}
                if missing := [caption.lower() for side, caption in SIDES.items() if side not in present]:
                    warnings.append("Влажность не записана " + " и ".join(missing) + ".")
            self.notice.setText(" ".join([f"Сохранено · редакция {revision}.", *warnings]))
        else:
            self.status.setText("Новый проход")
            self.notice.setText("Выходную пробу можно добавить после выгрузки.")
        self._refresh_context()

    def _show_revision_conflict(self) -> None:
        """Показывает номер и автора новой редакции для ручной сверки."""
        if not self.run.get("id"):
            return
        self._refresh_history()
        if not self.versions:
            return
        latest = self.versions[0]
        if latest["revision"] <= self.run["revision"]:
            return
        author = latest.get("author") or "оператор не указан"
        self.notice.setText(
            f"Не сохранено. В журнале уже есть редакция {latest['revision']} ({author}). "
            "Введённые данные остались в форме."
        )
        self.conflict.show()

    def can_leave(self) -> bool:
        """Разрешает закрытие после сохранения или явного отказа от изменений."""
        if not self.dirty:
            return True
        choice = QMessageBox.question(
            self, "Изменения прохода", "В карточке есть несохранённые данные. Сохранить изменения?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if choice == QMessageBox.StandardButton.Save:
            self._save()
            return not self.dirty
        return choice == QMessageBox.StandardButton.Discard


def _with_unit(value, unit: str) -> str:
    return f"{display(value)} {unit}".strip() if value is not None else ""


def _chronology(at) -> datetime:
    """Приводит времена к UTC для сортировки, отсутствующие ставит в конец."""
    if at is None:
        return datetime.max.replace(tzinfo=timezone.utc)
    try:
        return (datetime.fromisoformat(at) if isinstance(at, str) else at).astimezone(timezone.utc)
    except (ValueError, AttributeError):
        return datetime.max.replace(tzinfo=timezone.utc)


def _resolve(crop, purpose, use, moisture, meter_error) -> dict:
    from .engine import resolve_limits

    return resolve_limits({
        "crop": crop, "purpose": purpose, "use": use,
        "moisture_in": moisture, "meter_error": meter_error,
    })


def _reference_warnings(run: dict) -> list[str]:
    if not run.get("crop"):
        return []
    inlet = next((
        row for row in run.get("samples", [])
        if row.get("side") == "in" and row.get("moisture") is not None
    ), {})
    try:
        limits = _resolve(
            run["crop"], run.get("purpose"), run.get("use"), inlet.get("moisture"),
            inlet.get("meter_error") if inlet.get("meter_error") is not None else 1.5,
        )
    except ValueError:
        return ["Для сохранённых данных рекомендации РЭ не определены."]
    warnings = []
    layer = run.get("layer_mm")
    if layer is not None and limits.get("layer_min_mm") is not None and limits.get("layer_max_mm") is not None:
        if not limits["layer_min_mm"] <= layer <= limits["layer_max_mm"]:
            warnings.append("Толщина слоя вне ориентира РЭ.")
    if limits.get("air_max") is not None and any(
        row.get("air_temp") is not None and row["air_temp"] > limits["air_max"]
        for row in run.get("intervals", [])
    ):
        warnings.append("Уставка агента выше ориентира РЭ.")
    if limits.get("air_max") is not None and any(
        row.get("channel", "").startswith("air_") and row.get("value") is not None
        and row["value"] > limits["air_max"] for row in run.get("readings", [])
    ):
        warnings.append("Температура агента выше ориентира РЭ.")
    if limits.get("grain_max") is not None and any(
        row.get("channel", "").startswith("grain_") and row.get("value") is not None
        and row["value"] > limits["grain_max"] for row in run.get("readings", [])
    ):
        warnings.append("Записан нагрев зерна выше ориентира РЭ.")
    for row in run.get("readings", []):
        if row.get("channel") == "pressure" and row.get("value") is not None:
            value = row["value"] / 1000 if row.get("unit") == "Па" else row["value"]
            if not limits["pressure_min_kpa"] <= value <= limits["pressure_max_kpa"]:
                warnings.append("Давление в горячей камере вне ориентира РЭ.")
                break
    return warnings
