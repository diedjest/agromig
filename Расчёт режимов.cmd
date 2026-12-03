@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" -m agromig advisor
) else (
  python -m agromig advisor
  if errorlevel 1 pause
)
