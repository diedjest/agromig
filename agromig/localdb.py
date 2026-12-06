"""Локальный PostgreSQL для первого запуска; существующий сервер задаётся через DSN."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from uuid import uuid4

from psycopg2.extensions import make_dsn


def data_home():
    if os.environ.get("AGROMIG_DATA_DIR"):
        return Path(os.environ["AGROMIG_DATA_DIR"]).expanduser().resolve()
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    return base / "Agromig" / "PostgreSQL"


def _bin_dir():
    locations = []
    if os.environ.get("AGROMIG_PG_BIN"):
        locations.append(Path(os.environ["AGROMIG_PG_BIN"]))
    executable = shutil.which("pg_ctl")
    if executable:
        locations.append(Path(executable).parent)
    roots = [Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "PostgreSQL",
             Path("/usr/lib/postgresql")]
    for root in roots:
        if root.is_dir():
            versions = (p for p in root.iterdir() if p.name.isdigit())
            locations.extend(p / "bin" for p in sorted(versions, key=lambda p: int(p.name), reverse=True))
    for directory in locations:
        if (directory / ("initdb.exe" if os.name == "nt" else "initdb")).is_file():
            return directory
    raise RuntimeError("Установите сервер PostgreSQL или укажите адрес действующей базы в AGROMIG_DSN.")


@contextmanager
def _startup_lock(home):
    """Одновременно создавать или запускать одну локальную базу может только один процесс."""
    with (home / "startup.lock").open("a+b") as lock:
        lock.seek(0, 2)
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            deadline = time.monotonic() + 90
            while True:
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Другое окно продолжает запуск базы. Повторите попытку.")
                    time.sleep(.2)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _command(directory, name, *args, check=True):
    binary = directory / (name + ".exe" if os.name == "nt" else name)
    # Сервер продолжает жить после pg_ctl. Унаследованный дескриптор pipe
    # иначе задерживает первый запуск окна до завершения самого сервера.
    with tempfile.TemporaryFile() as output:
        proc = subprocess.run([str(binary), *map(str, args)], stdin=subprocess.DEVNULL,
                              stdout=output, stderr=subprocess.STDOUT, timeout=100,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if check and proc.returncode:
            output.seek(0)
            message = output.read().decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Ошибка запуска PostgreSQL ({name}). {message[-900:]}")
    return proc.returncode


def local_dsn(home=None):
    """Подготавливает локальный сервер и возвращает параметры подключения для обоих приложений."""
    home = Path(home or data_home())
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    binary = _bin_dir()
    cluster = home / "cluster"
    settings_path = home / "connection.json"
    with _startup_lock(home):
        if not settings_path.exists():
            # Сохраняем порт и учётные данные при первом запуске. Второе окно прочитает тот же файл.
            if cluster.exists():
                raise RuntimeError("В каталоге уже есть база без файла подключения. Проверьте AGROMIG_DATA_DIR.")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            config = {"host": "127.0.0.1", "port": port, "dbname": "postgres",
                      "user": "mig_local", "password": secrets.token_urlsafe(32)}
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=home, delete=False) as file:
                json.dump(config, file)
                pending = file.name
            os.replace(pending, settings_path)
        config = json.loads(settings_path.read_text(encoding="utf-8"))
        if not (cluster / "PG_VERSION").exists():
            stage = home / f"init-{uuid4().hex}"
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=home, delete=False) as file:
                file.write(config["password"] + "\n")
                pwfile = Path(file.name)
            try:
                _command(binary, "initdb", "-D", stage, "-U", config["user"], "--encoding=UTF8",
                         "--locale=C", "--auth=scram-sha-256", f"--pwfile={pwfile}")
                stage.rename(cluster)
            finally:
                pwfile.unlink(missing_ok=True)
        if _command(binary, "pg_ctl", "-D", cluster, "status", check=False):
            _command(binary, "pg_ctl", "-D", cluster, "-l", home / "postgres.log", "-w", "-t", "45",
                     "-o", f"-p {int(config['port'])} -h 127.0.0.1", "start")
    return make_dsn(**config)


def stop_local(home=None):
    """Останавливает экземпляр PostgreSQL из указанного каталога данных приложения."""
    home = Path(home or data_home())
    cluster = home / "cluster"
    if not (cluster / "PG_VERSION").is_file():
        return
    binary = _bin_dir()
    with _startup_lock(home):
        if _command(binary, "pg_ctl", "-D", cluster, "status", check=False) == 0:
            _command(binary, "pg_ctl", "-D", cluster, "-m", "fast", "-w", "stop")
