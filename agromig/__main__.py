import argparse
import os
import sys

from .localdb import local_dsn, stop_local
from .repository import Repository


def main(argv=None):
    """Подключает выбранное рабочее место к общей базе и запускает цикл событий Qt."""
    parser = argparse.ArgumentParser(description="Рабочие места зерносушилки МИГ")
    parser.add_argument("workplace", choices=("journal", "advisor", "stop-local"))
    args = parser.parse_args(argv)
    if args.workplace == "stop-local":
        stop_local()
        return 0
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication(sys.argv[:1])
    QLocale.setDefault(QLocale("ru_RU"))
    app.setApplicationName("Агромиг")
    app.setStyle("Fusion")
    translator = QTranslator(app)
    if translator.load("qtbase_ru", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    try:
        repo = Repository(os.environ.get("AGROMIG_DSN") or local_dsn())
        repo.initialize()
    except Exception as exc:
        QMessageBox.critical(None, "Подключение к журналу МИГ", str(exc))
        return 1
    if args.workplace == "journal":
        from .journal import JournalWindow
        window = JournalWindow(repo)
    else:
        from .advisor import AdvisorWindow
        window = AdvisorWindow(repo)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
