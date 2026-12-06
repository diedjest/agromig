"""Окно инженера для подбора и проверки режимов сушки.

AdvisorForm собирает ввод. Фоновая задача передаёт этот снимок в engine,
а ResultPanel показывает ответ. Сценарий записывается отдельной командой.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Any
from uuid import uuid4

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import catalog, engine
from .advisor_form import AdvisorForm
from .advisor_result import ResultPanel
from .advisor_widgets import (
    ADVISOR_STYLE,
    button,
    card,
    display_date,
    fill_table,
    font,
    heading,
    horizontal,
    note,
    scroll_area,
    table,
    text,
)


_MODE_TEXT = {"recommend": "Подбор", "predict": "Проверка уставок"}


def _when(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.utcoffset() is not None else None


def _run_start(run: dict[str, Any]) -> datetime | None:
    times = [_when(sample.get("time")) for sample in run.get("samples") or [] if sample.get("side") == "in"]
    first = min((value for value in times if value is not None), default=None)
    if first is not None:
        return first
    try:
        return datetime.fromisoformat(run.get("date") or "").astimezone()
    except ValueError:
        return None


def _planning_time(inputs: dict[str, Any], start: Any = None) -> datetime | None:
    """Находит самый ранний известный момент для отбора опорного прохода."""
    keys = ("run_started_at", "cutoff", "measured_at", "planned_at")
    times = [_when(value) for value in (start, *(inputs.get(key) for key in keys))]
    return min((value for value in times if value is not None), default=None)


def _check_reference(inputs: dict[str, Any], run_id: Any = None, start: Any = None) -> None:
    """Проверяет принадлежность опоры другому проходу и время её выходной пробы."""
    reference = inputs.get("reference")
    if not reference:
        return
    if run_id is not None and reference.get("run_id") == run_id:
        raise ValueError("Текущий проход нельзя использовать как собственный опорный проход.")
    target_start = _planning_time(inputs, start)
    outlet = _when(reference.get("outlet_time"))
    if target_start is None or outlet is None:
        raise ValueError("Для опоры нужны время выхода опорной пробы и время входа текущего прохода.")
    if outlet >= target_start:
        raise ValueError("Опорная выходная проба должна предшествовать входу текущего прохода.")


class _CalculationSignals(QObject):
    """Передаёт из фоновой задачи либо словарь результата, либо текст ошибки."""
    succeeded = Signal(object)
    failed = Signal(str)


class _Calculation(QRunnable):
    """Вызывает численную модель в рабочем потоке Qt."""
    def __init__(self, mode: str, inputs: dict[str, Any], settings: dict[str, Any]) -> None:
        super().__init__()
        self.mode = mode
        self.inputs = inputs
        self.settings = settings
        self.signals = _CalculationSignals()

    def run(self) -> None:
        try:
            if self.mode == "recommend":
                result = engine.recommend(self.inputs)
            else:
                result = engine.predict(self.inputs, self.settings)
        except (ValueError, ArithmeticError, RuntimeError) as error:
            self.signals.failed.emit(str(error))
        except Exception as error:
            self.signals.failed.emit(f"Не удалось выполнить расчёт. {error}")
        else:
            self.signals.succeeded.emit(result)


class AdvisorWindow(QMainWindow):
    """Управляет формой сценария, его редакциями и запуском вычислений.

    _dirty означает, что есть изменения для сохранения. _stale означает,
    что прежний прогноз больше не соответствует текущим условиям.
    """
    def __init__(self, repository: Any) -> None:
        super().__init__()
        self.repository = repository
        self.mode = "recommend"
        self.record: dict[str, Any] = {}
        self.result: dict[str, Any] = {}
        self._records: list[dict[str, Any]] = []
        self._dirty = False
        self._stale = False
        self._loading = False
        self._busy = False
        self._calculation: _Calculation | None = None
        self._save_token: str | None = None
        self.setWindowTitle("МИГ · Расчёт режимов сушки")
        self.setMinimumSize(785, 610)
        self.resize(1340, 900)
        self._build()
        self._load({})

    def _build(self) -> None:
        central = QWidget()
        central.setObjectName("advisor")
        central.setFont(font())
        central.setStyleSheet(ADVISOR_STYLE)
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_rail())

        main = QWidget()
        root.addWidget(main, 1)
        layout = QVBoxLayout(main)
        layout.setContentsMargins(25, 16, 25, 15)
        layout.setSpacing(9)
        layout.addLayout(self._build_header())
        layout.addLayout(self._build_tabs())
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_form_page())
        self.pages.addWidget(self._build_saved_page())
        layout.addWidget(self.pages, 1)

    def _build_rail(self) -> QWidget:
        rail = QFrame()
        rail.setObjectName("advisorRail")
        rail.setFixedWidth(193)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(15, 23, 15, 20)
        layout.setSpacing(8)
        layout.addWidget(heading("МИГ", "brand"))
        layout.addWidget(note("Расчёт режимов"))
        layout.addSpacing(20)
        scenarios = button("Сценарии")
        scenarios.setCheckable(True)
        scenarios.setChecked(True)
        scenarios.clicked.connect(lambda: self._show_mode(self.mode))
        layout.addWidget(scenarios)
        self.comparison_button = button("Сравнение")
        self.comparison_button.clicked.connect(self._open_comparison)
        layout.addWidget(self.comparison_button)
        reference = button("Справочники")
        reference.clicked.connect(self._show_catalog)
        layout.addWidget(reference)
        layout.addStretch(1)
        layout.addWidget(note("Рабочее место"))
        layout.addWidget(heading("Инженер", "section"))
        return rail

    def _build_header(self) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setSpacing(5)
        self.breadcrumb = note("Сценарии")
        layout.addWidget(self.breadcrumb)
        top = horizontal()
        top.addWidget(heading("Подбор режима сушки", "headline"), 1)
        self.basis_badge = note(warning=True)
        self.basis_badge.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.basis_badge)
        layout.addLayout(top)
        self.context = note()
        layout.addWidget(self.context)
        return layout

    def _build_tabs(self) -> QHBoxLayout:
        layout = horizontal()
        self.tabs = QButtonGroup(self)
        self.mode_buttons = {}
        for mode, title in (
            ("recommend", "Подобрать режим"),
            ("predict", "Проверить заданные уставки"),
            ("saved", "Сохранённые варианты"),
        ):
            tab = button(title)
            tab.setCheckable(True)
            tab.setProperty("tab", True)
            self.tabs.addButton(tab)
            self.mode_buttons[mode] = tab
            tab.clicked.connect(lambda checked=False, selected=mode: self._show_mode(selected))
            layout.addWidget(tab)
        layout.addStretch(1)
        self.mode_buttons["recommend"].setChecked(True)
        return layout

    def _build_form_page(self) -> QWidget:
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(9)
        area, content = scroll_area()
        content_layout = QHBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 1, 0)
        content_layout.setSpacing(13)
        form_card, left = card("Исходные условия и цель")
        self.form = AdvisorForm()
        self.form.changed.connect(self._changed)
        self.form.import_requested.connect(self._import_from_journal)
        self.form.limits_requested.connect(self._show_limits)
        self.form.reference_requested.connect(self._use_reference)
        left.addWidget(self.form)
        content_layout.addWidget(form_card, 6, Qt.AlignmentFlag.AlignTop)

        result_card, right = card("Уставки для оператора")
        self.result_title = right.itemAt(0).widget()
        self.result_panel = ResultPanel()
        right.addWidget(self.result_panel)
        content_layout.addWidget(result_card, 7, Qt.AlignmentFlag.AlignTop)
        page_layout.addWidget(area, 1)

        action_row = horizontal()
        self.calculate_button = button("Рассчитать")
        self.calculate_button.clicked.connect(self._calculate)
        action_row.addWidget(self.calculate_button)
        self.new_button = button("Новый сценарий")
        self.new_button.clicked.connect(self._new)
        action_row.addWidget(self.new_button)
        self.save_notice = note()
        action_row.addWidget(self.save_notice, 1)
        self.save_button = button("Сохранить черновик", primary=True)
        self.save_button.clicked.connect(self._save)
        action_row.addWidget(self.save_button)
        page_layout.addLayout(action_row)
        return page

    def _build_saved_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        self.saved_note = note("Выберите вариант, чтобы открыть его или посмотреть историю.")
        layout.addWidget(self.saved_note)
        self.saved_table = table(["Сценарий", "Ред.", "Партия", "Модель", "Вид расчёта", "Выход, %", "Сохранён"], stretch=0)
        self.saved_table.cellDoubleClicked.connect(lambda *_: self._open_selected())
        self.saved_table.itemSelectionChanged.connect(self._saved_selection_changed)
        layout.addWidget(self.saved_table, 1)
        actions = horizontal()
        self.saved_open = button("Открыть", primary=True)
        self.saved_open.clicked.connect(self._open_selected)
        actions.addWidget(self.saved_open)
        self.saved_history = button("История версий")
        self.saved_history.clicked.connect(self._open_history)
        actions.addWidget(self.saved_history)
        self.saved_link = button("Привязать к проходу")
        self.saved_link.clicked.connect(self._attach_to_run)
        actions.addWidget(self.saved_link)
        actions.addStretch(1)
        refresh = button("Обновить")
        refresh.clicked.connect(self._refresh_saved)
        actions.addWidget(refresh)
        layout.addLayout(actions)
        return page

    def _show_mode(self, mode: str) -> None:
        if self._busy:
            return
        self.mode_buttons[mode].setChecked(True)
        if mode == "saved":
            self.pages.setCurrentIndex(1)
            self._refresh_saved()
        else:
            self.pages.setCurrentIndex(0)
            if self.mode != mode:
                self.mode = mode
                self.form.set_mode(mode)
                self._changed()
        self._update_header()

    def _load(self, record: dict[str, Any]) -> None:
        """Открывает копию сценария без реакции на сигналы заполнения формы."""
        self._loading = True
        try:
            self.record = deepcopy(record)
            self.mode = self.record.get("mode") or "recommend"
            inputs = self.record.get("inputs") or {}
            settings = (inputs.get("fixed_settings") if self.mode == "recommend" else self.record.get("settings")) or {}
            source_label = f"Из журнала · проход {inputs.get('run_no') or '—'}" if inputs.get("sample_id") else None
            self.form.load(inputs, settings, self.mode, source_label=source_label)
            self.form.set_mode(self.mode)
            self.mode_buttons[self.mode].setChecked(True)
            self.pages.setCurrentIndex(0)
            self.result = deepcopy(self.record.get("result") or {})
            self._dirty = False
            self._stale = bool(self.result) and self.form.legacy_use_cleared
            self.result_panel.render({} if self._stale else self.result)
            self._save_token = None
            self.save_notice.clear()
            if self.form.legacy_use_cleared:
                self.save_notice.setText("Уточнение использования из записи недоступно для этого профиля.")
                if self._stale:
                    self.result_panel.status.setText("Пересчитайте режим с применимым профилем партии.")
        finally:
            self._loading = False
        self._update_header()

    def _update_header(self) -> None:
        source = self.record.get("inputs") or {}
        current = self.record.get("title") or source.get("lot")
        self.breadcrumb.setText(f"Сценарии  /  {current}" if current else "Сценарии")
        model = self.form.machine_model.currentData()
        machine = self.form.machine_id.text().strip()
        parts = [f"МИГ-{model}" if model else None,
                 f"Экземпляр {machine}" if machine else None,
                 f"Партия {source['lot']}" if source.get("lot") else None,
                 self.form.crop.currentData(), self.form.purpose.currentData(), self.form.use.currentData(),
                 f"Проход {source['run_no']}" if source.get("run_no") else None]
        self.context.setText("  ·  ".join(str(part) for part in parts if part))
        if self.mode == "predict":
            result_title = "Проверяемые уставки"
        elif not self._stale and (self.result.get("status") or "").startswith("За один проход"):
            result_title = "Ближайшие допустимые уставки"
        else:
            result_title = "Уставки для оператора"
        self.result_title.setText(result_title)
        if self._busy:
            status = "Выполняется расчёт"
        elif self._stale:
            status = "Требуется пересчёт"
        elif self.result:
            status = self.result.get("basis") or ""
        else:
            status = ""
        self.basis_badge.setText(status)
        self.basis_badge.setVisible(bool(status))
        self.save_button.setText("Сохранить вариант" if self.result and not self._stale else "Сохранить черновик")
        self.save_button.setEnabled(not self._busy and (not self.record.get("id") or self._dirty))

    def _changed(self) -> None:
        """Помечает правку и скрывает прогноз, рассчитанный по прежним условиям."""
        if self._loading:
            return
        self._save_token = None
        self._dirty = True
        self._stale = bool(self.result)
        if self._stale:
            self.result_panel.clear()
            self.result_panel.status.setText("Требуется пересчёт после изменения условий.")
        self.save_notice.clear()
        self._update_header()

    def _set_busy(self, busy: bool) -> None:
        """Блокирует правку и переключение сценария на время расчёта."""
        self._busy = busy
        enabled = not busy
        self.form.setEnabled(enabled)
        self.calculate_button.setEnabled(enabled)
        self.save_button.setEnabled(enabled)
        self.new_button.setEnabled(enabled)
        self.comparison_button.setEnabled(enabled)
        for tab in self.mode_buttons.values():
            tab.setEnabled(enabled)
        self._update_header()

    def _calculate(self) -> None:
        if self._busy:
            return
        try:
            inputs, settings = self.form.values(self.mode)
            missing = [
                title for key, title in (
                    ("machine_model", "модель"), ("crop", "культуру"),
                    ("moisture_in", "входную влажность"), ("target", "влажность на выходе"),
                    ("tolerance", "допуск цели"),
                ) if inputs.get(key) is None
            ]
            if missing:
                raise ValueError(f"Укажите {', '.join(missing)}.")
            if self.mode == "predict" and not {"speed_pct", "air_temp"} <= settings.keys():
                raise ValueError("Для проверки укажите скорость транспортёра и температуру агента.")
            _check_reference(inputs, self.record.get("run_id"))
        except ValueError as error:
            self._message("Проверьте условия", str(error))
            return
        self.save_notice.clear()
        self._set_busy(True)
        calculation = _Calculation(self.mode, inputs, settings)
        self._calculation = calculation
        # Сигналы ставят обработчики в очередь интерфейса, где можно менять виджеты.
        calculation.signals.succeeded.connect(self._calculation_succeeded, Qt.ConnectionType.QueuedConnection)
        calculation.signals.failed.connect(self._calculation_failed, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(calculation)

    def _calculation_succeeded(self, result: dict[str, Any]) -> None:
        self._calculation = None
        self.result = result
        self.result_panel.render(result)
        self._save_token = None
        self._dirty = True
        self._stale = False
        self._set_busy(False)

    def _calculation_failed(self, error: str) -> None:
        self._calculation = None
        self._set_busy(False)
        self._message("Расчёт не выполнен", error)

    def _allow_replacement(self) -> bool:
        if not self._dirty:
            return True
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self, "Несохранённые изменения",
            "Открыть другую карточку без сохранения текущих изменений?",
            buttons.Yes | buttons.Cancel, buttons.Cancel,
        )
        return answer == buttons.Yes

    def _new(self) -> None:
        if self._allow_replacement():
            self._load({})

    def _save(self) -> None:
        """Сохраняет актуальный вариант или черновик с пустым результатом."""
        try:
            inputs, settings = self.form.values(self.mode)
            if not inputs.get("machine_model"):
                raise ValueError("Выберите модель сушилки.")
            self._check_run_identity(inputs)
            _check_reference(inputs, self.record.get("run_id"))
        except ValueError as error:
            self._message("Проверьте сценарий", str(error))
            return
        previous = self.record
        name = previous.get("title")
        if not name:
            name, ok = self._get_title(inputs)
            if not ok:
                return
            previous["title"] = name
        record = {
            "revision": previous.get("revision") or 0,
            "title": name,
            "run_id": previous.get("run_id"),
            "run_revision": previous.get("run_revision"),
            "mode": self.mode,
            "inputs": inputs,
            "settings": settings,
            "result": self.result if not self._stale else {},
        }
        if previous.get("id"):
            record["id"] = previous["id"]
        # При повторе после ошибки сохраняем ключ операции до правки данных.
        if self._save_token is None:
            self._save_token = str(uuid4())
        try:
            saved = self.repository.save_scenario(record, operation_id=self._save_token)
        except Exception as error:
            self.save_notice.setText("Не сохранено")
            self._message("Не удалось сохранить", str(error))
            return
        self._load(saved)
        self.save_notice.setText(f"Сохранено · редакция {saved.get('revision')}")

    def _check_run_identity(self, inputs: dict[str, Any]) -> None:
        if not self.record.get("run_id"):
            return
        previous = self.record.get("inputs") or {}
        for key in ("machine_model", "machine_id"):
            if str(previous.get(key) or "") != str(inputs.get(key) or ""):
                raise ValueError("Машина в журнале отличается. Создайте отдельный сценарий для другой сушилки.")

    def _get_title(self, inputs: dict[str, Any]) -> tuple[str, bool]:
        existing_lot = inputs.get("lot")
        model = f"МИГ-{inputs['machine_model']}"
        crop = inputs.get("crop") or ""
        default = " · ".join(str(value) for value in (existing_lot, model, crop) if value)
        dialog = QDialog(self)
        dialog.setWindowTitle("Сохранить сценарий")
        layout = QVBoxLayout(dialog)
        layout.addWidget(note("Название сценария"))
        field = QLineEdit(default)
        field.selectAll()
        layout.addWidget(field)
        actions = QDialogButtonBox()
        ok = actions.addButton("Сохранить", QDialogButtonBox.ButtonRole.AcceptRole)
        actions.addButton("Отмена", QDialogButtonBox.ButtonRole.RejectRole)
        actions.accepted.connect(dialog.accept)
        actions.rejected.connect(dialog.reject)
        field.textChanged.connect(lambda value: ok.setEnabled(bool(value.strip())))
        layout.addWidget(actions)
        dialog.resize(420, 160)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        return (field.text().strip(), True) if accepted else ("", False)

    def _pick_pass(
        self,
        title: str,
        *,
        require_sample: bool,
        compatible: dict[str, Any] | None = None,
        excluded_run: Any = None,
        before: datetime | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None] | None:
        runs = self.repository.list_input_runs()
        choices = []
        rows = []
        for run in runs:
            if excluded_run is not None and run.get("id") == excluded_run:
                continue
            if compatible:
                keys = ("machine_model", "machine_id") if compatible.get("machine_id") else ("machine_model",)
                if any(str(run.get(key) or "") != str(compatible.get(key) or "") for key in keys):
                    continue
            values = run.get("samples") or []
            samples = [
                sample for sample in values if sample.get("side") == "in" and sample.get("moisture") is not None
            ] if require_sample else [None]
            for sample in samples:
                if before is not None:
                    sample_time = _when(sample.get("time")) if sample else None
                    if sample_time is None or sample_time >= before:
                        continue
                choices.append((run, sample))
                rows.append([
                    str(run.get("lot") or "—"), f"МИГ-{run.get('machine_model') or '—'}",
                    str(run.get("machine_id") or "—"), str(run.get("run_no") or "—"),
                    display_date(sample.get("time")) if sample else str(run.get("date") or "—"),
                    text(sample.get("moisture")) if sample else "—",
                ])
        if not choices:
            self._message(title, "Подходящих записей в журнале пока нет.")
            return None
        selected = self._select_row(title, ["Партия", "Модель", "Экземпляр", "Проход", "Дата и время", "Вход, %"], rows)
        return choices[selected] if selected is not None else None

    def _import_from_journal(self) -> None:
        """Подставляет снимок входной пробы с идентификатором редакции прохода."""
        if not self._allow_replacement():
            return
        try:
            selected = self._pick_pass("Входная проба из журнала", require_sample=True)
            if selected is None:
                return
            run, sample = selected
            snapshot = self.repository.input_snapshot(
                run["id"], revision=run.get("revision"), sample_id=(sample or {}).get("id"),
            )
        except Exception as error:
            self._message("Не удалось открыть журнал", str(error))
            return
        snapshot.setdefault("measured_at", (sample or {}).get("time") or snapshot.get("cutoff"))
        snapshot.setdefault("source", (sample or {}).get("source") or "Журнал измерений")
        start = _run_start(run)
        if start is not None:
            snapshot["run_started_at"] = start.isoformat()
        self._load({
            "run_id": run["id"],
            "run_revision": snapshot.get("run_revision") or run.get("revision"),
            "inputs": snapshot,
        })
        self._dirty = True

    def _use_reference(self) -> None:
        """Выбирает более ранний проход того же экземпляра сушилки для опоры."""
        compatible = {"machine_model": self.form.machine_model.currentData(),
                      "machine_id": self.form.machine_id.text().strip()}
        if not all(compatible.values()):
            self._message("Опорный проход", "Укажите модель и номер экземпляра, чтобы найти его опорные проходы.")
            return
        try:
            inputs, _ = self.form.values(self.mode)
            current_cutoff = _planning_time(inputs)
            if current_cutoff is None:
                raise ValueError("Укажите время входной пробы текущего прохода.")
            chosen = self._pick_pass(
                "Опорный проход той же сушилки",
                require_sample=True,
                compatible=compatible,
                excluded_run=self.record.get("run_id"),
                before=current_cutoff,
            )
            if chosen is None:
                return
            run, sample = chosen
            reference = self.repository.reference_snapshot(run["id"], sample_id=(sample or {}).get("id"))
            _check_reference(dict(inputs, reference=reference), self.record.get("run_id"))
        except Exception as error:
            self._message("Опорный проход недоступен", str(error))
            return
        self.form.set_reference(reference, f"Опорная партия {run.get('lot')}, проход {run.get('run_no')}")

    def _show_limits(self) -> None:
        try:
            inputs, _ = self.form.values(self.mode)
            if not inputs.get("crop"):
                raise ValueError("Выберите культуру.")
            limits = engine.resolve_limits(inputs)
        except (ValueError, ArithmeticError, RuntimeError) as error:
            self._message("Ограничения культуры и машины", str(error))
            return
        rows = [
            [str(rule.get("label") or "—"), str(rule.get("value") or "—"), str(rule.get("source") or "—")]
            for rule in limits.get("rules") or []
        ]
        model = inputs.get("machine_model")
        source = f" · МИГ-{model}" if model else ""
        notes = [f"{inputs['crop']}{source}"]
        passport = catalog.MODELS.get(model)
        if passport is not None:
            notes.append(f"Паспорт машины · {passport.source}")
            if passport.power_kw is not None:
                rows.append(["Мощность по паспорту", text(passport.power_kw, " кВт"), passport.source])
            if passport.max_speed_mh is not None:
                rows.append(["Скорость по паспорту при 100 %", text(passport.max_speed_mh, " м/ч"), passport.source])
            if passport.counter and passport.counter.max_speed_mh != passport.max_speed_mh:
                rows.append(["Скорость по таблице счётчика при 100 %", text(passport.counter.max_speed_mh, " м/ч"), catalog.COUNTER_SOURCE])
            if inputs.get("max_speed_mh") is not None:
                rows.append(["Активная скорость при 100 %", text(inputs["max_speed_mh"], " м/ч"), "Настройки экземпляра"])
        notes.extend(str(value) for value in limits.get("notes") or [] if value)
        self._details_table("Ограничения культуры и машины", ["Параметр", "Значение", "Источник"], rows, "\n".join(notes))

    def _show_catalog(self) -> None:
        rows = [["Модель", f"МИГ-{model}"] for model in catalog.MODELS]
        rows.extend(["Культура", crop] for crop in catalog.CROPS)
        rows.extend(["Назначение", purpose] for purpose in catalog.PURPOSES)
        rows.extend(["Использование", use] for use in catalog.USES if use)
        self._details_table("Справочники МИГ", ["Группа", "Наименование"], rows)

    def _refresh_saved(self) -> None:
        try:
            self._records = self.repository.list_scenarios()
        except Exception as error:
            self._records = []
            self.saved_note.setText(f"Не удалось прочитать сценарии. {error}")
        else:
            self.saved_note.setText(f"Вариантов в базе: {len(self._records)}" if self._records else "Сохранённых сценариев пока нет.")
        rows = []
        for record in self._records:
            inputs = record.get("inputs") or {}
            result = record.get("result") or {}
            rows.append([
                str(record.get("title") or "—"), str(record.get("revision") or "—"),
                str(inputs.get("lot") or "—"), text(inputs.get("machine_model")),
                _MODE_TEXT.get(record.get("mode"), "—"), text(result.get("moisture_out"), precision=2),
                display_date(record.get("created_at") or record.get("saved_at")),
            ])
        fill_table(self.saved_table, rows)
        self._saved_selection_changed()

    def _selected_record(self) -> dict[str, Any] | None:
        row = self.saved_table.currentRow()
        if 0 <= row < len(self._records) and self.saved_table.selectedItems():
            return self._records[row]
        return None

    def _saved_selection_changed(self) -> None:
        selected = self._selected_record()
        self.saved_open.setEnabled(selected is not None)
        self.saved_history.setEnabled(selected is not None)
        self.saved_link.setEnabled(selected is not None and not selected.get("run_id"))

    def _open_selected(self) -> None:
        selected = self._selected_record()
        if selected and self._allow_replacement():
            self._open_version(selected["id"], selected.get("revision"))

    def _open_version(self, scenario_id: Any, revision: int | None = None) -> None:
        try:
            record = self.repository.get_scenario(scenario_id, revision=revision)
            if not record:
                raise ValueError("Версия сценария отсутствует в базе.")
        except Exception as error:
            self._message("Не удалось открыть сценарий", str(error))
            return
        self._load(record)

    def _open_history(self) -> None:
        selected = self._selected_record()
        if not selected:
            return
        try:
            revisions = self.repository.scenario_history(selected["id"])
        except Exception as error:
            self._message("Не удалось открыть историю", str(error))
            return
        rows = []
        for item in revisions:
            inputs = item.get("inputs") or {}
            result = item.get("result") or {}
            rows.append([
                str(item.get("revision")), text(inputs.get("target"), " %"), text(result.get("moisture_out"), " %", 2),
                str(result.get("status") or "Черновик"), display_date(item.get("created_at") or item.get("saved_at")),
            ])
        index = self._select_row(
            f"История · {selected['title']}",
            ["Редакция", "Цель", "Прогноз", "Результат", "Сохранена"],
            rows,
        )
        if index is not None and self._allow_replacement():
            self._open_version(selected["id"], revisions[index]["revision"])

    def _attach_to_run(self) -> None:
        """Сохраняет новую редакцию сценария со ссылкой на выбранный проход."""
        selected = self._selected_record()
        if not selected or selected.get("run_id"):
            return
        try:
            inputs = selected.get("inputs") or {}
            picked = self._pick_pass("Привязать к проходу", require_sample=False, compatible=inputs)
            if picked is None:
                return
            run, _ = picked
            start = _run_start(run)
            if inputs.get("reference") and start is None:
                raise ValueError("В выбранном проходе требуется время входной пробы для сопоставления с опорой.")
            _check_reference(inputs, run["id"], start)
            updated = {**selected, "run_id": run["id"], "run_revision": run.get("revision")}
            self.repository.save_scenario(updated, operation_id=str(uuid4()))
        except Exception as error:
            self._message("Привязка не сохранена", str(error))
            return
        self._refresh_saved()

    def _open_comparison(self) -> None:
        active = self._selected_record() if self.pages.currentIndex() == 1 else self.record
        try:
            from .comparison import ComparisonDialog

            ComparisonDialog(self.repository, run_id=(active or {}).get("run_id"), parent=self).exec()
        except Exception as error:
            self._message("Не удалось открыть сравнение", str(error))

    def _select_row(self, title: str, headers: list[str], rows: list[list[str]]) -> int | None:
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(740, 410)
        layout = QVBoxLayout(dialog)
        label = note(title)
        layout.addWidget(label)
        view = table(headers, stretch=0)
        fill_table(view, rows)
        layout.addWidget(view)
        actions = QDialogButtonBox()
        accept = actions.addButton("Выбрать", QDialogButtonBox.ButtonRole.AcceptRole)
        actions.addButton("Отмена", QDialogButtonBox.ButtonRole.RejectRole)
        actions.accepted.connect(dialog.accept)
        actions.rejected.connect(dialog.reject)
        view.cellDoubleClicked.connect(lambda *_: dialog.accept())
        view.itemSelectionChanged.connect(lambda: accept.setEnabled(bool(view.selectedItems())))
        accept.setEnabled(bool(rows))
        if rows:
            view.selectRow(0)
        layout.addWidget(actions)
        if dialog.exec() == QDialog.DialogCode.Accepted and view.selectedItems():
            return view.currentRow()
        return None

    def _details_table(self, title: str, headers: list[str], rows: list[list[str]], details: str = "") -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(760, 420)
        layout = QVBoxLayout(dialog)
        if details:
            layout.addWidget(note(details))
        if rows:
            view = table(headers, stretch=len(headers) - 1)
            fill_table(view, rows)
            for column in range(len(headers)):
                for row in range(len(rows)):
                    view.item(row, column).setToolTip(rows[row][column])
            layout.addWidget(view)
        close = button("Закрыть")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()

    def _message(self, title: str, description: str) -> None:
        dialog = QMessageBox(self)
        dialog.setWindowTitle(title)
        dialog.setIcon(QMessageBox.Icon.Information)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(title)
        dialog.setInformativeText(description)
        dialog.addButton("Закрыть", QMessageBox.ButtonRole.AcceptRole)
        dialog.exec()
