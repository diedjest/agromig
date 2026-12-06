"""Сопоставление ручных проб с неизменяемой версией рекомендации."""
from __future__ import annotations

from . import engine
from .repository import RepositoryError, timestamp


CONTROLS = ("speed_pct", "air_temp", "fan_pct", "cooling_pct", "layer_mm", "recirculation")
INPUT_PARAMETERS = ("machine_model", "machine_id", "crop", "variant", "purpose", "use", "density",
                    "moisture_in", "meter_error", "grain_temp", "ambient_temp", "ambient_rh", "layer_mm")


def _sample(run, side, chosen=None):
    rows = [s for s in run["samples"] if s["side"] == side and s.get("moisture") is not None
            and (chosen is None or s["id"] == chosen)]
    if len(rows) != 1:
        raise RepositoryError("Выберите отдельную пробу на входе и пробу после охлаждения.")
    return rows[0]


def _actual_settings(run, inlet, outlet):
    """Находит единый фактический режим на всём отрезке между пробами.

    Границы берутся из времени отбора. Пересечения, пропуски и переходные
    режимы мешают привязать пару к установившемуся прогнозу.
    """
    start, end = timestamp(inlet.get("time")), timestamp(outlet.get("time"))
    if start is None or end is None or end <= start:
        raise RepositoryError("Для привязки нужны времена обеих проб, выходная проба должна быть позже входной.")
    intervals = []
    for row in run["intervals"]:
        a, b = timestamp(row.get("start")), timestamp(row.get("end"))
        if a is None:
            raise RepositoryError("В журнале есть уставки без времени начала. Уточните их привязку.")
        intervals.append((a, b, row))
    intervals.sort(key=lambda x: x[0])
    matched = []
    for i, (a, b, row) in enumerate(intervals):
        next_start = intervals[i + 1][0] if i + 1 < len(intervals) else None
        # При открытом конце действуют предыдущие уставки до следующей записи.
        until = b or next_start
        if a >= end or (until is not None and until <= start):
            continue
        if (row.get("phase") not in (None, "steady", "norm") or row.get("stopped")
                or row.get("speed_pct") == 0):
            raise RepositoryError("Между пробами зарегистрированы пуск, остановка или переходный режим.")
        matched.append((max(a, start), min(until or end, end), row))
    if not matched or matched[0][0] != start or matched[-1][1] != end:
        raise RepositoryError("Записанные интервалы уставок не покрывают путь от входной до выходной пробы.")
    previous_end = start
    settings = None
    for a, b, row in matched:
        if a != previous_end:
            raise RepositoryError("Между пробами обнаружен пропуск или наложение интервалов режима.")
        previous_end = b
        values = {k: row[k] for k in (*CONTROLS, "grain_limit", "hot1_hz", "hot2_hz", "cool1_hz",
                                      "cool2_hz", "hot_damper_pct") if row.get(k) is not None}
        if values.get("layer_mm") is None and run.get("layer_mm") is not None:
            values["layer_mm"] = run["layer_mm"]
        if settings is not None and values != settings:
            raise RepositoryError("Уставки менялись во время прохождения порции. Выберите пару устойчивого режима.")
        settings = values
    return settings, (end - start).total_seconds() / 60


def _simulated(run, inlet, outlet):
    return any(str(obj.get("source") or "").strip().casefold() == "имитация"
               for obj in (run, inlet, outlet, *run.get("intervals", ())))


def _measured_conditions(readings, inlet, outlet):
    """Усредняет показания агента и давления за установившийся проход."""
    start, end = timestamp(inlet["time"]), timestamp(outlet["time"])
    temperatures, pressures = {}, []
    for row in readings:
        when = timestamp(row.get("time"))
        if when is None or not start <= when <= end or row.get("value") is None:
            continue
        channel, unit = row.get("channel"), row.get("unit")
        if channel in ("air_left", "air_right", "air_avg") and unit == "°C":
            temperatures.setdefault((when, row.get("reading_group")), {})[channel] = row["value"]
        if channel == "pressure" and unit in ("кПа", "Па"):
            pressures.append(row["value"] / (1000 if unit == "Па" else 1))
    values = []
    for channels in temperatures.values():
        # Для пары датчиков сначала получаем одно среднее, чтобы такая запись
        # имела одинаковый вес с одиночным средним, снятым с панели.
        if "air_left" in channels and "air_right" in channels:
            values.append((channels["air_left"] + channels["air_right"]) / 2)
        elif "air_avg" in channels:
            values.append(channels["air_avg"])
    measured = {}
    if values:
        measured["air_temp_measured"] = sum(values) / len(values)
    if pressures:
        measured["pressure_kpa"] = sum(pressures) / len(pressures)
    return measured


def reference_snapshot(repo, run, sample_id=None):
    """Фиксирует пробы и уставки завершённого устойчивого прохода для поправки скорости."""
    inlet, outlet = _sample(run, "in", sample_id), _sample(run, "out")
    if _simulated(run, inlet, outlet):
        raise RepositoryError("Для опорного прохода нужны производственные измерения.")
    settings, _ = _actual_settings(run, inlet, outlet)
    if any(settings.get(k) is None for k in ("speed_pct", "air_temp", "layer_mm", "fan_pct", "cooling_pct")):
        raise RepositoryError("В опорном проходе отсутствуют фактические уставки.")
    return {"run_id": run["id"], "run_revision": run["revision"], "stable": True,
            "inputs": repo.input_snapshot(run["id"], run["revision"], inlet["id"]),
            "settings": settings, "moisture_out": outlet["moisture"],
            "outlet_time": outlet.get("time"), "outlet_meter_error": outlet.get("meter_error"),
            "inlet_id": inlet["id"], "outlet_id": outlet["id"]}


def compare(repo, run, scenario, inlet_id, outlet_id, same_portion=False):
    """Сравнивает сохранённую рекомендацию с прогнозом по факту и выходной пробой.

    Совпадение порции подтверждает оператор. Прогноз по факту строится заново
    по записанным уставкам, а исходная рекомендация сохраняется для сравнения.
    """
    inlet, outlet = _sample(run, "in", inlet_id), _sample(run, "out", outlet_id)
    if scenario.get("run_id") != run["id"]:
        raise RepositoryError("Сохраните связь сценария с этим проходом в программе расчёта.")
    inputs = repo.input_snapshot(run["id"], run["revision"], inlet_id)
    planned = scenario["inputs"]
    recommendation = scenario["result"].get("settings") or {}
    mismatch = [k for k in INPUT_PARAMETERS if planned.get(k) != inputs.get(k)]
    original_reference = planned.get("reference") or {}
    if original_reference.get("run_id") == run["id"]:
        raise RepositoryError("Оцениваемый проход уже использовался как опорный в этом сценарии.")
    result = {
        "run_id": run["id"], "run_revision": run["revision"], "scenario_id": scenario["id"],
        "scenario_revision": scenario["revision"], "inlet_id": inlet_id, "outlet_id": outlet_id,
        "machine_model": run["machine_model"], "crop": run.get("crop"), "purpose": run.get("purpose"),
        "use": run.get("use"), "recommended": recommendation, "actual": {}, "comparable": False,
        "measured": outlet["moisture"], "measured_temp": outlet.get("grain_temp"),
        "meter_error_out": outlet.get("meter_error") if outlet.get("meter_error") is not None else 1.5,
        "target": planned.get("target"), "tolerance": planned.get("tolerance"),
        "same_portion": bool(same_portion), "changed_inputs": mismatch, "reasons": [],
        "retrospective": True, "actual_prediction": {}, "signed_error": None,
    }
    if outlet.get("time") and scenario.get("saved_at"):
        result["retrospective"] = timestamp(scenario["saved_at"]) >= timestamp(outlet["time"])
    reasons = result["reasons"]
    if _simulated(run, inlet, outlet):
        reasons.append("Источник содержит имитированные данные.")
    if not same_portion:
        reasons.append("Принадлежность проб одной порции ещё не подтверждена.")
    try:
        settings, duration = _actual_settings(run, inlet, outlet)
    except RepositoryError as exc:
        reasons.append(str(exc))
        return result
    result.update(actual=settings, elapsed_min=duration)
    settings.update(_measured_conditions(run["readings"], inlet, outlet))
    # При разборе факта берём измеренное состояние партии. От сценария остаются
    # настройки модели и цель, доступные до отбора выходной пробы.
    for key in ("target", "tolerance", "air_limit", "grain_limit", "outlet_temp_limit", "max_drop",
                "atmospheric_kpa", "exchange_k", "fan_nominal_hz", "cooling_nominal_hz"):
        if key not in inputs and planned.get(key) is not None:
            inputs[key] = planned[key]
    if settings.get("recirculation") is not None:
        inputs["recirculation"] = settings["recirculation"]
    for fan_key, group in (("fan_hz", "hot"), ("cooling_hz", "cool")):
        first, second = settings.get(group + "1_hz"), settings.get(group + "2_hz")
        if first is not None and first == second:
            settings[fan_key] = first
    try:
        prediction = engine.predict(inputs, settings)
    except ValueError as exc:
        reasons.append(str(exc))
        return result
    result["actual_prediction"] = prediction
    if prediction.get("conditional_on_speed_scale"):
        reasons.append("Для оценки точности уточните активную шкалу транспортёра данного экземпляра.")
    if prediction.get("moisture_out") is None:
        reasons.extend([prediction["status"], *prediction.get("notes", [])])
        return result
    measured, error = result["measured"], result["meter_error_out"]
    low, high = prediction["moisture_low"], prediction["moisture_high"]
    # Положительная знаковая ошибка означает, что прогноз влажнее замера.
    # Зазор между диапазонами равен нулю, когда они пересекаются.
    result.update(signed_error=prediction["moisture_out"] - measured,
                  interval_gap=max(0.0, low - measured - error, measured - error - high),
                  comparable=not reasons)
    if planned.get("target") is not None and planned.get("tolerance") is not None:
        result["target_hit"] = abs(measured - planned["target"]) <= planned["tolerance"]
    return result
