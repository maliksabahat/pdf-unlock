@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
)

".venv\Scripts\python.exe" -m pip install -r requirements-build.txt
".venv\Scripts\pyinstaller.exe" --noconfirm --clean --onefile --name "PDF-Unlock" --add-data "templates;templates" --add-data "static;static" app.py

echo.
echo Done: dist\PDF-Unlock.exe
echo Ye exe chala kar browser automatically khul jayega.
pause
