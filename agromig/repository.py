"""Общий журнал с неизменяемыми редакциями и отдельной проекцией входных проб."""
from __future__ import annotations

import hashlib
import json
import math
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import psycopg2
from psycopg2.extras import Json


class RepositoryError(ValueError):
    pass


class RevisionConflictError(RepositoryError):
    """Между открытием и сохранением карточки другое окно записало новую редакцию."""


INPUT_FIELDS = (
    "machine_model", "machine_id", "lot", "date", "run_no", "crop", "variant",
    "purpose", "use", "ambient_temp", "ambient_rh", "layer_mm", "density",
    "max_speed_mh", "atmospheric_kpa", "fan_nominal_hz", "cooling_nominal_hz", "source",
)
CHILDREN = ("samples", "readings", "intervals")


def timestamp(value):
    if not value:
        return None
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError as exc:
        raise RepositoryError("Проверьте дату и время наблюдения.") from exc
    if when.utcoffset() is None:
        raise RepositoryError("Для известного времени укажите часовой пояс площадки.")
    return when


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError) as exc:
        raise RepositoryError("Некорректный идентификатор записи.") from exc


def _number(data, key, label, low=None, high=None):
    value = data.get(key)
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RepositoryError(f"Поле «{label}» должно содержать конечное число.")
    if low is not None and value < low or high is not None and value > high:
        raise RepositoryError(f"Проверьте диапазон поля «{label}».")


def _check_run(run):
    if not all(str(run.get(k) or "").strip() for k in ("machine_id", "machine_model", "lot")):
        raise RepositoryError("Укажите экземпляр сушилки, модель и партию.")
    try:
        date.fromisoformat(run["date"])
        if int(run["run_no"]) < 1:
            raise ValueError
    except (KeyError, ValueError, TypeError) as exc:
        raise RepositoryError("Укажите дату и положительный номер прохода.") from exc
    _number(run, "ambient_rh", "Влажность воздуха", 0, 100)
    ids = set()
    sides = set()
    for sample in run.get("samples", []):
        sid = _uuid(sample.get("id") or uuid4())
        if sid in ids or sample.get("side") not in ("in", "out"):
            raise RepositoryError("Проверьте идентификатор и сторону каждой пробы.")
        sample["id"] = sid
        ids.add(sid)
        timestamp(sample.get("time"))
        _number(sample, "moisture", "Влажность зерна", 0, 100)
        _number(sample, "meter_error", "Погрешность влагомера", 0, 100)
        if sample.get("moisture") is not None:
            sides.add(sample["side"])
    for row in run.get("intervals", []):
        start, end = timestamp(row.get("start")), timestamp(row.get("end"))
        if start and end and end <= start:
            raise RepositoryError("Конец интервала должен быть позже его начала.")
    for row in run.get("readings", []):
        timestamp(row.get("time"))
    if run.get("closed"):
        return "Закрыт"
    if "out" in sides:
        return "Выходная проба внесена"
    return "Ожидает выходной пробы" if "in" in sides else "Черновик"


class Repository:
    def __init__(self, dsn):
        self.dsn = dsn

    @contextmanager
    def _transaction(self):
        """Даёт операции один курсор. При исключении PostgreSQL откатывает всю запись."""
        conn = None
        try:
            conn = psycopg2.connect(self.dsn, connect_timeout=5)
            with conn, conn.cursor() as cur:
                cur.execute("SET LOCAL search_path TO agromig_app, pg_catalog")
                yield cur
        except psycopg2.OperationalError as exc:
            raise RepositoryError("Нет соединения с PostgreSQL. Проверьте адрес базы, доступ и работу сервера.") from exc
        except psycopg2.Error as exc:
            raise RepositoryError("PostgreSQL не сохранил операцию. "
                                  + (exc.diag.message_primary or "Проверьте права и структуру базы.")) from exc
        finally:
            if conn is not None:
                conn.close()

    def initialize(self):
        """Применяет пропущенные SQL-миграции по порядку при запуске любого из окон."""
        with self._transaction() as cur:
            # При одновременном запуске журнал и советчик должны создавать таблицы по очереди.
            cur.execute("SELECT pg_advisory_xact_lock(1283350201)")
            cur.execute("SELECT to_regclass('agromig_app.schema_versions')")
            if cur.fetchone()[0] is None:
                cur.execute("CREATE SCHEMA IF NOT EXISTS agromig_app")
                cur.execute("CREATE TABLE schema_versions (version integer PRIMARY KEY)")
            cur.execute("SELECT version FROM schema_versions")
            applied = {r[0] for r in cur.fetchall()}
            migrations = sorted((Path(__file__).parent / "migrations").glob("*.sql"))
            if applied - {int(p.stem) for p in migrations}:
                raise RepositoryError("База обновлена более новой версией приложения.")
            for path in migrations:
                version = int(path.stem)
                if version not in applied:
                    cur.execute(path.read_text(encoding="utf-8"))
                    cur.execute("INSERT INTO schema_versions VALUES (%s)", (version,))

    @staticmethod
    def _read(cur, kind, record_id=None, revision=None, history=False, inputs_only=False, linked=None):
        clauses = ["d.kind=%s"]
        params = [kind]
        if not history:
            clauses.append("v.revision=d.current_revision" if revision is None else "v.revision=%s")
            if revision is not None:
                params.append(int(revision))
        if record_id is not None:
            clauses.append("d.id=%s")
            params.append(_uuid(record_id))
        if linked is not None:
            clauses.append("v.run_id=%s")
            params.append(_uuid(linked))
        header = "v.header"
        if inputs_only:
            # Даже для завершённого прохода планировщик получает только условия на входе.
            header = "jsonb_build_object(" + ",".join(f"'{k}',v.header->'{k}'" for k in INPUT_FIELDS) + ")"
        extras = []
        if kind == "run":
            for table in (("input_samples",) if inputs_only else CHILDREN):
                extras.append(f"""(SELECT COALESCE(jsonb_agg(c.data ORDER BY c.ordinal),'[]'::jsonb)
                                     FROM {table} c WHERE c.record_id=d.id AND c.revision=v.revision)""")
        columns = ["d.id::text", "v.revision", "v.saved_at", header, *extras]
        cur.execute(f"""SELECT {','.join(columns)} FROM records d JOIN revisions v ON v.record_id=d.id
                        WHERE {' AND '.join(clauses)} ORDER BY v.saved_at DESC, v.revision DESC""", params)
        records = []
        for rid, rev, saved, body, *children in cur.fetchall():
            body.update(id=rid, revision=rev, saved_at=saved.isoformat())
            body.update(zip(CHILDREN, children))
            records.append(body)
        return records

    def _one(self, cur, kind, rid, rev=None, inputs_only=False):
        rows = self._read(cur, kind, rid, rev, inputs_only=inputs_only)
        if not rows:
            raise RepositoryError("Запрошенная запись или её редакция отсутствует.")
        return rows[0]

    def _save(self, kind, data, operation_id):
        """Добавляет редакцию прохода или сценария и возвращает её вместе с номером."""
        payload = deepcopy(data)
        operation = _uuid(operation_id or uuid4())
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False,
                                            ensure_ascii=False).encode()).hexdigest()
        rid = _uuid(payload.pop("id", None) or uuid4())
        expected = int(payload.pop("revision", 0) or 0)
        payload.pop("saved_at", None)
        if kind == "run":
            payload["status"] = _check_run(payload)
        elif not isinstance(payload.get("inputs"), dict) or not isinstance(payload.get("result"), dict):
            raise RepositoryError("Для сохранения варианта требуются входные данные и расчёт.")
        with self._transaction() as cur:
            # Идентификатор операции отличает повтор той же отправки от нового редактирования.
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (operation,))
            cur.execute("SELECT record_id::text,revision,request_hash FROM revisions WHERE operation_id=%s",
                        (operation,))
            prior = cur.fetchone()
            if prior:
                if prior[2] != digest:
                    raise RepositoryError("Идентификатор повторной отправки относится к другой записи.")
                return self._one(cur, kind, prior[0], prior[1])
            cur.execute("INSERT INTO records VALUES(%s,%s,0) ON CONFLICT (id) DO NOTHING", (rid, kind))
            # Под блокировкой сверяем номер, который видел оператор, с текущим номером в базе.
            cur.execute("SELECT kind,current_revision FROM records WHERE id=%s FOR UPDATE", (rid,))
            if cur.fetchone() != (kind, expected):
                raise RevisionConflictError("Карточка уже изменена. Откройте свежую редакцию и сверьте исправления.")
            rev = expected + 1
            children = {name: payload.pop(name, []) for name in CHILDREN} if kind == "run" else {}
            source_id = source_rev = None
            if kind == "scenario" and payload.get("run_id"):
                source_id = _uuid(payload["run_id"])
                cur.execute("SELECT current_revision FROM records WHERE id=%s AND kind='run'", (source_id,))
                src = cur.fetchone()
                if not src:
                    raise RepositoryError("Проход для связи со сценарием отсутствует.")
                source_rev = int(payload.get("run_revision") or src[0])
                payload["run_revision"] = source_rev
            cur.execute("""INSERT INTO revisions(record_id,revision,operation_id,request_hash,header,run_id,run_revision)
                           VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                        (rid, rev, operation, digest, Json(payload), source_id, source_rev))
            for name, items in children.items():
                for position, item in enumerate(items):
                    if name == "samples":
                        cur.execute("INSERT INTO samples VALUES (%s,%s,%s,%s,%s,%s,%s)",
                                    (rid, rev, position, item["id"], item["side"], item.get("time") or None, Json(item)))
                    else:
                        cur.execute(f"INSERT INTO {name} VALUES (%s,%s,%s,%s)", (rid, rev, position, Json(item)))
            cur.execute("UPDATE records SET current_revision=%s WHERE id=%s", (rev, rid))
            return self._one(cur, kind, rid, rev)

    def save_run(self, run, operation_id=None):
        return self._save("run", run, operation_id)

    def save_scenario(self, scenario, operation_id=None):
        return self._save("scenario", scenario, operation_id)

    def list_runs(self):
        with self._transaction() as cur:
            return self._read(cur, "run")

    def list_input_runs(self):
        with self._transaction() as cur:
            return self._read(cur, "run", inputs_only=True)

    def get_run(self, run_id, revision=None):
        with self._transaction() as cur:
            return self._one(cur, "run", run_id, revision)

    def run_history(self, run_id):
        with self._transaction() as cur:
            return self._read(cur, "run", run_id, history=True)

    def list_scenarios(self, run_id=None):
        with self._transaction() as cur:
            return self._read(cur, "scenario", linked=run_id)

    def list_scenario_revisions(self, run_id):
        with self._transaction() as cur:
            return self._read(cur, "scenario", linked=run_id, history=True)

    def get_scenario(self, scenario_id, revision=None):
        with self._transaction() as cur:
            return self._one(cur, "scenario", scenario_id, revision)

    def scenario_history(self, scenario_id):
        with self._transaction() as cur:
            return self._read(cur, "scenario", scenario_id, history=True)

    def input_snapshot(self, run_id, revision=None, sample_id=None):
        """Собирает вход для расчёта из одной пробы. При нескольких пробах нужен её идентификатор."""
        with self._transaction() as cur:
            run = self._one(cur, "run", run_id, revision, inputs_only=True)
        samples = [s for s in run["samples"] if s.get("moisture") is not None
                   and (sample_id is None or s["id"] == sample_id)]
        if len(samples) != 1:
            raise RepositoryError("Выберите одну измеренную входную пробу.")
        sample = samples[0]
        return {**{k: run[k] for k in INPUT_FIELDS if run.get(k) is not None},
                "run_id": run_id, "run_revision": run["revision"], "sample_id": sample["id"],
                "cutoff": sample.get("time"), "moisture_in": sample["moisture"],
                "meter_error": sample.get("meter_error"), "grain_temp": sample.get("grain_temp"),
                "source": sample.get("source") or run.get("source") or "Журнал измерений"}

    def reference_snapshot(self, run_id, sample_id=None):
        from .verification import reference_snapshot
        return reference_snapshot(self, self.get_run(run_id), sample_id)

    def save_comparison(self, result):
        """Сохраняет отчёт с точными редакциями прохода и сценария; одинаковый отчёт имеет один ключ."""
        content = json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False)
        cid = str(uuid5(NAMESPACE_URL, "agromig:comparison:" + content))
        with self._transaction() as cur:
            cur.execute("""INSERT INTO comparisons
                          (id,run_id,run_revision,scenario_id,scenario_revision,inlet_id,outlet_id,result)
                          VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING""",
                        (cid, result["run_id"], result["run_revision"], result["scenario_id"],
                         result["scenario_revision"], result["inlet_id"], result["outlet_id"], Json(result)))
        return cid

    def list_comparisons(self):
        with self._transaction() as cur:
            cur.execute("SELECT result,saved_at FROM comparisons ORDER BY saved_at DESC")
            return [dict(data, saved_at=t.isoformat()) for data, t in cur.fetchall()]
