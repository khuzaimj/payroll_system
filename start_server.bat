@echo off
cd /d "%~dp0"
echo Starting Payroll System server...
echo.
start "" http://localhost:8000/attendance/daily-entry/
start "" http://localhost:8000/admin/
echo.
python manage.py runserver 0.0.0.0:8000
if errorlevel 1 (
    echo.
    echo Failed to start server. Make sure Python is installed.
    pause
)
