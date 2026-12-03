# Сборка программ МИГ для Windows x64

Обе команды собирают два самостоятельных файла. `MigJournal.exe` открывает журнал измерений, `MigAdvisor.exe` открывает расчёт режимов. Поддерживаются Windows 11 x64 и Windows 10 x64 начиная с версии 1809. Python, библиотеки Qt и миграции базы входят в сборку. Программы подключаются к общей базе PostgreSQL через `AGROMIG_DSN` или используют установленный на компьютере PostgreSQL при первом локальном запуске. [Поддерживаемые версии Windows в Qt 6.12](https://doc.qt.io/qt-6.12/windows.html)

## Сборка в Docker

Включите режим Linux-контейнеров в Docker Desktop. Из корня проекта выполните:

```powershell
docker buildx build --platform linux/amd64 --output type=local,dest=dist/windows-x64 .
```

В контейнере Wine запускает Windows-версию Python и PyInstaller. Из конечного этапа сборки экспортируются два файла в `dist/windows-x64`. При первой сборке Docker загружает базовые образы, Wine, пакет Python и зависимости из `requirements-windows.txt`.

## Сборка в Windows

В PowerShell из корня проекта выполните:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-windows.txt
.\.venv\Scripts\python.exe -X utf8 packaging/freeze.py
```

Если уже настроено окружение `.venv` с 64-разрядным Python 3.10 или новее, используйте его. Результат появится в той же папке `dist/windows-x64`.
