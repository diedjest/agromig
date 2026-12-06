"""Сборка отдельных EXE для журнала и советчика из общего пакета приложений."""

import os
import platform
import sys
from importlib.util import find_spec
from pathlib import Path

from PyInstaller.__main__ import run
from PyInstaller.archive.readers import CArchiveReader


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "pyinstaller"
DIST = ROOT / "dist" / "windows-x64"
MIGRATIONS = ROOT / "agromig" / "migrations"


def verify_bundle(binary):
    """Проверяет, что в EXE попали драйвер окна Qt, русский перевод и миграции базы."""
    resources = {
        "PySide6/plugins/platforms/qwindows.dll",
        "PySide6/translations/qtbase_ru.qm",
        *(f"agromig/migrations/{migration.name}" for migration in MIGRATIONS.glob("*.sql")),
    }
    archive = CArchiveReader(str(binary))
    missing = resources - {name.replace("\\", "/") for name in archive.toc}
    if missing:
        raise SystemExit(f"{binary.name}: missing {', '.join(sorted(missing))}")


def main():
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise SystemExit("Для сборки требуется 64-разрядный Python для Windows.")

    os.chdir(ROOT)
    os.environ.setdefault("PYINSTALLER_CONFIG_DIR", str(BUILD / "cache"))
    qt_package = Path(find_spec("PySide6").origin).parent
    windows_plugin = qt_package / "plugins" / "platforms" / "qwindows.dll"
    russian_translation = qt_package / "translations" / "qtbase_ru.qm"
    for name, entry_point in (
        ("MigJournal", "journal_entry.py"),
        ("MigAdvisor", "advisor_entry.py"),
    ):
        run([
            "--onefile", "--windowed", "--noupx", "--noconfirm",
            "--name", name,
            "--paths", str(ROOT),
            "--workpath", str(BUILD),
            "--specpath", str(BUILD),
            "--distpath", str(DIST),
            "--add-data", f"{MIGRATIONS}:agromig/migrations",
            # Под Wine Qt не всегда находит оконный модуль автоматически, поэтому включаем его явно.
            "--add-binary", f"{windows_plugin}:PySide6/plugins/platforms",
            "--add-data", f"{russian_translation}:PySide6/translations",
            str(ROOT / "packaging" / entry_point),
        ])
        verify_bundle(DIST / f"{name}.exe")
    print(f"Готовые программы: {DIST}")


if __name__ == "__main__":
    main()
