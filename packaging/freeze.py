"""Build two standalone Windows executables from the same desktop package."""

import os
import platform
import sys
from pathlib import Path

from PyInstaller.__main__ import run


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "pyinstaller"
DIST = ROOT / "dist" / "windows-x64"


def main():
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise SystemExit("Для сборки требуется 64-разрядный Python для Windows.")

    os.chdir(ROOT)
    os.environ.setdefault("PYINSTALLER_CONFIG_DIR", str(BUILD / "cache"))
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
            "--add-data", f"{ROOT / 'agromig' / 'migrations'}:agromig/migrations",
            str(ROOT / "packaging" / entry_point),
        ])
    print(f"Готовые программы: {DIST}")


if __name__ == "__main__":
    main()
