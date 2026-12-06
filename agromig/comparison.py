"""Диалог сравнения для журнала и расчёта режимов.

Диалог связывает выбранные редакции, две пробы и сохранённый сценарий.
verification строит сравнение, репозиторий хранит результат для сводки.
"""

from __future__ import annotations

from collections.abc import Iterable
from statistics import mean
from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import verification
from .advisor_widgets import (
    ADVISOR_STYLE,
    add_choice,
    add_field,
    button,
    card,
    display_date,
    field_grid,
    fill_table,
    font,
    heading,
    horizontal,
    note,
    scroll_area,
    table,
    text,
)
from .comparison_widgets import ComparisonDetails, signed
from .repository import RepositoryError, timestamp


_STYLE = ADVISOR_STYLE + """
QDialog#advisor { background: #F2F1EB; color: #1B332F; }
QWidget#advisor QTabWidget::pane { border: 0; border-top: 1px solid #D5DDD4; }
QWidget#advisor QTabBar::tab { background: transparent; color: #536B63; padding: 8px 13px; }
QWidget#advisor QTabBar::tab:selected { border-bottom: 3px solid #116657; color: #116657; font-weight: 650; }
QWidget#advisor QCheckBox { color: #1B332F; spacing: 7px; }
QWidget#advisor QLabel[emphasis="true"] { color: #116657; font-size: 15px; font-weight: 700; }
"""

_ARCHIVE_HEADERS = ["Партия / проход", "Модель", "Культура", "Сценарий / редакция", "Ошибка, п. п.", "Статус", "Сохранено"]
_SUMMARY_HEADERS = ["Культура / назначение / модель", "Пар проб", "Сопоставимо", "Сред. |ошибка|, п. п.",
                    "Смещение, п. п.", "Интервалы пересеклись", "В допуске", "Исключено"]


def _filled(combo: QComboBox, choices: Iterable[tuple[str, Any]], selected: Any = None) -> None:
    """Обновляет список без сигналов, пока связанные поля ещё заполняются."""
    with QSignalBlocker(combo):
        add_choice(combo, choices, selected=selected)


def _selector() -> QComboBox:
    widget = QComboBox()
    widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    widget.setMinimumContentsLength(11)
    return widget


def _time(value: Any):
    try:
        return timestamp(value)
    except RepositoryError:
        return None


def _run_label(run: dict[str, Any]) -> str:
    return " · ".join(str(item) for item in (
        run.get("lot") or "Без номера партии", f"проход {run.get('run_no') or '—'}",
        f"МИГ-{run.get('machine_model') or '—'}", run.get("machine_id"), run.get("date"),
    ) if item)


def _sample_label(sample: dict[str, Any]) -> str:
    label = f"{display_date(sample.get('time'))}  ·  {text(sample.get('moisture'), ' %', 2)}"
    if sample.get("source"):
        label += f"  ·  {sample['source']}"
    return label


def _unique_pairs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Оставляет первую запись каждой пары проб в порядке выдачи архива."""
    unique = {}
    for row in rows:
        key = (row.get("run_id"), row.get("inlet_id"), row.get("outlet_id"),
               row.get("machine_model"), row.get("machine_id"))
        unique.setdefault(key, row)
    return list(unique.values())


def _share(count: int, total: int) -> str:
    return f"{count}/{total} · {text(count / total * 100, ' %', 0)}" if total else "—"


def _summary(rows: list[dict[str, Any]]) -> list[list[str]]:
    """Сводит сохранённые проверки по культуре, назначению и модели сушилки."""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in _unique_pairs(rows):
        group = (row.get("crop") or "Культура не указана", row.get("purpose") or "Назначение не указано",
                 row.get("machine_model") or "—")
        groups.setdefault(group, []).append(row)
    result = []
    for (crop, purpose, model), group in sorted(groups.items()):
        comparable = [row for row in group if row.get("comparable") and row.get("signed_error") is not None]
        # Общий счётчик включает исключённые пары, а показатели точности берут сопоставимые.
        errors = [row["signed_error"] for row in comparable]
        gaps = [row["interval_gap"] for row in comparable if row.get("interval_gap") is not None]
        hits = [row["target_hit"] for row in comparable if row.get("target_hit") is not None]
        result.append([
            f"{crop} · {purpose} · МИГ-{model}", str(len(group)), str(len(comparable)),
            text(mean(abs(value) for value in errors), precision=2) if errors else "—",
            signed(mean(errors), "") if errors else "—",
            _share(sum(gap == 0 for gap in gaps), len(gaps)),
            _share(sum(hits), len(hits)), str(len(group) - len(comparable)),
        ])
    return result


class ComparisonDialog(QDialog):
    """Показывает факт, выполняет сравнение и открывает сохранённые проверки."""
    def __init__(self, repo: Any, run_id: str | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.repo = repo
        self.run_id = run_id
        self._run: dict[str, Any] = {}
        self._run_rows: list[dict[str, Any]] = []
        self._run_versions: list[dict[str, Any]] = []
        self._scenario_versions: list[dict[str, Any]] = []
        self._inlets: dict[str, dict[str, Any]] = {}
        self._outlets: dict[str, dict[str, Any]] = {}
        self._result: dict[str, Any] = {}
        self._archive: list[dict[str, Any]] = []
        self.setWindowTitle("МИГ · Сравнение с измерениями")
        self.setObjectName("advisor")
        self.setFont(font())
        self.setStyleSheet(_STYLE)
        self.resize(1190, 875)
        self.setMinimumSize(820, 570)
        self._build()
        self._refresh_runs()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(21, 17, 21, 15)
        layout.setSpacing(9)
        layout.addWidget(heading("Сравнение с измерениями", "headline"))
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_run_page(), "По проходу")
        self.tabs.addTab(self._build_archive(), "Сохранённые сравнения")
        self.tabs.addTab(self._build_summary(), "Сводка точности")
        self.tabs.currentChanged.connect(self._tab_changed)
        layout.addWidget(self.tabs, 1)
        row = horizontal()
        row.addStretch(1)
        close = button("Закрыть")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        layout.addLayout(row)

    def _build_run_page(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(0, 9, 0, 0)
        layout.setSpacing(13)
        form_card, form = card("Проход и пробы")
        grid = field_grid()
        self.run_selector = _selector()
        self.revision_selector = _selector()
        self.scenario_selector = _selector()
        self.inlet_selector = _selector()
        self.outlet_selector = _selector()
        for row, (title, widget) in enumerate((
            ("Проход в журнале", self.run_selector), ("Редакция журнала", self.revision_selector),
            ("Версия сценария", self.scenario_selector), ("Проба на входе", self.inlet_selector),
            ("Проба после охлаждения", self.outlet_selector),
        )):
            add_field(grid, row, 0, title, widget, 2)
        form.addLayout(grid)
        self.run_selector.currentIndexChanged.connect(self._run_changed)
        self.revision_selector.currentIndexChanged.connect(self._revision_changed)
        self.scenario_selector.currentIndexChanged.connect(lambda: self._update_preview())
        self.inlet_selector.currentIndexChanged.connect(self._pair_changed)
        self.outlet_selector.currentIndexChanged.connect(self._pair_changed)
        self.same_portion = QCheckBox("Подтверждаю соответствие проб")
        self.same_portion.setToolTip("Выходная проба отобрана из той же порции зерна, что и входная.")
        self.same_portion.toggled.connect(lambda: self._update_preview())
        form.addWidget(self.same_portion)
        form.addWidget(note("Отметьте, если выходная проба взята из той же порции, что и входная. Учитывайте время прохождения сушилки и смену партии."))
        actions = horizontal()
        self.calculate_button = button("Сравнить", primary=True)
        self.calculate_button.clicked.connect(self._compare)
        actions.addWidget(self.calculate_button)
        self.save_button = button("Сохранить")
        self.save_button.clicked.connect(self._save)
        actions.addWidget(self.save_button)
        form.addLayout(actions)
        self.run_message = note(warning=True)
        form.addWidget(self.run_message)
        refresh = button("Обновить журнал")
        refresh.clicked.connect(self._refresh_runs)
        form.addWidget(refresh)
        layout.addWidget(form_card, 4, Qt.AlignmentFlag.AlignTop)

        area, body = scroll_area()
        results = QVBoxLayout(body)
        results.setContentsMargins(0, 0, 1, 0)
        self.details = ComparisonDetails()
        results.addWidget(self.details)
        layout.addWidget(area, 7)
        return page

    def _build_archive(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 9, 0, 0)
        self.archive_status = note()
        layout.addWidget(self.archive_status)
        self.archive_table = table(_ARCHIVE_HEADERS, stretch=3)
        self.archive_table.cellDoubleClicked.connect(lambda *_: self._open_archive())
        self.archive_table.itemSelectionChanged.connect(
            lambda: self.open_saved.setEnabled(bool(self.archive_table.selectedItems())),
        )
        layout.addWidget(self.archive_table, 1)
        actions = horizontal()
        self.open_saved = button("Открыть сравнение", primary=True)
        self.open_saved.setEnabled(False)
        self.open_saved.clicked.connect(self._open_archive)
        actions.addWidget(self.open_saved)
        refresh = button("Обновить")
        refresh.clicked.connect(self._refresh_archive)
        actions.addWidget(refresh)
        actions.addStretch(1)
        layout.addLayout(actions)
        return page

    def _build_summary(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 9, 0, 0)
        self.summary_status = note("Для каждой пары проб берётся последняя проверка. Группы разделены по времени сохранения сценария.")
        layout.addWidget(self.summary_status)
        row = field_grid()
        self.summary_selectors = {}
        for column, (key, name) in enumerate((("machine_model", "Модель"), ("crop", "Культура"), ("purpose", "Назначение"))):
            widget = _selector()
            widget.currentIndexChanged.connect(self._populate_summary)
            self.summary_selectors[key] = widget
            add_field(row, 0, column, name, widget)
            row.setColumnStretch(column, 1)
        layout.addLayout(row)
        self.summary_tables = {}
        for retrospective, title in (
            (False, "Сценарий сохранён до выходной пробы"),
            (True, "Архивная проверка"),
        ):
            layout.addWidget(heading(title))
            widget = table(_SUMMARY_HEADERS, stretch=0)
            layout.addWidget(widget, 1)
            self.summary_tables[retrospective] = widget
        return page

    def _refresh_runs(self) -> None:
        current = self.run_selector.currentData() or self.run_id
        self.run_message.clear()
        try:
            self._run_rows = self.repo.list_runs()
        except RepositoryError as error:
            self._run_rows = []
            self.run_message.setText(str(error))
        _filled(self.run_selector, [(_run_label(run), run["id"]) for run in self._run_rows], current)
        self._run_changed()

    def _run_changed(self) -> None:
        """Загружает редакции прохода и связанные версии сценариев."""
        current = self.run_selector.currentData()
        self._run_versions = []
        self._scenario_versions = []
        if current:
            self.run_message.clear()
            try:
                self._run_versions = self.repo.run_history(current)
            except RepositoryError as error:
                self.run_message.setText(str(error))
            if self._run_versions:
                try:
                    self._scenario_versions = self._find_scenarios(current)
                except RepositoryError as error:
                    self.run_message.setText(f"Сценарии недоступны. {error}")
        revisions = [
            (f"Редакция {row['revision']}  ·  {display_date(row.get('saved_at'))}", row["revision"])
            for row in self._run_versions
        ]
        _filled(self.revision_selector, revisions)
        scenarios = [("Просмотр факта", None)]
        scenarios.extend(
            (f"{row.get('title') or 'Сценарий'}  ·  ред. {row['revision']}  ·  {display_date(row.get('saved_at'))}", index)
            for index, row in enumerate(self._scenario_versions)
        )
        _filled(self.scenario_selector, scenarios, 0 if self._scenario_versions else None)
        self._revision_changed()

    def _find_scenarios(self, run_id: str) -> list[dict[str, Any]]:
        fetch_revisions = getattr(self.repo, "list_scenario_revisions", None)
        if fetch_revisions is not None:
            rows = fetch_revisions(run_id)
        else:
            rows = [
                version for scenario in self.repo.list_scenarios()
                for version in self.repo.scenario_history(scenario["id"])
                if version.get("run_id") == run_id
            ]
        return sorted(rows, key=lambda version: str(version.get("saved_at") or ""), reverse=True)

    def _revision_changed(self) -> None:
        """Собирает входные и выходные пробы выбранной редакции."""
        chosen = self.revision_selector.currentData()
        self._run = next((row for row in self._run_versions if row["revision"] == chosen), {})
        self._inlets = {s["id"]: s for s in self._run.get("samples", []) if s.get("side") == "in"}
        self._outlets = {s["id"]: s for s in self._run.get("samples", []) if s.get("side") == "out"}
        for selector, samples, label in (
            (self.inlet_selector, self._inlets, "Входная проба отсутствует"),
            (self.outlet_selector, self._outlets, "Выходная проба отсутствует"),
        ):
            entries = [(_sample_label(sample), identity) for identity, sample in samples.items()]
            if not entries:
                entries.append((label, None))
            first_measured = next((sample["id"] for sample in samples.values() if sample.get("moisture") is not None), None)
            _filled(selector, entries, first_measured)
        self._pair_changed()

    def _pair_changed(self) -> None:
        """Сбрасывает подтверждение оператора при выборе другой пары."""
        with QSignalBlocker(self.same_portion):
            self.same_portion.setChecked(False)
        self._update_preview()

    def _current(self):
        selected = self.scenario_selector.currentData()
        scenario = self._scenario_versions[selected] if selected is not None else None
        inlet = self._inlets.get(self.inlet_selector.currentData()) or {}
        outlet = self._outlets.get(self.outlet_selector.currentData()) or {}
        return self._run, scenario, inlet, outlet

    def _preview(self, run, scenario, inlet, outlet) -> dict[str, Any]:
        scenario = scenario or {}
        planned = scenario.get("inputs") or {}
        prediction = scenario.get("result") or {}
        elapsed_start, elapsed_end = _time(inlet.get("time")), _time(outlet.get("time"))
        saved = _time(scenario.get("saved_at"))
        preview = {
            "lot": run.get("lot"), "run_no": run.get("run_no"), "machine_id": run.get("machine_id"),
            "inlet_time": inlet.get("time"), "outlet_time": outlet.get("time"), "inlet_measured": inlet.get("moisture"),
            "measured": outlet.get("moisture"), "measured_temp": outlet.get("grain_temp"),
            "meter_error_out": outlet.get("meter_error"),
            "scenario_saved_at": scenario.get("saved_at"), "scenario_title": scenario.get("title"),
            "retrospective": saved >= elapsed_end if saved and elapsed_end else None,
            "target": planned.get("target"), "tolerance": planned.get("tolerance"),
            "scenario_prediction": {"moisture_out": prediction.get("moisture_out")},
            "recommended": prediction.get("settings") or {},
        }
        if elapsed_start and elapsed_end and elapsed_end > elapsed_start:
            preview["sample_delta_min"] = (elapsed_end - elapsed_start).total_seconds() / 60
        return preview

    def _update_preview(self) -> None:
        """Показывает имеющиеся данные и сбрасывает расчёт прежнего выбора."""
        self._result = {}
        self.save_button.setEnabled(False)
        run, scenario, inlet, outlet = self._current()
        preview = self._preview(run, scenario, inlet, outlet)
        complete = inlet.get("moisture") is not None and outlet.get("moisture") is not None
        self.same_portion.setEnabled(complete)
        usable_scenario = bool(scenario and scenario.get("result"))
        self.calculate_button.setEnabled(complete and usable_scenario)
        if not run:
            preview["pending"] = "Выберите проход в журнале"
        elif not complete:
            preview["pending"] = "Для сравнения нужны два измерения влажности"
        elif not usable_scenario:
            preview["pending"] = "Просмотр фактических измерений"
            if scenario:
                preview["reasons"] = ["Выбранная редакция сценария сохранена как черновик."]
            else:
                preview["reasons"] = ["Выберите связанный сценарий, чтобы проверить прогноз модели."]
        else:
            preview["pending"] = "Готово к сравнению"
        if run and inlet and outlet:
            try:
                preview["actual"], preview["elapsed_min"] = verification._actual_settings(run, inlet, outlet)
            except (RepositoryError, KeyError) as error:
                preview.setdefault("reasons", []).append(str(error))
        self.details.render(preview)

    def _compare(self) -> None:
        """Сравнивает выбранную пару и готовит результат к отдельному сохранению."""
        self.run_message.clear()
        run, scenario, inlet, outlet = self._current()
        if not scenario:
            return
        self.save_button.setEnabled(False)
        try:
            result = verification.compare(
                self.repo, run, scenario, inlet["id"], outlet["id"], same_portion=self.same_portion.isChecked(),
            )
        except (RepositoryError, ValueError, ArithmeticError) as error:
            self._result = {}
            self.run_message.setText(str(error))
            return
        self._result = {**self._preview(run, scenario, inlet, outlet), **result}
        self._result["meter_error_out_assumed"] = outlet.get("meter_error") is None
        self.details.render(self._result)
        self.save_button.setEnabled(True)

    def _save(self) -> None:
        if not self._result:
            return
        try:
            self.repo.save_comparison(self._result)
        except RepositoryError as error:
            self.run_message.setText(str(error))
            return
        self.run_message.setText("Сравнение сохранено.")
        self.save_button.setEnabled(False)

    def _tab_changed(self, tab: int) -> None:
        if tab > 0:
            self._refresh_archive()

    def _refresh_archive(self) -> None:
        try:
            self._archive = self.repo.list_comparisons()
        except RepositoryError as error:
            self._archive = []
            self.archive_status.setText(str(error))
            self.summary_status.setText(str(error))
        else:
            self.archive_status.setText(f"Сохранено сравнений: {len(self._archive)}" if self._archive else "Сохранённых сравнений пока нет.")
            self.summary_status.setText(
                "В каждой группе берётся последняя проверка пары проб. Исключённые сравнения остаются в общем числе пар."
                if self._archive else "Сохранённых сравнений пока нет.",
            )
        rows = []
        for row in self._archive:
            lot = row.get("lot") or str(row.get("run_id") or "")[:8] or "—"
            if row.get("run_no"):
                lot += f" · {row['run_no']}"
            scenario = row.get("scenario_title") or str(row.get("scenario_id") or "")[:8] or "—"
            status = "Сопоставимо" if row.get("comparable") else "Исключено"
            status += " · архив" if row.get("retrospective") else " · до пробы"
            rows.append([
                lot, f"МИГ-{row.get('machine_model') or '—'}", row.get("crop") or "—",
                f"{scenario} · ред. {row.get('scenario_revision') or '—'}",
                signed(row.get("signed_error"), ""), status, display_date(row.get("saved_at")),
            ])
        fill_table(self.archive_table, rows)
        for key, selector in self.summary_selectors.items():
            opts = sorted({str(row[key]) for row in self._archive if row.get(key)})
            choices = [("Все", None)] + [(value, value) for value in opts]
            _filled(selector, choices, selector.currentData())
        self._populate_summary()

    def _open_archive(self) -> None:
        row = self.archive_table.currentRow()
        if not self.archive_table.selectedItems() or not 0 <= row < len(self._archive):
            return
        result = self._archive[row]
        dialog = QDialog(self)
        dialog.setObjectName("advisor")
        dialog.setWindowTitle("Сохранённое сравнение")
        dialog.resize(780, 790)
        layout = QVBoxLayout(dialog)
        layout.addWidget(heading(result.get("scenario_title") or "Сохранённое сравнение"))
        layout.addWidget(note(
            f"Редакция прохода {result.get('run_revision') or '—'}  ·  "
            f"Редакция сценария {result.get('scenario_revision') or '—'}  ·  "
            f"Сохранено {display_date(result.get('saved_at'))}",
        ))
        area, body = scroll_area()
        results = QVBoxLayout(body)
        results.setContentsMargins(0, 0, 0, 0)
        details = ComparisonDetails()
        details.render(result)
        results.addWidget(details)
        layout.addWidget(area, 1)
        close = button("Закрыть")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()

    def _populate_summary(self) -> None:
        filters = {key: widget.currentData() for key, widget in self.summary_selectors.items()}
        relevant = [
            row for row in self._archive
            if all(selected is None or row.get(key) == selected for key, selected in filters.items())
        ]
        # Для архива и расчётов до выходной пробы строятся отдельные таблицы.
        for retrospective, view in self.summary_tables.items():
            subset = [row for row in relevant if bool(row.get("retrospective", True)) is retrospective]
            fill_table(view, _summary(subset))
