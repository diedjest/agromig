"""Подбор уставок и прямой прогноз для устойчивого прохода зерна.

Формулы обмена воды и энергии находятся в physics.py, паспорта и ограничения
руководства — в catalog.py. Публичные функции возвращают словари для интерфейса
и сохранения сценария в журнале.
"""

from dataclasses import asdict, dataclass
from math import ceil, floor, isfinite

from . import catalog
from .physics import Air, Grain, air_enthalpy, integrate_zone, outside_air


MODEL_VERSION = "МИГ. Тепло- и массообмен, 1.0"
_EXCHANGE = 8.670
_METER_ERROR = 1.5
_MIN_RUNNING_SPEED = 5
_SLIDER_EPS = 1e-8
_MAX_MOISTURE = 99.999
_COARSE_MOISTURE_MARGIN = 0.015


def _number(data, key, label, low, high, *, default=None):
    value = data.get(key)
    if value is None or value == "":
        return default
    try:
        numeric = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"{label}. Введите число") from None
    if isinstance(value, bool) or not isfinite(numeric) or not low <= numeric <= high:
        raise ValueError(f"{label}. Допустимый диапазон {low:g}–{high:g}")
    return numeric


def _moisture_bounds(center, error):
    """Строит интервал по абсолютной погрешности в процентных пунктах."""
    return max(0.0, center - error), min(_MAX_MOISTURE, center + error)


def _resolved_cap(rules, chosen, label):
    """Выбирает температурный предел из ориентиров для конкретной партии."""
    if not rules:
        return None, None, chosen
    # Каждая строка задаёт диапазон верхних пределов. В пересечении правил
    # берём наиболее строгий максимум и используем нижний ориентир по умолчанию.
    low, high = min(rule.low for rule in rules), min(rule.high for rule in rules)
    if chosen is None:
        return low, high, low
    if chosen > high + _SLIDER_EPS:
        raise ValueError(f"{label}. Для партии максимальное допустимое значение {high:g} °C")
    return low, high, chosen


def _recirculation_value(inputs, crop):
    value = inputs.get("recirculation")
    if value is None or value == "":
        return catalog.recirculation_default(crop)
    if not isinstance(value, bool):
        raise ValueError("Укажите фактическое состояние канала рекуперации")
    return value


def resolve_limits(inputs: dict) -> dict:
    """Возвращает условия руководства с учётом назначения и интервала входной пробы."""
    crop = catalog.crop_name(inputs.get("crop", ""))
    purpose = catalog.purpose_name(inputs.get("purpose", ""))
    use = catalog.use_name(inputs.get("use", ""))
    if purpose == "Семенное" and use in ("На помол", "На солод", "Для масла"):
        raise ValueError("Для посевной партии оставьте технологическое использование пустым")
    moisture = _number(inputs, "moisture_in", "Влажность зерна на входе, %", 0, _MAX_MOISTURE)
    error = _number(inputs, "meter_error", "Погрешность входной пробы, п. п.", 0, 100, default=_METER_ERROR)
    lower, upper = _moisture_bounds(moisture, error) if moisture is not None else (0, _MAX_MOISTURE)
    selected = catalog.active_rules(crop, purpose, use, lower, upper)
    # Толщина должна оставаться допустимой для каждой ветви влажности пробы.
    layer_min = max((r.low for r in selected["layer"]), default=None)
    layer_max = min((r.high for r in selected["layer"]), default=None)
    air_choice = _number(inputs, "air_limit", "Предельная температура агента, °C", -80, 145)
    grain_choice = _number(inputs, "grain_limit", "Предельная температура зерна, °C", -80, 100)
    air_min, air_max, air_limit = _resolved_cap(selected["air"], air_choice, "Предельная температура агента")
    grain_min, grain_max, grain_limit = _resolved_cap(selected["grain"], grain_choice, "Предельная температура зерна")
    drop_choice = _number(inputs, "max_drop", "Максимальный съём влаги, п. п.", 0, 100)
    drop = min((r.high for r in selected["drop"]), default=None)
    if drop_choice is not None:
        if drop is not None and drop_choice > drop + _SLIDER_EPS:
            raise ValueError(f"РЭ ограничивает съём влаги этой партии значением {drop:g} п. п.")
        drop = drop_choice

    pressure_min, pressure_max = (0.6, 0.7) if catalog.CROPS[crop].small_seed else (0.5, 0.6)
    recirculation = _recirculation_value(inputs, crop)
    units = {
        "layer": ("Толщина слоя", "мм"),
        "air": ("Ориентир максимума агента", "°C"),
        "grain": ("Ориентир предельного нагрева зерна", "°C"),
        "drop": ("Предельный съём за проход", "п. п."),
    }
    rules = []
    for kind, entries in selected.items():
        label, unit = units[kind]
        for rule in entries:
            value = f"{rule.low:g}" if rule.low == rule.high else f"{rule.low:g}–{rule.high:g}"
            rules.append({
                "label": f"{label} · {rule.title}",
                "value": f"{value} {unit}",
                "source": f"{catalog.RULES_VERSION}, стр. {rule.page}",
            })
    rules.append({
        "label": "Рабочий ориентир давления в горячей камере",
        "value": f"{pressure_min:g}–{pressure_max:g} кПа",
        "source": f"{catalog.RULES_VERSION}, стр. 33",
    })
    rules.append({
        "label": "Канал рекуперации",
        "value": "Открыт" if recirculation else "Закрыт",
        "source": (
            "Введённые условия" if inputs.get("recirculation") is not None
            else f"{catalog.RULES_VERSION}, стр. 16"
        ),
    })
    for override, label, unit in (
        (air_choice, "Предел агента для партии", "°C"),
        (grain_choice, "Предел нагрева партии", "°C"),
        (drop_choice, "Предельный съём для партии", "п. п."),
    ):
        if override is not None:
            rules.append({
                "label": label, "value": f"{override:g} {unit}",
                "source": str(inputs.get("limit_source") or "Условия сценария"),
            })

    notes = []
    if moisture is None:
        notes.append("Укажите входную пробу. Пока показаны пересекающиеся ориентиры для возможных ветвей РЭ")
    elif any(len(entries) > 1 for entries in selected.values()):
        notes.append("Входная проба с учётом погрешности пересекает границу таблицы РЭ")
    if air_choice is None and air_min is not None and air_min != air_max:
        notes.append(f"Для агента принят нижний ориентир максимума {air_min:g} °C")
    if grain_choice is None and grain_min is not None and grain_min != grain_max:
        notes.append(f"Для продукта принят нижний ориентир предельного нагрева {grain_min:g} °C")
    if drop is None:
        notes.append("В РЭ отсутствует отдельный предел влагосъёма для этого профиля партии")
    return {
        "layer_min_mm": layer_min, "layer_max_mm": layer_max,
        "air_min": air_min, "air_max": air_max, "air_limit": air_limit,
        "grain_min": grain_min, "grain_max": grain_max, "grain_limit": grain_limit,
        "max_drop": drop, "pressure_min_kpa": pressure_min, "pressure_max_kpa": pressure_max,
        "recirculation": recirculation, "rules": rules, "notes": notes,
        "version": catalog.RULES_VERSION,
    }


@dataclass(frozen=True)
class _Case:
    """Нормализованные условия прохода, общие для всех кандидатов подбора."""

    passport: catalog.Passport
    variant: catalog.Isotherm | None
    crop: str
    moisture: float | None
    meter_error: float
    grain_temp: float | None
    ambient_temp: float | None
    ambient_rh: float | None
    outside: Air | None
    layer: float | None
    density: float | None
    speed_max: float | None
    width: float | None
    available_power_kw: float | None
    target: float | None
    tolerance: float | None
    outlet_temp_limit: float | None
    chosen_pressure: float | None
    pressure_reference: tuple[float, float, float, float] | None
    fan_nominal_hz: float | None
    cooling_nominal_hz: float | None
    recirculation_fraction: float | None
    exchange: float
    limits: dict
    notes: tuple[str, ...]


def _case(inputs: dict) -> _Case:
    passport = catalog.model_for(inputs.get("machine_model", ""))
    crop = catalog.crop_name(inputs.get("crop", ""))
    profile = catalog.profile_for(crop, inputs.get("variant", ""))
    limits = resolve_limits(inputs)
    moisture = _number(inputs, "moisture_in", "Влажность зерна на входе, %", 0, _MAX_MOISTURE)
    error = _number(inputs, "meter_error", "Погрешность входной пробы, п. п.", 0, 100, default=_METER_ERROR)
    grain_temp = _number(inputs, "grain_temp", "Температура зерна на входе, °C", -80, 100)
    ambient_temp = _number(inputs, "ambient_temp", "Температура наружного воздуха, °C", -80, 80)
    ambient_rh = _number(inputs, "ambient_rh", "Относительная влажность воздуха, %", 0, 100)
    pressure = _number(inputs, "atmospheric_kpa", "Атмосферное давление, кПа", 50, 120, default=101.325)
    outside = outside_air(ambient_temp, ambient_rh, pressure) if ambient_temp is not None and ambient_rh is not None else None
    # Абсолютное давление участвует в расчёте свойств воздуха.
    # Давление в горячей камере проверяем отдельно по ориентиру продувки.
    chosen_pressure = _number(inputs, "pressure_kpa", "Давление в горячей камере, кПа", 0, 10)
    pressure_reference = inputs.get("pressure_reference")
    if pressure_reference is not None:
        if not isinstance(pressure_reference, dict):
            raise ValueError("Укажите значения опорного замера давления")
        pressure_reference = (
            _number(pressure_reference, "pressure_kpa", "Опорное давление, кПа", 0.01, 10),
            _number(pressure_reference, "fan_pct", "Обороты при опорном замере, %", 1, 100),
            _number(pressure_reference, "air_temp", "Температура при опорном замере, °C", -80, 145),
            _number(pressure_reference, "layer_mm", "Слой при опорном замере, мм", 1, 1000),
        )
        if None in pressure_reference:
            raise ValueError("Для опорного замера давления нужны давление, обороты, температура и толщина слоя")
    nominal_speed = passport.max_speed_mh
    nominal_width = passport.width_m
    notes = list(limits["notes"])
    if passport.counter:
        if nominal_speed is None:
            nominal_speed = passport.counter.max_speed_mh
            nominal_width = passport.counter.width_m
            notes.append("Ширина и скорость взяты из конфигурации счётчика СП310")
    active_speed = _number(inputs, "max_speed_mh", "Скорость при 100 %, м/ч", 0.1, 500, default=nominal_speed)
    if profile and not inputs.get("variant"):
        notes.append(f"Для физического расчёта принят профиль «{profile.label}»")
    if profile is not None and grain_temp is not None and grain_temp <= -profile.c:
        notes.append(f"Входная температура выходит за область изотермы «{profile.label}»")
        profile = None
    if outside is not None and inputs.get("atmospheric_kpa") in (None, ""):
        notes.append("Атмосферное давление принято 101,325 кПа")
    if chosen_pressure is None and pressure_reference is None:
        notes.append("Давление проверить по индикатору в горячей камере")
    elif chosen_pressure is not None and not limits["pressure_min_kpa"] <= chosen_pressure <= limits["pressure_max_kpa"]:
        notes.append("Записанное давление выходит за ориентир продувки в РЭ")
    exchange = _number(inputs, "exchange_k", "Коэффициент тепло- и массообмена", 0.001, 50, default=_EXCHANGE)
    if exchange == _EXCHANGE:
        notes.append("Коэффициент тепло- и массообмена предварительный")
    return _Case(
        passport, profile, crop, moisture, error, grain_temp, ambient_temp, ambient_rh, outside,
        _number(inputs, "layer_mm", "Толщина слоя, мм", 1, 1000),
        _number(inputs, "density", "Насыпная плотность, кг/м³", 1, 2500),
        active_speed, _number(inputs, "width_m", "Рабочая ширина слоя, м", 0.1, 20, default=nominal_width),
        _number(inputs, "available_power_kw", "Доступная мощность нагрева, кВт", 0, 100000, default=passport.power_kw),
        _number(inputs, "target", "Целевая влажность зерна, %", 0, _MAX_MOISTURE),
        _number(inputs, "tolerance", "Допуск выходной влажности, п. п.", 0, 100),
        _number(inputs, "outlet_temp_limit", "Предел температуры зерна на выходе, °C", -80, 100),
        chosen_pressure, pressure_reference,
        _number(inputs, "fan_nominal_hz", "Номинальная частота горячей группы, Гц", 1, 150),
        _number(inputs, "cooling_nominal_hz", "Номинальная частота охлаждения, Гц", 1, 150),
        _number(inputs, "recirculation_fraction", "Доля возврата воздуха, от 0 до 1", 0, 1),
        exchange, limits, tuple(notes),
    )


@dataclass(frozen=True)
class _Settings:
    speed: float
    air: float | None
    fan: float
    cooling: float
    layer: float
    recirculation: bool
    measured_air: float | None = None
    controller_grain_limit: float | None = None

    @property
    def agent(self) -> float:
        """Для физического прогноза отдаёт приоритет измеренной температуре агента."""
        return self.air if self.measured_air is None else self.measured_air

    def as_dict(self, case):
        values = {
            "speed_pct": self.speed, "air_temp": self.air, "fan_pct": self.fan,
            "cooling_pct": self.cooling, "layer_mm": self.layer, "recirculation": self.recirculation,
            "grain_limit": case.limits["grain_limit"] if self.controller_grain_limit is None else self.controller_grain_limit,
        }
        if self.measured_air is not None:
            values["air_temp_measured"] = self.measured_air
        if case.fan_nominal_hz:
            values["fan_hz"] = self.fan * case.fan_nominal_hz / 100
        if case.cooling_nominal_hz:
            values["cooling_hz"] = self.cooling * case.cooling_nominal_hz / 100
        return values


def _settings(data: dict, case: _Case) -> tuple[_Settings | None, list[str]]:
    speed = _number(data, "speed_pct", "Скорость транспортёра, %", 0, 100)
    agent = _number(data, "air_temp", "Температура агента, °C", -80, 145)
    measured_agent = _number(data, "air_temp_measured", "Измеренная температура агента, °C", -80, 145)
    grain_limit = _number(data, "grain_limit", "Уставка предельной температуры зерна, °C", -80, 100)
    fan = _drive_pct(data, "fan", "hot", "горячей группы", case.fan_nominal_hz)
    cooling = _drive_pct(data, "cooling", "cool", "охлаждения", case.cooling_nominal_hz)
    layer = _number(data, "layer_mm", "Толщина слоя, мм", 1, 1000, default=case.layer)
    recirculation = data.get("recirculation")
    if recirculation is None:
        recirculation = case.limits["recirculation"]
    if not isinstance(recirculation, bool):
        raise ValueError("Укажите фактическое состояние канала рекуперации")
    fields = (
        (speed, "скорость транспортёра"), (agent if measured_agent is None else measured_agent, "температура агента"),
        (fan, "режим горячих вентиляторов"), (cooling, "режим охлаждения"), (layer, "толщина слоя"),
    )
    missing = [label for value, label in fields if value is None]
    settings = None if missing else _Settings(speed, agent, fan, cooling, layer, recirculation, measured_agent, grain_limit)
    return settings, missing


def _individual_frequencies(data, group):
    return tuple(
        _number(data, f"{group}{index}_hz", "Частота вентилятора, Гц", 0, 150)
        for index in (1, 2)
    )


def _drive_pct(data, key, group, label, nominal_hz):
    """Приводит режим группы к процентам от номинальной частоты."""
    value = _number(data, key + "_pct", f"Обороты {label}, % номинала", 0, 100)
    if nominal_hz is None or value is not None:
        return value
    first, second = _individual_frequencies(data, group)
    frequency = _number(
        data, key + "_hz", f"Частота {label}, Гц", 0, nominal_hz,
        default=first if first == second else None,
    )
    if frequency is None:
        return None
    if frequency > nominal_hz:
        raise ValueError(f"Частота {label} превышает номинал {nominal_hz:g} Гц")
    return 100 * frequency / nominal_hz


@dataclass(frozen=True)
class _ZonePrediction:
    label: str
    duration_h: float
    moisture: float
    temperature: float
    air_volume: float

    def as_dict(self):
        return {
            "label": self.label, "duration_min": self.duration_h * 60, "moisture_pct": self.moisture,
            "grain_temp": self.temperature, "airflow_m3h": self.air_volume,
        }


@dataclass(frozen=True)
class _Prediction:
    moisture: float
    temperature: float
    peak: float
    throughput: float
    heating_kw: float
    speed_mh: float
    minutes: float
    zones: tuple[_ZonePrediction, ...]
    recirculated_fraction: float


def _compute(case, settings, moisture, *, precise=False) -> _Prediction:
    """Проводит зерно через последовательность зон из паспорта."""
    grain_in = Grain.from_percent(moisture, case.grain_temp)
    speed = case.speed_max * settings.speed / 100
    # Объём слоя за час даёт расход влажного зерна. Расход сухого вещества
    # сохраняется в каждой зоне, пока масса воды в зерне меняется.
    wet_flow = case.width * settings.layer / 1000 * case.density * speed
    dry_flow = wet_flow * (1 - moisture / 100)
    cooling_air = case.outside
    physical_zones = case.passport.zones
    cold_mass = sum(
        zone.nominal_air_m3h * settings.cooling / 100 * cooling_air.dry_density
        for zone in physical_zones if zone.cooling
    )
    if case.recirculation_fraction is not None and not settings.recirculation and case.recirculation_fraction > 0:
        raise ValueError("Положительная доля рекуперации требует открытого канала")
    return_water, return_heat = cooling_air.humidity_ratio, cooling_air.enthalpy
    humid_air_active = settings.recirculation and cold_mass > 0 and settings.fan > 0
    water_tolerance = 1e-8 if precise else 1e-6
    for iteration in range(30 if humid_air_active else 1):
        hot_air = Air(settings.agent, return_water, cooling_air.pressure_kpa)
        hot_mass = sum(
            zone.nominal_air_m3h * settings.fan / 100 * hot_air.dry_density
            for zone in physical_zones if not zone.cooling
        )
        grain = grain_in
        zones = []
        peak = grain.temperature_c
        for zone in physical_zones:
            # Время пребывания равно длине зоны в метрах, делённой на скорость в м/ч.
            hours = zone.length_m / speed
            air = cooling_air if zone.cooling else hot_air
            volume = zone.nominal_air_m3h * (settings.cooling if zone.cooling else settings.fan) / 100
            transfer = integrate_zone(
                grain, air, volume * air.dry_density, dry_flow, hours, case.variant,
                case.exchange, precise=precise,
            )
            grain = transfer.grain
            peak = max(peak, transfer.peak_c)
            zones.append(_ZonePrediction(zone.label, hours, grain.moisture_pct, grain.temperature_c, volume))

        # Возвращаем долю выхлопа охладительной зоны. Доступный расход этого
        # выхлопа ограничивает долю возврата в горячем потоке.
        fraction = min(1.0, cold_mass / hot_mass) if humid_air_active else 0.0
        if case.recirculation_fraction is not None:
            if case.recirculation_fraction > fraction + _SLIDER_EPS:
                raise ValueError("Доля рекуперации превышает доступный поток охлаждения")
            fraction = case.recirculation_fraction
        target_water = (1 - fraction) * cooling_air.humidity_ratio + fraction * transfer.exhaust_humidity
        target_heat = (1 - fraction) * cooling_air.enthalpy + fraction * transfer.exhaust_enthalpy
        return_heat = target_heat
        if abs(target_water - return_water) < water_tolerance:
            break
        # Энтальпия смеси участвует в расчёте мощности, а состояние
        # зерна зависит от влагосодержания при заданной температуре агента.
        return_water = target_water if iteration < 10 else (return_water + target_water) / 2
    else:
        if humid_air_active:
            raise ValueError("Баланс рекуперации не сошёлся для этих условий")

    heating = max(0.0, hot_mass * (air_enthalpy(settings.agent, return_water) - return_heat) / 3600)
    return _Prediction(
        grain.moisture_pct, grain.temperature_c, peak, wet_flow / 1000, heating, speed,
        sum(z.duration_h for z in zones) * 60, tuple(zones), fraction,
    )


def _required_water(case):
    """Масса воды в кг, которую нужно убрать из тонны входного зерна."""
    if case.moisture is None or case.target is None:
        return None
    return max(0.0, 1000 * (case.moisture - case.target) / (100 - case.target))


def _base_result(case, status, *, notes=(), basis="Частичный расчёт"):
    """Готовит общий формат ответа и снимки данных расчёта для истории."""
    passport = asdict(case.passport)
    passport.update(
        active_max_speed_mh=case.speed_max, active_width_m=case.width,
        available_power_kw=case.available_power_kw,
        fan_nominal_hz=case.fan_nominal_hz, cooling_nominal_hz=case.cooling_nominal_hz,
    )
    kinetics = {
        "version": catalog.KINETICS_VERSION,
        "isotherm": asdict(case.variant) if case.variant is not None else None,
        "exchange_k": case.exchange,
    }
    return {
        "status": status, "basis": basis, "settings": {},
        "moisture_out": None, "grain_temp_out": None, "moisture_low": None, "moisture_high": None,
        "throughput": None, "peak_temp": None, "minutes": None, "zones": [], "heating_kw": None,
        "pressure_kpa": case.chosen_pressure,
        "pressure_source": "Введённый замер" if case.chosen_pressure is not None else "",
        "required_water_kg_t": _required_water(case),
        "limits": case.limits, "notes": list(dict.fromkeys((*case.notes, *notes))),
        "versions": {
            "engine": MODEL_VERSION, "passport": case.passport.source, "rules": catalog.RULES_VERSION,
            "kinetics": catalog.KINETICS_VERSION, "kinetics_source": case.variant.source if case.variant else None,
        },
        "snapshots": {"passport": passport, "kinetics": kinetics},
        "max_speed_mh": case.speed_max, "width_m": case.width, "exchange_k": case.exchange,
        "available_power_kw": case.available_power_kw,
    }


def _mechanical_values(case, settings):
    if settings is None or case.speed_max is None:
        return {}
    speed = case.speed_max * settings.speed / 100
    values = {"speed_mh": speed}
    if case.width is not None and case.density is not None:
        values["throughput"] = case.width * settings.layer / 1000 * case.density * speed / 1000
    return values


def _missing(case):
    fields = (
        (case.moisture, "входная влажность зерна"), (case.grain_temp, "входная температура зерна"),
        (case.ambient_temp, "наружная температура"), (case.ambient_rh, "наружная относительная влажность"),
        (case.density, "насыпная плотность"), (case.speed_max, "скорость при 100 %"),
        (case.width, "рабочая ширина"), (case.variant, "коэффициенты изотермы разновидности"),
        (case.passport.zones or None, "длины и расходы по зонам"),
    )
    return [label for value, label in fields if value is None]


def _bounds(case, settings, nominal, *, precise):
    """Пересчитывает влияние погрешности входного измерения на одной уставке."""
    low, high = _moisture_bounds(case.moisture, case.meter_error)
    if low == high:
        return ((case.moisture, nominal),)
    values = [(low, high)]
    # В точном расчёте проверяем середины обеих половин интервала вместе
    # с его границами и номиналом. Это конечный набор проверенных входов.
    if precise:
        values.append(((low + case.moisture) / 2, (high + case.moisture) / 2))
    result = [(case.moisture, nominal)]
    for pair in values:
        for moisture in pair:
            if all(moisture != tested for tested, _ in result):
                result.append((moisture, _compute(case, settings, moisture, precise=precise)))
    return tuple(result)


def _violation(case, settings, calculations, *, precise=True, measured_pressure=None):
    """Возвращает первое нарушенное ограничение по уставкам или прогнозу."""
    limits = case.limits
    if settings.fan == 0 and settings.agent > case.ambient_temp + _SLIDER_EPS:
        return "Нагрев требует работающей горячей группы вентиляторов"
    if limits["air_limit"] is not None and settings.agent > limits["air_limit"] + _SLIDER_EPS:
        return "Температура агента выше предела для партии"
    if limits["layer_min_mm"] is not None and not limits["layer_min_mm"] <= settings.layer <= limits["layer_max_mm"]:
        return "Толщина слоя выходит за диапазон для партии"
    if measured_pressure is not None and not (
        limits["pressure_min_kpa"] - _SLIDER_EPS <= measured_pressure <= limits["pressure_max_kpa"] + _SLIDER_EPS
    ):
        return "Измеренное давление выходит за ориентир продувки"
    estimated_pressure = _pressure_for(case, settings) if measured_pressure is None else None
    if estimated_pressure is not None and not (
        limits["pressure_min_kpa"] - _SLIDER_EPS <= estimated_pressure <= limits["pressure_max_kpa"] + _SLIDER_EPS
    ):
        return "Расчётное давление за пределами ориентира продувки"
    # На быстром этапе маленький запас сохраняет пограничные кандидаты.
    # Окончательный расчёт проверяет их с числовым допуском сравнения.
    heat_margin = _SLIDER_EPS if precise else 0.1
    temp_margin = _SLIDER_EPS if precise else 0.05
    moisture_margin = _SLIDER_EPS if precise else _COARSE_MOISTURE_MARGIN
    grain_limit = min(
        (v for v in (limits["grain_limit"], settings.controller_grain_limit) if v is not None),
        default=None,
    )
    for inlet, prediction in calculations:
        if case.available_power_kw is not None and prediction.heating_kw > case.available_power_kw + heat_margin:
            return "Потребная мощность выше доступной мощности нагрева"
        if grain_limit is not None and prediction.peak > grain_limit + temp_margin:
            return "Нагрев зерна выше предела для партии"
        if limits["max_drop"] is not None and inlet - prediction.moisture > limits["max_drop"] + moisture_margin:
            return "Превышен допустимый влагосъём за проход"
        if case.outlet_temp_limit is not None and prediction.temperature > case.outlet_temp_limit + temp_margin:
            return "Зерно на выходе теплее заданного предела"
    return None


def _pressure_for(case, settings):
    """Оценивает давление для опорного слоя по оборотам и температуре воздуха."""
    if case.pressure_reference is None:
        return None
    pressure, fan, air, layer = case.pressure_reference
    if abs(settings.layer - layer) > _SLIDER_EPS:
        return None
    return pressure * (settings.fan / fan) ** 2 * (273.15 + air) / (273.15 + settings.agent)


def _complete(case, settings, calculations, status, *, notes=(), measured_pressure=None):
    _, central = calculations[0]
    moistures = [prediction.moisture for _, prediction in calculations]
    notes = list(notes)
    if settings.recirculation and case.recirculation_fraction is None:
        notes.append("Для открытого канала принят возврат доступного потока охлаждения по балансу воздуха")
    if settings.fan not in (0, 100) or settings.cooling not in (0, 100):
        notes.append("Расход при отклонении от номинала оценён по относительным оборотам при той же схеме продувки")
    if settings.measured_air is not None:
        notes.append("Прогноз использует измеренную температуру агента вместо уставки")
    result = _base_result(case, status, notes=notes, basis="Паспортная оценка")
    result.update(
        settings=settings.as_dict(case), moisture_out=central.moisture, grain_temp_out=central.temperature,
        moisture_low=min(moistures), moisture_high=max(moistures), throughput=central.throughput,
        peak_temp=max(p.peak for _, p in calculations),
        minutes=central.minutes, zones=[z.as_dict() for z in central.zones],
        heating_kw=central.heating_kw, speed_mh=central.speed_mh,
        recirculated_fraction=central.recirculated_fraction,
    )
    estimate = _pressure_for(case, settings)
    if measured_pressure is not None:
        result.update(pressure_kpa=measured_pressure, pressure_source="Введённый замер")
        replaced = {
            "Давление проверить по индикатору в горячей камере",
            "Записанное давление выходит за ориентир продувки в РЭ",
        }
        result["notes"] = [note for note in result["notes"] if note not in replaced]
    elif estimate is not None:
        result.update(pressure_kpa=estimate, pressure_source="Оценка по опорному давлению")
    elif case.pressure_reference is not None:
        result["notes"].append("Давление при выбранном слое проверить по индикатору")
    return result


def predict(inputs: dict, settings: dict) -> dict:
    """Оценивает выход при заданных уставках и отмечает превышение ограничений.

    Влажность и обороты передаются в процентах, толщина слоя в миллиметрах,
    насыпная плотность в кг/м³. Результат включает влажность на выходе,
    диапазон по входной погрешности, длительность и подачу в т/ч.
    """
    return _with_speed_scale(inputs, lambda case_inputs: _predict(case_inputs, settings))


def _predict(inputs: dict, settings: dict) -> dict:
    case = _case(inputs)
    chosen, missing_settings = _settings(settings, case)
    if _number(settings, "speed_pct", "Скорость транспортёра, %", 0, 100) == 0:
        result = _base_result(case, "Транспортёр остановлен. Установившегося прохода нет")
        result.update(settings=chosen.as_dict(case) if chosen else dict(settings), speed_mh=0, throughput=0)
        return result
    missing = [*_missing(case), *missing_settings, *_missing_fan_characteristics(settings)]
    measured_pressure = _number(
        settings, "pressure_kpa", "Измеренное давление в горячей камере, кПа", 0, 10,
        default=case.chosen_pressure,
    )
    if missing:
        result = _base_result(case, "Недостаточно данных для прогноза по зонам", notes=("Нужны " + ", ".join(missing),))
        result.update(_mechanical_values(case, chosen))
        if measured_pressure is not None:
            result.update(pressure_kpa=measured_pressure, pressure_source="Введённый замер")
        result["settings"] = chosen.as_dict(case) if chosen else dict(settings)
        return result
    nominal = _compute(case, chosen, case.moisture, precise=True)
    calculations = _bounds(case, chosen, nominal, precise=True)
    problem = _violation(case, chosen, calculations, measured_pressure=measured_pressure)
    status = "Заданный режим выходит за ограничения" if problem else "Прогноз при заданных уставках"
    notes = [problem] if problem else []
    if not any(d.get("recirculation") is not None for d in (inputs, settings)):
        notes.append("Положение канала рекуперации принято по Руководству МИГ")
    return _complete(case, chosen, calculations, status, notes=notes, measured_pressure=measured_pressure)


def _missing_fan_characteristics(settings):
    """Проверяет, хватает ли характеристик для расчёта расхода воздуха."""
    damper = _number(settings, "hot_damper_pct", "Открытие горячих заслонок, %", 0, 100)
    missing = []
    if damper not in (None, 100):
        missing.append("характеристика расхода при зафиксированном положении горячей заслонки")
    for group, label in (("hot", "горячих вентиляторов"), ("cool", "вентиляторов охлаждения")):
        first, second = _individual_frequencies(settings, group)
        if first is not None and second is not None and first != second:
            missing.append(f"раздельные характеристики {label} с разными частотами")
    return missing


def _range(low: float, high: float, step: float) -> tuple[float, ...]:
    if low > high:
        return ()
    start = ceil((low - _SLIDER_EPS) / step)
    stop = floor((high + _SLIDER_EPS) / step)
    return tuple(index * step for index in range(start, stop + 1))


def _controls(inputs, fixed, key, label, default):
    selected = _number(fixed, key, label, 0, 100)
    if selected is not None:
        return (selected,)
    options = inputs.get(key.replace("_pct", "_options_pct"))
    if options is None:
        return default
    if not isinstance(options, (list, tuple)) or not options:
        raise ValueError(f"{label}. Укажите доступные режимы привода")
    parsed = [_number({key: value}, key, label, 0, 100) for value in options]
    if any(value is None for value in parsed):
        raise ValueError(f"{label}. Укажите численные значения")
    return tuple(sorted(set(parsed)))


def _target_limits(case):
    return _moisture_bounds(case.target, case.tolerance)


def _hit(prediction, target):
    return target[0] - _SLIDER_EPS <= prediction.moisture <= target[1] + _SLIDER_EPS


def _reference_speed(inputs, case, fixed):
    """Пересчитывает скорость по устойчивому проходу того же экземпляра сушилки."""
    reference = inputs.get("reference")
    if not reference:
        return None
    invalid = "Опорный проход должен быть устойчивым опытом этой же машины при сопоставимых условиях"
    if not isinstance(reference, dict) or not isinstance(reference.get("inputs"), dict) or not isinstance(reference.get("settings"), dict):
        return _base_result(case, "Опорный проход требует уточнения", notes=(invalid,))
    recorded = reference["inputs"]
    machine = inputs.get("machine_id")
    if not machine or str(machine) != str(recorded.get("machine_id")) or reference.get("stable") is False:
        return _base_result(case, "Опорный проход требует уточнения", notes=(invalid,))
    previous = _case(recorded)
    prior_controls = reference["settings"]
    settings, missing = _settings(prior_controls, previous)
    same = (
        case.passport.code == previous.passport.code and case.crop == previous.crop
        and catalog.purpose_name(inputs.get("purpose", "")) == catalog.purpose_name(recorded.get("purpose", ""))
        and catalog.use_name(inputs.get("use", "")) == catalog.use_name(recorded.get("use", ""))
        and str(inputs.get("variant") or "").casefold() == str(recorded.get("variant") or "").casefold()
        and case.density == previous.density and case.density is not None
        and case.grain_temp == previous.grain_temp and case.grain_temp is not None
        and case.ambient_temp == previous.ambient_temp and case.ambient_temp is not None
        and case.ambient_rh == previous.ambient_rh and case.ambient_rh is not None
        and case.recirculation_fraction == previous.recirculation_fraction
    )
    layer = _number(fixed, "layer_mm", "Толщина слоя, мм", 1, 1000, default=case.layer)
    if not same or missing or previous.moisture is None or settings is None or not settings.speed:
        return _base_result(case, "Опорный проход требует уточнения", notes=(invalid,))
    if (layer is not None and layer != settings.layer) or case.limits["recirculation"] != settings.recirculation:
        return _base_result(case, "Опорный проход требует уточнения", notes=(invalid,))
    previous_out = _number(reference, "moisture_out", "Выходная влажность опорной пробы, %", 0, _MAX_MOISTURE)
    if previous_out is None or previous_out >= previous.moisture or case.target >= case.moisture:
        return _base_result(case, "Для поправки скорости нужен положительный влагосъём")
    if abs(previous.moisture - case.moisture) > 3 or abs(previous_out - case.target) > 3:
        return _base_result(
            case, "Опорный проход требует уточнения",
            notes=("Поправка линейной скорости рассчитана на близкие задачи, в пределах 3 п. п. от каждой опорной пробы",),
        )
    if (
        case.limits["air_limit"] is None or case.limits["grain_limit"] is None
        or settings.air is None
        or max(settings.air, settings.agent) > case.limits["air_limit"]
        or (case.limits["layer_min_mm"] is not None
            and not case.limits["layer_min_mm"] <= settings.layer <= case.limits["layer_max_mm"])
    ):
        return _base_result(case, "Уставки опорного прохода расходятся с пределами партии")
    settings_dict = settings.as_dict(case)
    if any(key in settings_dict and value is not None and value != settings_dict[key] for key, value in fixed.items() if key != "speed_pct"):
        return _base_result(case, "Воздушный режим и слой должны совпадать с опорным проходом")
    # Считаем требуемую массу испарившейся воды на единицу входной массы.
    # При той же производительности испарения скорость обратно пропорциональна съёму.
    load = (case.moisture - case.target) / (100 - case.target)
    previous_load = (previous.moisture - previous_out) / (100 - previous_out)
    speed = settings.speed * previous_load / load
    minimum = _number(inputs, "min_speed_pct", "Минимальная рабочая скорость, %", 0.1, 100, default=_MIN_RUNNING_SPEED)
    maximum = _number(inputs, "max_speed_pct", "Максимальная рабочая скорость, %", minimum, 100, default=100)
    step = _number(inputs, "speed_step_pct", "Шаг скорости транспортёра, п. п.", 0.1, 100, default=1)
    speed_panel = round(speed / step) * step
    if not minimum <= speed_panel <= maximum:
        return _base_result(case, "Расчётная поправка скорости выходит за шкалу привода")
    fixed_speed = _number(fixed, "speed_pct", "Скорость транспортёра, %", 0, 100)
    if fixed_speed is not None and fixed_speed != speed_panel:
        return _base_result(case, "Расчётная поправка отличается от зафиксированной скорости")
    speed_ratio = settings.speed / speed_panel
    settings = _Settings(speed_panel, settings.air, settings.fan, settings.cooling, settings.layer, settings.recirculation)
    # После округления пригодная оценка выхода получается из опорной
    # производительности испарения при исходной и выбранной скорости.
    transfer = previous_load * speed_ratio
    previous_delta = _number(reference, "outlet_meter_error", "Погрешность выходной пробы, п. п.", 0, 100, default=_METER_ERROR)
    in_min, in_max = _moisture_bounds(previous.moisture, previous.meter_error)
    out_min, out_max = _moisture_bounds(previous_out, previous_delta)
    current_min, current_max = _moisture_bounds(case.moisture, case.meter_error)
    adjusted_load_min = max(0.0, (in_min - out_max) / (100 - out_max)) * speed_ratio
    adjusted_load_max = (in_max - out_min) / (100 - out_min) * speed_ratio
    if adjusted_load_max >= 1:
        return _base_result(case, "Опорная проба даёт слишком широкий диапазон для поправки скорости")
    estimated = (case.moisture - 100 * transfer) / (1 - transfer)
    low = max(0.0, (current_min - 100 * adjusted_load_max) / (1 - adjusted_load_max))
    high = min(_MAX_MOISTURE, (current_max - 100 * adjusted_load_min) / (1 - adjusted_load_min))
    if estimated < 0:
        return _base_result(case, "Поправка скорости даёт выход за пределами физической модели")
    notes = ["Те же уставки воздуха и слоя. Проверка нагрева и выхода по зонам требует полного паспорта и изотермы"]
    status = "Локальная поправка скорости"
    drop_limit = case.limits["max_drop"]
    if drop_limit is None:
        status = "Локальная поправка. Требуется предел влагосъёма"
    elif case.moisture - estimated > drop_limit:
        return _base_result(case, "Расчётная поправка превышает предел влагосъёма одного прохода")
    elif current_min - low > drop_limit:
        status = "Локальная поправка. Возможен избыточный влагосъём"
    lower_target, upper_target = _target_limits(case)
    if not lower_target <= estimated <= upper_target:
        notes.append("После округления скорости расчётный выход за пределами допуска цели")
    elif low < lower_target or high > upper_target:
        notes.append("Диапазон с учётом погрешности опорных и входной проб шире допуска цели")
    inherited = {
        key: prior_controls[key] for key in ("hot1_hz", "hot2_hz", "cool1_hz", "cool2_hz", "hot_damper_pct")
        if prior_controls.get(key) is not None
    }
    result = _base_result(
        case, status, basis="По опорному проходу", notes=notes,
    )
    result.update(
        settings={**settings.as_dict(case), **inherited}, reference_run_id=reference.get("run_id"),
        moisture_out=estimated, moisture_low=low, moisture_high=high,
        **_mechanical_values(case, settings),
    )
    return result


def recommend(inputs: dict) -> dict:
    """Выбирает уставки на разрешённой дискретной шкале.

    Сценарий задаёт целевую влажность и допуск. Фиксированные уставки сужают
    перебор. При неполном паспорте доступна поправка по опорному проходу,
    если условия отличаются только в пределах применимости этой оценки.
    """
    return _with_speed_scale(inputs, _recommend)


def _recommend(inputs: dict) -> dict:
    case = _case(inputs)
    fixed = inputs.get("fixed_settings") or {}
    if not isinstance(fixed, dict):
        raise ValueError("Укажите фиксированные уставки")
    if case.target is None or case.tolerance is None:
        return _base_result(case, "Укажите целевой выход и допуск")
    if case.moisture is not None and case.moisture <= case.target and case.outlet_temp_limit is None:
        return _base_result(case, "Номинальная влажность уже на уровне цели или ниже")
    if _missing(case):
        local = _reference_speed(inputs, case, fixed) if case.moisture is not None else None
        if local is not None:
            return local
        result = _base_result(
            case, "Недостаточно данных для подбора",
            notes=("Нужны " + ", ".join(_missing(case)), "При наличии сохраните сопоставимый опорный проход этой же машины"),
        )
        chosen, _ = _settings(fixed, case)
        result.update(_mechanical_values(case, chosen))
        return result
    if case.limits["air_limit"] is None or case.limits["grain_limit"] is None:
        return _base_result(
            case, "Для подбора нужны тепловые пределы партии",
            notes=("Уточните назначение, технологическое использование или явные пределы агента и нагрева зерна",),
        )

    layer = _number(fixed, "layer_mm", "Толщина слоя, мм", 1, 1000, default=case.layer)
    if layer is not None:
        layers = (layer,)
    elif case.limits["layer_min_mm"] is None:
        return _base_result(case, "Укажите толщину слоя для этой партии")
    else:
        layer_low, layer_high = case.limits["layer_min_mm"], case.limits["layer_max_mm"]
        layer_step = _number(inputs, "layer_step_mm", "Шаг толщины слоя, мм", 1, 100, default=25)
        layers = _range(layer_low, layer_high, layer_step)
        layers = tuple(sorted(set((layer_low, layer_high, *layers)), reverse=True))
    if case.limits["layer_min_mm"] is not None and any(
        not case.limits["layer_min_mm"] <= depth <= case.limits["layer_max_mm"] for depth in layers
    ):
        return _base_result(case, "Толщина слоя выходит за диапазон для партии")

    initial_speed = _number(fixed, "speed_pct", "Скорость транспортёра, %", 0, 100)
    minimum = _number(inputs, "min_speed_pct", "Минимальная рабочая скорость, %", 0.1, 100, default=_MIN_RUNNING_SPEED)
    maximum = _number(inputs, "max_speed_pct", "Максимальная рабочая скорость, %", minimum, 100, default=100)
    speed_step = _number(inputs, "speed_step_pct", "Шаг скорости транспортёра, п. п.", 0.1, 100, default=1)
    speeds = (initial_speed,) if initial_speed is not None else _range(minimum, maximum, speed_step)
    if any(not minimum <= speed <= maximum for speed in speeds):
        return _base_result(case, "Фиксированная скорость за пределами рабочей шкалы")

    air_step = _number(inputs, "air_step_c", "Шаг температуры агента, °C", 0.1, 100, default=1)
    lowest_air = _number(inputs, "min_air_temp", "Минимальная температура агента, °C", -80, 145, default=case.ambient_temp)
    fixed_air = _number(fixed, "air_temp", "Температура агента, °C", -80, 145)
    air_cap = case.limits["air_limit"]
    air_temperatures = (fixed_air,) if fixed_air is not None else _range(max(case.ambient_temp, lowest_air), air_cap, air_step)
    if case.moisture <= case.target:
        air_temperatures = (case.ambient_temp,)
    fans = _controls(inputs, fixed, "fan_pct", "Обороты горячей группы, % номинала", (100,))
    cooling_modes = _controls(inputs, fixed, "cooling_pct", "Обороты охлаждения, % номинала", (100,))
    recirculation = case.limits["recirculation"]
    if fixed.get("recirculation") is not None:
        recirculation = _recirculation_value(fixed, case.crop)
    if not air_temperatures or not speeds:
        return _base_result(case, "Для выбранной партии нет допустимых делений панели")

    target = _target_limits(case)
    _, highest_inlet = _moisture_bounds(case.moisture, case.meter_error)
    drop_limit = case.limits["max_drop"]
    robust_possible = drop_limit is None or highest_inlet - target[1] <= drop_limit + _SLIDER_EPS
    best = None
    best_rank = None
    reachable_low, reachable_high = None, None
    violations = {}
    # При фиксированной ширине и плотности подача пропорциональна скорости,
    # умноженной на толщину слоя. Сначала проверяем варианты с большей подачей.
    scan = sorted(((s * layer, s, layer) for s in speeds for layer in layers), reverse=True)
    for mass_index, speed, depth in scan:
        if best_rank is not None and best_rank[0] < 2:
            if (best_rank[0] == 0 or not robust_possible) and mass_index < -best_rank[1] - _SLIDER_EPS:
                break
        for fan in fans:
            for cooling in cooling_modes:
                for air in reversed(air_temperatures):
                    settings = _Settings(speed, air, fan, cooling, depth, recirculation)
                    if air > air_cap or (fan == 0 and air > case.ambient_temp):
                        continue
                    try:
                        # Быстрый проход сокращает число точных интегрирований.
                        # Пограничные варианты проходят повторную проверку ниже.
                        approx = _compute(case, settings, case.moisture)
                        margin = _COARSE_MOISTURE_MARGIN
                        almost_hits = target[0] - margin <= approx.moisture <= target[1] + margin
                        error = abs(approx.moisture - case.target)
                        if best_rank is not None and not almost_hits:
                            if best_rank[0] < 2 or (
                                error > best_rank[1] + margin and reachable_low <= approx.moisture <= reachable_high
                            ):
                                continue
                        problem = _violation(case, settings, ((case.moisture, approx),), precise=False)
                        if problem is None:
                            tested = _bounds(case, settings, approx, precise=False)
                            problem = _violation(case, settings, tested, precise=False)
                        if problem:
                            violations[problem] = violations.get(problem, 0) + 1
                            continue
                    except ValueError as error:
                        problem = str(error)
                        violations[problem] = violations.get(problem, 0) + 1
                        continue
                    tested_values = [value.moisture for _, value in tested]
                    min_value, max_value = min(tested_values), max(tested_values)
                    reachable_low = approx.moisture if reachable_low is None else min(reachable_low, approx.moisture)
                    reachable_high = approx.moisture if reachable_high is None else max(reachable_high, approx.moisture)
                    if best_rank is not None and not _could_improve(
                        best_rank, mass_index, error, almost_hits, min_value, max_value, target
                    ):
                        continue
                    try:
                        nominal = _compute(case, settings, case.moisture, precise=True)
                        calculations = _bounds(case, settings, nominal, precise=True)
                    except ValueError as error:
                        problem = str(error)
                        violations[problem] = violations.get(problem, 0) + 1
                        continue
                    problem = _violation(case, settings, calculations)
                    if problem:
                        violations[problem] = violations.get(problem, 0) + 1
                        continue
                    moistures = [prediction.moisture for _, prediction in calculations]
                    rank, secondary = _rank(nominal, min(moistures), max(moistures), mass_index, target, case.target)
                    score = (rank, *secondary)
                    if best_rank is None or score < best_rank:
                        best = (settings, calculations)
                        best_rank = score

    if best is None:
        reasons = list(sorted(violations, key=violations.get, reverse=True))
        if not robust_possible:
            reasons.insert(
                0, f"Верхней границе входной пробы нужен съём {highest_inlet - target[1]:.2f} п. п. "
                f"при пределе {drop_limit:g} п. п. за проход",
            )
        return _base_result(case, "Допустимый режим для этой партии не найден", notes=reasons)
    else:
        settings, calculated = best
        status = (
            "Цель достигается во всём проверенном диапазоне" if best_rank[0] == 0 else
            "Номинальное попадание" if best_rank[0] == 1 else
            "За один проход цель недостижима"
        )
        notes = []
        if not robust_possible:
            notes.append(
                f"Верхней границе входной пробы нужен съём {highest_inlet - target[1]:.2f} п. п. "
                f"при пределе {drop_limit:g} п. п. за проход"
            )
        if best_rank[0] == 2:
            notes.append(f"Проверенные варианты дают {reachable_low:.2f}–{reachable_high:.2f} % по центральной пробе")
            notes.append("Показаны ближайшие допустимые уставки. Следующий проход рассчитывается после новой пробы")
            notes.extend(sorted(violations, key=violations.get, reverse=True)[:2])
        if case.limits["max_drop"] is None:
            notes.append("Уточните предел съёма влаги для этой партии перед применением")
        if best_rank[0] < 2:
            if case.limits["max_drop"] is None:
                status = "Предварительный прогноз. Требуется предел влагосъёма"
            elif case.chosen_pressure is not None and _pressure_for(case, settings) is None and not (
                case.limits["pressure_min_kpa"] <= case.chosen_pressure <= case.limits["pressure_max_kpa"]
            ):
                status = "Предварительный прогноз. Требуется проверка давления"
        result = _complete(case, settings, calculated, status, notes=notes)
        result.update(reachable_low=reachable_low, reachable_high=reachable_high)
        return result


def _rank(prediction, low, high, mass_index, target, center):
    """Ранжирует попадание диапазона, номинальное попадание и ближайший выход."""
    error = abs(prediction.moisture - center)
    if target[0] - _SLIDER_EPS <= low and high <= target[1] + _SLIDER_EPS:
        return 0, (-mass_index, error, prediction.heating_kw)
    if _hit(prediction, target):
        return 1, (-mass_index, error, prediction.heating_kw)
    # Если цель недостижима, сначала минимизируем отклонение влажности.
    return 2, (error, -mass_index, prediction.heating_kw)


def _could_improve(best, mass_index, error, almost_hits, moisture_low, moisture_high, target):
    # Уточняем положения рядом с границей допуска или численно близким
    # конкурентом перед сравнением итоговых баллов.
    margin = _COARSE_MOISTURE_MARGIN
    almost_robust = target[0] - margin <= moisture_low and moisture_high <= target[1] + margin
    if best[0] == 2:
        return almost_hits or error <= best[1] + margin
    if best[0] == 1 and almost_robust:
        return True
    plausible = almost_robust if best[0] == 0 else almost_hits
    if not plausible or mass_index < -best[1] - _SLIDER_EPS:
        return False
    return mass_index > -best[1] + _SLIDER_EPS or error <= best[2] + margin


def _with_speed_scale(inputs, calculate):
    """Использует активную шкалу или показывает расчёты по двум источникам скорости."""
    passport = catalog.model_for(inputs.get("machine_model", ""))
    explicit = inputs.get("max_speed_mh") not in (None, "")
    result = calculate(inputs)
    if explicit:
        result["speed_scale_source"] = "Активная шкала экземпляра"
        return result
    if passport.max_speed_mh is None and passport.counter:
        result["speed_scale_source"] = catalog.COUNTER_SOURCE
        return result
    result["speed_scale_source"] = passport.source
    if not passport.counter or passport.max_speed_mh == passport.counter.max_speed_mh:
        return result

    counter_speed = passport.counter.max_speed_mh
    alternative = calculate({**inputs, "max_speed_mh": counter_speed})
    result["alternative"] = {
        "speed_scale_source": catalog.COUNTER_SOURCE,
        **{
            key: alternative.get(key)
            for key in ("status", "max_speed_mh", "speed_mh", "settings", "moisture_out",
                        "moisture_low", "moisture_high", "throughput")
        },
    }
    result["conditional_on_speed_scale"] = True
    result["status"] += ". Активная шкала требует уточнения"
    notes = [
        f"Указаны две возможные скорости при 100 %. Основной расчёт использует паспортные "
        f"{passport.max_speed_mh:g} м/ч. Уточните активную шкалу привода экземпляра",
    ]
    setting = alternative["settings"].get("speed_pct")
    moisture, throughput = alternative["moisture_out"], alternative["throughput"]
    parts = []
    if setting is not None:
        parts.append(f"транспортёр {setting:g} %")
    if moisture is not None:
        parts.append(f"влажность на выходе {moisture:.2f} %")
    if throughput is not None:
        parts.append(f"подача на входе {throughput:.2f} т/ч")
    if parts:
        summary = ", ".join(part.replace(".", ",") for part in parts)
        notes.append(f"Расчёт по шкале счётчика {counter_speed:g} м/ч даёт {summary}")
    else:
        notes.append(f"Расчёт по шкале счётчика {counter_speed:g} м/ч. {alternative['status']}")
    result["notes"][:0] = notes
    return result
