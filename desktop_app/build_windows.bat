@echo off
REM Step 9.4 -- builds the onedir Windows bundle.
REM Run this from the payroll_system\ project root:
REM     desktop_app\build_windows.bat
REM
REM Must be run on Windows itself (PyInstaller does not cross-compile).
REM Assumes you're inside the project's venv with requirements.txt AND
REM pyinstaller installed (pip install -r requirements.txt pyinstaller).

setlocal enabledelayedexpansion

echo === Step 1/3: collectstatic ===
REM whitenoise (Step 9.2) serves static files from STATIC_ROOT -- this
REM has to exist and be populated *before* PyInstaller runs, since the
REM .spec file bundles staticfiles\ as a data folder.
set PAYROLL_DESKTOP_MODE=1
python manage.py collectstatic --noinput
if errorlevel 1 (
    echo collectstatic failed -- aborting build.
    exit /b 1
)

echo === Step 2/3: pyinstaller ===
REM --noconfirm overwrites a previous dist\PayrollSystem\ without asking.
REM --clean clears PyInstaller's build cache, avoiding stale-file
REM surprises after editing the spec, requirements, or app code.
python -m PyInstaller --noconfirm --clean desktop_app\PayrollSystem.spec
if errorlevel 1 (
    echo PyInstaller build failed -- aborting.
    exit /b 1
)

echo === Step 3/3: sanity check ===
if not exist dist\PayrollSystem\PayrollSystem.exe (
    echo Build finished but dist\PayrollSystem\PayrollSystem.exe is missing -- something's wrong.
    exit /b 1
)

echo.
echo Build complete: dist\PayrollSystem\PayrollSystem.exe
echo Next: run this on a clean Windows machine with no Python installed
echo (Step 9.6), or hand dist\PayrollSystem\ to Inno Setup (Step 9.5).
endlocal
