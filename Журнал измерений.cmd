@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" -m agromig journal
) else (
  python -m agromig journal
  if errorlevel 1 pause
)
