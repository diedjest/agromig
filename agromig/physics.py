"""Тепло- и массообмен в установившемся проходе через сушилку."""

from dataclasses import dataclass
from math import ceil, exp, expm1, isfinite, log


_WATER_CP = 4.186
_DRY_AIR_CP = 1.006
_VAPOR_CP = 1.86
_WATER_LATENT_HEAT = 2501.0
_AIR_GAS_CONSTANT = 0.287042


@dataclass(frozen=True)
class Air:
    temperature_c: float
    humidity_ratio: float
    pressure_kpa: float

    @property
    def enthalpy(self) -> float:
        return air_enthalpy(self.temperature_c, self.humidity_ratio)

    @property
    def dry_density(self) -> float:
        return self.pressure_kpa / (
            _AIR_GAS_CONSTANT * (self.temperature_c + 273.15)
            * (1 + 1.607858 * self.humidity_ratio)
        )


@dataclass(frozen=True)
class Grain:
    dry_basis: float
    temperature_c: float

    @classmethod
    def from_percent(cls, moisture_pct: float, temperature_c: float) -> "Grain":
        return cls(moisture_pct / (100 - moisture_pct), temperature_c)

    @property
    def moisture_pct(self) -> float:
        return 100 * self.dry_basis / (1 + self.dry_basis)


@dataclass(frozen=True)
class Isotherm:
    key: str
    label: str
    a: float
    b: float
    c: float
    source: str
    dry_heat_capacity: float = 1.4


@dataclass(frozen=True)
class ZoneTransfer:
    grain: Grain
    exhaust_humidity: float
    exhaust_enthalpy: float
    peak_c: float


def saturation_pressure(temperature_c: float) -> float:
    """Давление насыщения по ASHRAE в кПа, отдельно над льдом и водой."""
    kelvin = temperature_c + 273.15
    kelvin_2 = kelvin * kelvin
    if temperature_c <= 0.01:
        ln_p = (
            -5674.5359 / kelvin + 6.3925247 - 0.009677843 * kelvin
            + kelvin_2 * (0.00000062215701 + kelvin * (2.0747825e-9 - 9.484024e-13 * kelvin))
            + 4.1635019 * log(kelvin)
        )
    else:
        ln_p = (
            -5800.2206 / kelvin + 1.3914993 - 0.048640239 * kelvin
            + kelvin_2 * (0.000041764768 - 0.000000014452093 * kelvin)
            + 6.5459673 * log(kelvin)
        )
    return exp(ln_p) / 1000


def humidity_ratio(vapor_pressure: float, pressure: float) -> float:
    if not 0 <= vapor_pressure < pressure:
        raise ValueError("Давление водяного пара выходит за границы расчёта")
    return 0.621945 * vapor_pressure / (pressure - vapor_pressure)


def air_enthalpy(temperature_c: float, water: float) -> float:
    return _DRY_AIR_CP * temperature_c + water * (_WATER_LATENT_HEAT + _VAPOR_CP * temperature_c)


def outside_air(temperature_c: float, humidity_pct: float, pressure_kpa: float) -> Air:
    vapor_pressure = humidity_pct / 100 * saturation_pressure(temperature_c)
    return Air(temperature_c, humidity_ratio(vapor_pressure, pressure_kpa), pressure_kpa)


def integrate_zone(
    inlet: Grain,
    air: Air,
    dry_air_kg_h: float,
    dry_grain_kg_h: float,
    duration_h: float,
    isotherm: Isotherm,
    exchange_k: float,
    *,
    precise: bool,
) -> ZoneTransfer:
    """Интегрирует балансы (2) и восстанавливает состояние выхлопа."""
    if dry_air_kg_h == 0:
        return ZoneTransfer(inlet, air.humidity_ratio, air.enthalpy, inlet.temperature_c)

    dry_resident_mass = dry_grain_kg_h * duration_h
    fraction = -expm1(-exchange_k * dry_resident_mass / dry_air_kg_h)
    contact = fraction * dry_air_kg_h / dry_resident_mass
    air_cp = _DRY_AIR_CP + _VAPOR_CP * air.humidity_ratio
    source_pressure = air.pressure_kpa
    air_water = air.humidity_ratio
    air_temp = air.temperature_c
    coef_a, coef_b, coef_c = isotherm.a, isotherm.b, isotherm.c
    solid_cp = isotherm.dry_heat_capacity
    water_cp = _WATER_CP
    latent_slope = _VAPOR_CP - _WATER_CP

    def slope(w: float, temp: float) -> tuple[float, float]:
        if temp <= -coef_c:
            raise ValueError("Температура зерна ниже области формулы изотермы")
        # Отрицательный промежуточный шаг исправляется уменьшением шага.
        if w < 0 or not -100 <= temp <= 200:
            raise ArithmeticError
        saturation = -expm1(-coef_a * (temp + coef_c) * (100 * w) ** coef_b)
        vapor_pressure = saturation * saturation_pressure(temp)
        if vapor_pressure >= source_pressure:
            raise ArithmeticError
        delta = 0.621945 * vapor_pressure / (source_pressure - vapor_pressure) - air_water
        latent = _WATER_LATENT_HEAT + latent_slope * temp
        return (
            -contact * delta,
            contact * (air_cp * (air_temp - temp) - latent * delta) / (solid_cp + water_cp * w),
        )

    def step(w: float, t: float, h: float) -> tuple[float, float]:
        aw, at = slope(w, t)
        bw, bt = slope(w + h * aw / 2, t + h * at / 2)
        cw, ct = slope(w + h * bw / 2, t + h * bt / 2)
        dw, dt = slope(w + h * cw, t + h * ct)
        return (
            w + h * (aw + 2 * bw + 2 * cw + dw) / 6,
            t + h * (at + 2 * bt + 2 * ct + dt) / 6,
        )

    water, temp = inlet.dry_basis, inlet.temperature_c
    peak = temp
    # Масштаб времени учитывает контакт и температуру агента. При длинных
    # участках интегрирование завершается после установления равновесия.
    interval = 0.065 if precise else 0.32
    steps = max(3, ceil(duration_h * max(1.0, contact) / interval))
    h = duration_h / steps
    elapsed = 0.0
    while elapsed < duration_h:
        remaining = duration_h - elapsed
        trial = min(h, remaining)
        try:
            new_w, new_t = step(water, temp, trial)
            if new_w < 0 or not isfinite(new_t):
                raise ArithmeticError
        except ArithmeticError:
            h = trial / 2
            if h < 1e-8:
                raise ValueError("Не удалось вычислить баланс в рабочей зоне") from None
            continue
        peak = max(peak, new_t)
        if abs(new_w - water) < 1e-11 and abs(new_t - temp) < 1e-8:
            break
        water, temp = new_w, new_t
        elapsed += trial

    ratio = dry_grain_kg_h / dry_air_kg_h
    grain_heat_in = (solid_cp + water_cp * inlet.dry_basis) * inlet.temperature_c
    grain_heat_out = (solid_cp + water_cp * water) * temp
    return ZoneTransfer(
        Grain(water, temp),
        air_water + ratio * (inlet.dry_basis - water),
        air.enthalpy + ratio * (grain_heat_in - grain_heat_out),
        peak,
    )
