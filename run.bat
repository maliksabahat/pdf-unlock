@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Virtual environment bana rahe hain...
  python -m venv .venv
  if errorlevel 1 (
    echo Python install nahi mila. Pehle Python 3.10+ install karein: https://www.python.org/downloads/
    pause
    exit /b 1
  )
)

".venv\Scripts\python.exe" -m pip install -r requirements.txt
echo.
echo Server shuru ho raha hai: http://127.0.0.1:5000
echo Band karne ke liye Ctrl+C dabayein.
echo.
".venv\Scripts\python.exe" app.py
pause
