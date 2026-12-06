"""Паспорта МИГ, технологические правила РЭ и свойства культур."""

from dataclasses import dataclass
from math import nextafter

from .physics import Isotherm


PASSPORT_VERSION = "Технические характеристики МИГ, лист 1, строки 2–12"
COUNTER_SOURCE = "Таблица для счётчика МИГ, строки 4–9"
RULES_VERSION = "МИГ.00.00.000 РЭ от 15.09.2024"
KINETICS_VERSION = "Хендерсон / исходный коэффициент контакта 8,670, 2026-12-02"
PURPOSES = ("Пищевое", "Семенное", "Фуражное", "Не указано")
USES = ("", "На помол", "На солод", "Для масла")


@dataclass(frozen=True)
class Zone:
    """Рабочая зона, её длина в метрах и номинальный расход воздуха в м³/ч."""

    label: str
    length_m: float
    nominal_air_m3h: float
    cooling: bool = False


@dataclass(frozen=True)
class Counter:
    """Геометрия и максимальная скорость из настроек счётчика СП310."""

    width_m: float
    max_speed_mh: float
    chain_m: float


@dataclass(frozen=True)
class Passport:
    """Доступные паспортные данные. Для неполных паспортов зоны могут отсутствовать."""

    code: str
    source: str
    width_m: float | None = None
    max_speed_mh: float | None = None
    chain_m: float | None = None
    power_kw: float | None = None
    zones: tuple[Zone, ...] = ()
    counter: Counter | None = None
    parent_code: str | None = None
    production_points: tuple[tuple[str, float | None, float | None, float], ...] = ()


def _passport(code, width, hot, hot_flow, cool, cool_flow, speed, chain, power, second=None):
    """Создаёт зоны в порядке движения зерна и включает досушку при наличии данных."""
    zones = (Zone("Сушка", hot, hot_flow),)
    if second is not None:
        zones += (Zone("Досушка", *second),)
    zones += (Zone("Охлаждение", cool, cool_flow, True),)
    return Passport(
        code, PASSPORT_VERSION, width, speed, chain, power, zones,
    )


_WHEAT_POINT = ("Пшеница", 5.0, 125.0, 5.0)
_A_POINTS = (
    _WHEAT_POINT,
    ("Кукуруза", 5.0, 110.0, 3.0),
    ("Рапс", 5.0, 70.0, 2.0),
    ("Подсолнечник", 5.0, 70.0, 2.0),
)

MODELS = {
    "A": Passport("A", "Каталог АГРОМИГ, МИГ А", production_points=_A_POINTS),
    "B": _passport("B", 2.0, 7.620, 32000, 2.550, 17000, 72, 21, 850),
    "C": _passport("C", 2.51, 8.280, 36000, 2.550, 17000, 72, 21, 850),
    "D": _passport("D", 2.51, 9.365, 64000, 3.815, 17000, 72, 21, 850),
    "E": Passport(
        "E", "Каталог АГРОМИГ, таблица МИГ, стр. 58",
        production_points=(("Пшеница", None, None, 18.0),),
    ),
    "F": _passport("F", 3.014, 12.200, 88000, 4.690, 34000, 78, 23.5, 1700),
    "H": _passport("H", 3.450, 10.440, 90000, 5.0, 56000, 78, 27, 1700),
    "I": _passport("I", 3.014, 15.500, 100000, 5.115, 56000, 78, 30, 2400),
    "J": _passport("J", 3.450, 15.500, 116000, 5.115, 68000, 78, 30, 2400),
    "K": _passport("K", 3.450, 16.135, 130000, 6.355, 68000, 72, 32.5, 3000),
    "L": _passport("L", 3.450, 21.105, 160000, 6.385, 94000, 96, 37, 4200),
    "M": _passport("M", 3.450, 26.100, 180000, 8.930, 94000, 96, 45, 4200),
    "N": _passport("N", 3.450, 23.340, 180000, 11.360, 94000, 138, 58, 6400, (12.480, 55000)),
}

# Явно связанные марки используют зоны буквенной модели. Параметры счётчика
# сохраняются отдельно, чтобы показать расхождение шкал при неизвестной калибровке.
for _code, _width, _speed, _chain in (
    ("6", 2, 72, 20), ("8", 2.5, 72, 20), ("12(D)", 2.5, 72, 21),
    ("15", 3.1, 72, 23.5), ("18(F)", 3.1, 78, 23.5), ("24(H)", 3.5, 78, 27),
    ("30(I)", 3.1, 78, 30), ("35(J)", 3.5, 72, 30), ("40(K)", 3.5, 72, 32.5),
    ("48(L)", 3.5, 96, 37), ("60(M)", 3.5, 96, 45), ("80", 3.5, 96, 58),
):
    _counter = Counter(_width, _speed, _chain)
    _parent = MODELS.get(_code.split("(")[1][:-1]) if "(" in _code else None
    if _parent:
        MODELS[_code] = Passport(
            _code, _parent.source, _parent.width_m, _parent.max_speed_mh, _parent.chain_m,
            _parent.power_kw, _parent.zones, _counter, _parent.code,
        )
    else:
        MODELS[_code] = Passport(_code, COUNTER_SOURCE, counter=_counter)


_HENDERSON_SOURCE = "ASAE D245.6 (2007), табл. 5.6 Texas A&M"


def _isotherm(key, label, a, b, c, source=_HENDERSON_SOURCE):
    return Isotherm(key, label, a, b, c, source)


_SOFT_WHEAT = _isotherm("wheat-soft", "Мягкая", 0.000012299, 2.5558, 64.346)
_HARD_WHEAT = _isotherm("wheat-hard", "Твёрдая по структуре зерновки (hard wheat)", 0.000023007, 2.2857, 55.815)
_DURUM = _isotherm("wheat-durum", "Твёрдая (дурум)", 0.000025738, 2.2110, 70.318)
_DENT_CORN = _isotherm("corn-dent-yellow", "Зубовидная жёлтая", 0.000086541, 1.8634, 49.810)
_BARLEY = _isotherm("barley", "Типовой ячмень", 0.000022919, 2.0123, 195.267)
_SORGHUM = _isotherm("sorghum", "Типовое сорго", 0.000008532, 2.4757, 113.725)
_BEANS = _isotherm("edible-beans", "Пищевые бобы", 0.000020899, 1.8812, 254.230)
_SOY = _isotherm("soybean", "Соя", 0.000305327, 1.2164, 134.136)
_RICE = _isotherm("rough-rice", "Рис в оболочке", 0.000019187, 2.4451, 51.161)
_CANOLA = _isotherm("canola", "Канола", 0.0005056, 1.5702, 40.1204, "Applied Sciences 15(5), 2871")
_SUNFLOWER = _isotherm("sunflower", "Типовой подсолнечник", 0.00031, 1.7459, 66.603, "Aarhus University, табл. 1")


@dataclass(frozen=True)
class Crop:
    """Группа технологических правил и доступные физические профили культуры."""

    group: str
    profiles: tuple[Isotherm, ...] = ()
    small_seed: bool = False


CROPS = {
    "Пшеница": Crop("Злаковые", (_SOFT_WHEAT, _HARD_WHEAT, _DURUM)),
    "Кукуруза": Crop("Злаковые", (_DENT_CORN,)),
    "Ячмень": Crop("Злаковые", (_BARLEY,)),
    "Рапс": Crop("Масличные", (_CANOLA,), True),
    "Подсолнечник": Crop("Масличные", (_SUNFLOWER,)),
    "Овёс": Crop("Злаковые"),
    "Рожь": Crop("Злаковые"),
    "Сорго": Crop("Злаковые", (_SORGHUM,)),
    "Семена свёклы": Crop("Посевные материалы", small_seed=True),
    "Семена травы": Crop("Посевные материалы", small_seed=True),
    "Горох": Crop("Бобовые"),
    "Бобы": Crop("Бобовые", (_BEANS,)),
    "Соя": Crop("Бобовые", (_SOY,)),
    "Горчица": Crop("Масличные", small_seed=True),
    "Просо": Crop("Злаковые", small_seed=True),
    "Гречиха": Crop("Крупяные"),
    "Рис": Crop("Злаковые", (_RICE,)),
    "Тритикале": Crop("Злаковые"),
    "Крупяные культуры": Crop("Крупяные"),
    "Бобовые": Crop("Бобовые"),
}
VARIANTS = ("", *(p.label for crop in CROPS.values() for p in crop.profiles))

_PURPOSE_ALIASES = {"пищевой": "Пищевое", "семенной": "Семенное", "фуражный": "Фуражное"}
_USE_ALIASES = {"помол": "На помол", "солод": "На солод", "масло": "Для масла"}


def model_for(value: str) -> Passport:
    """Находит паспорт по коду модели с учётом написания «МИГ» и похожих букв."""
    code = str(value).strip().upper()
    name = code.removeprefix("МИГ").removeprefix("MIG").strip(" -‑–")
    name = name.translate(str.maketrans("АВСЕНКМ", "ABCEHKM"))
    if name not in MODELS:
        raise ValueError(f"Модель сушилки «{value}» отсутствует в справочнике")
    return MODELS[name]


def crop_name(value: str) -> str:
    name = str(value).strip().casefold().replace("ё", "е")
    for known in CROPS:
        if known.casefold().replace("ё", "е") == name:
            return known
    raise ValueError(f"Культура «{value}» отсутствует в справочнике")


def purpose_name(value: str) -> str:
    name = str(value or "").strip().casefold()
    if not name:
        return "Не указано"
    if name in _PURPOSE_ALIASES:
        return _PURPOSE_ALIASES[name]
    return next((purpose for purpose in PURPOSES if purpose.casefold() == name), str(value))


def use_name(value: str) -> str:
    name = str(value or "").strip().casefold()
    if name in _USE_ALIASES:
        return _USE_ALIASES[name]
    return next((use for use in USES if use.casefold() == name), str(value))


def variants_for(crop: str) -> tuple[str, ...]:
    return ("", *(p.label for p in CROPS[crop].profiles)) if crop in CROPS else ("",)


def profile_for(crop: str, variant: str) -> Isotherm | None:
    """Выбирает изотерму по названию или идентификатору, при пустом выборе берёт первую."""
    profiles = CROPS[crop].profiles
    name = str(variant or "").strip().casefold()
    return next(
        (profile for profile in profiles if not name or name in (profile.label.casefold(), profile.key)),
        None,
    )


@dataclass(frozen=True)
class Rule:
    """Строка руководства с областью применения, ограничением и номером страницы."""

    kind: str
    low: float
    high: float
    page: int
    title: str
    crops: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    purpose: str = ""
    use: str = ""
    basis: str = ""
    above: float | None = None
    below: float | None = None

    @property
    def specificity(self) -> tuple[bool, bool, bool, bool]:
        """Приоритет от технологического применения к группе культур."""
        return bool(self.use), bool(self.crops), bool(self.purpose), bool(self.groups)

    def applies(self, crop, purpose, use, moisture) -> bool:
        """Проверяет описание партии и входную влажность в массовых процентах."""
        return (
            (not self.crops or crop in self.crops)
            and (not self.groups or CROPS[crop].group in self.groups)
            and (not self.purpose or self.purpose == purpose)
            and (not self.use or self.use == use)
            and (not self.basis or self.basis == "seed" and purpose == "Семенное"
                 or self.basis == "grain" and purpose in ("Пищевое", "Фуражное"))
            and (self.above is None or moisture >= self.above)
            and (self.below is None or moisture <= self.below)
        )


_RULES = (
    Rule("layer", 300, 350, 28, "Пшеница, влажность ниже 17 %", ("Пшеница",), below=17),
    Rule("layer", 225, 300, 28, "Пшеница, влажность выше 17 %", ("Пшеница",), above=17),
    Rule("layer", 225, 300, 28, "Ячмень", ("Ячмень",)),
    Rule("layer", 250, 350, 28, "Овёс", ("Овёс",)),
    Rule("layer", 200, 300, 28, "Рожь", ("Рожь",)),
    Rule("layer", 200, 250, 28, "Кукуруза, влажность выше 30 %", ("Кукуруза",), above=30),
    Rule("layer", 250, 350, 28, "Кукуруза, влажность ниже 30 %", ("Кукуруза",), below=30),
    Rule("layer", 175, 250, 28, "Сорго", ("Сорго",)),
    Rule("layer", 225, 300, 28, "Семена свёклы и травы", ("Семена свёклы", "Семена травы")),
    Rule("layer", 150, 175, 28, "Горох и бобы", ("Горох", "Бобы")),
    Rule("layer", 175, 225, 28, "Горчица и семена рапса", ("Горчица", "Рапс")),
    Rule("layer", 225, 300, 28, "Семена подсолнечника", ("Подсолнечник",)),
    Rule("air", 90, 110, 29, "Кормовое зерно", groups=("Злаковые", "Крупяные"), purpose="Фуражное"),
    Rule("air", 60, 72, 29, "Пшеница на помол", ("Пшеница",), use="На помол", basis="grain"),
    Rule("air", 46, 62, 29, "Солодовый ячмень", ("Ячмень",), use="На солод", basis="grain"),
    Rule("air", 46, 62, 29, "Семенное зерно ниже 20 %", groups=("Злаковые",), basis="seed", below=20),
    Rule("air", 46, 55, 29, "Семенное зерно выше 20 %", groups=("Злаковые",), basis="seed", above=20),
    Rule("air", 85, 110, 29, "Кормовая кукуруза", ("Кукуруза",), purpose="Фуражное"),
    Rule("air", 60, 68, 29, "Бобы и горох", ("Бобы", "Горох")),
    Rule("air", 43, 50, 29, "Горчица, подсолнечник и семена рапса", ("Горчица", "Подсолнечник", "Рапс")),
    Rule("air", 43, 50, 29, "Семена травы и свёклы", ("Семена травы", "Семена свёклы")),
    Rule("air", 65, 70, 29, "Рапс для масла", ("Рапс",), use="Для масла"),
    Rule("grain", 60, 75, 30, "Кормовое зерно", groups=("Злаковые", "Крупяные"), purpose="Фуражное"),
    Rule("grain", 60, 75, 30, "Кормовая кукуруза", ("Кукуруза",), purpose="Фуражное"),
    Rule("grain", 55, 55, 30, "Зерно пшеницы", ("Пшеница",), basis="grain"),
    Rule("grain", 45, 45, 30, "Пивоваренный ячмень", ("Ячмень",), use="На солод", basis="grain"),
    Rule("grain", 45, 45, 30, "Зерно проса и гречихи", ("Просо", "Гречиха"), basis="grain"),
    Rule("grain", 60, 60, 30, "Зерно ржи", ("Рожь",), basis="grain"),
    Rule("grain", 45, 45, 30, "Зерно бобовых культур", groups=("Бобовые",), basis="grain"),
    Rule("grain", 35, 35, 30, "Зерно риса", ("Рис",), basis="grain"),
    Rule("grain", 50, 50, 30, "Зерно овса", ("Овёс",), basis="grain"),
    Rule("grain", 55, 55, 30, "Подсолнечник", ("Подсолнечник",), basis="grain"),
    Rule("grain", 43, 50, 30, "Рапс для масла", ("Рапс",), use="Для масла"),
    Rule(
        "grain", 45, 45, 30, "Семена пшеницы, ячменя, ржи, овса, тритикале, подсолнечника, проса, гречихи, сорго",
        ("Пшеница", "Ячмень", "Рожь", "Овёс", "Тритикале", "Подсолнечник", "Просо", "Гречиха", "Сорго"),
        basis="seed",
    ),
    Rule("grain", 40, 40, 30, "Семена рапса и горчицы", ("Рапс", "Горчица"), basis="seed"),
    Rule("grain", 40, 40, 30, "Семена бобовых культур", groups=("Бобовые",), basis="seed"),
    Rule("grain", 43, 50, 30, "Семена травы и свёклы", ("Семена травы", "Семена свёклы")),
    Rule("grain", 40, 45, 30, "Семенное зерно ниже 20 %", groups=("Злаковые",), basis="seed", below=20),
    Rule("grain", 40, 45, 30, "Семенное зерно выше 20 %", groups=("Злаковые",), basis="seed", above=20),
    Rule("drop", 8, 8, 34, "Зерно пшеницы", ("Пшеница",), basis="grain"),
    Rule("drop", 10, 10, 34, "Зерно кукурузы", ("Кукуруза",), basis="grain"),
    Rule("drop", 5, 5, 34, "Пивоваренный ячмень", ("Ячмень",), use="На солод", basis="grain"),
    Rule("drop", 4, 4, 34, "Зерно бобовых культур", groups=("Бобовые",), basis="grain"),
    Rule("drop", 3, 3, 34, "Зерно риса", ("Рис",), basis="grain"),
    Rule("drop", 3, 3, 34, "Зерно крупяных культур", groups=("Крупяные",), basis="grain"),
    Rule("drop", 6, 6, 34, "Семена злаковых культур", groups=("Злаковые",), basis="seed"),
    Rule("drop", 4, 4, 34, "Семена гороха", ("Горох",), basis="seed"),
    Rule("drop", 3, 3, 34, "Семена риса", ("Рис",), basis="seed"),
)


def active_rules(crop, purpose, use, moisture_low, moisture_high) -> dict[str, tuple[Rule, ...]]:
    """Собирает самые конкретные применимые строки по всему диапазону пробы."""
    points = {moisture_low, moisture_high}
    # На самой границе могут подходить обе строки. Соседние представимые
    # значения позволяют проверить отдельные правила по обе стороны порога.
    for threshold in (17.0, 20.0, 30.0):
        if moisture_low <= threshold <= moisture_high:
            for point in (nextafter(threshold, 0), threshold, nextafter(threshold, 100)):
                if moisture_low <= point <= moisture_high:
                    points.add(point)
    active = {}
    for kind in ("layer", "air", "grain", "drop"):
        selected = set()
        for value in points:
            matches = [
                rule for rule in _RULES
                if rule.kind == kind and rule.applies(crop, purpose, use, value)
            ]
            if matches:
                highest = max(rule.specificity for rule in matches)
                selected.update(rule for rule in matches if rule.specificity == highest)
        active[kind] = tuple(rule for rule in _RULES if rule in selected)
    return active


def recirculation_default(crop: str) -> bool:
    """Выбирает исходное положение канала рекуперации по руководству МИГ."""
    return crop == "Кукуруза" or CROPS[crop].group == "Бобовые"
