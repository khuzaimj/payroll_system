# -*- mode: python ; coding: utf-8 -*-
"""
Step 9.4 -- PyInstaller build spec.

Builds a "onedir" bundle (a folder containing PayrollSystem.exe plus its
supporting files) rather than a single-file exe -- onedir starts almost
instantly, where a single-file build has to silently unpack itself to a
temp folder on every launch, adding a few seconds' delay each time.

Run from the `payroll_system/` project root (not from inside desktop_app/),
via build_windows.bat, which does the two required steps in order:
    1. python manage.py collectstatic --noinput   (whitenoise needs this)
    2. pyinstaller desktop_app/PayrollSystem.spec

This file must be run through PyInstaller on Windows itself -- it
produces a Windows .exe and cannot be cross-built from Linux/macOS.
"""
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# PyInstaller resolves script/data paths in a .spec file relative to the
# spec file's own location, not the caller's cwd -- SPECPATH is a name
# PyInstaller injects into this file's globals at exec time for exactly
# that reason. Deriving PROJECT_ROOT from it (rather than Path.cwd())
# means this build works the same whether it's invoked from the project
# root (as build_windows.bat does) or by pointing PyInstaller straight
# at this file from elsewhere.
PROJECT_ROOT = Path(SPECPATH).resolve().parent  # desktop_app/ -> project root

# IMPORTANT: collect_submodules('attendance') below needs to actually
# `import attendance` to walk its submodules -- but the `pyinstaller`
# command is a normal installed console-script, so PROJECT_ROOT is NOT
# on sys.path just because we're running this from the project root.
# Unlike `python -c "..."` (which puts cwd on sys.path automatically),
# this silently fails and collect_submodules() quietly returns an empty
# list rather than raising -- no error, no warning, nothing in the build
# log. That's exactly what happened here: attendance.urls (and several
# others) were missing from the frozen build despite this spec "asking"
# for them, purely because of this. Fix: put PROJECT_ROOT on sys.path
# ourselves before calling collect_submodules() on any local package.
sys.path.insert(0, str(PROJECT_ROOT))

block_cipher = None

# --- Data files ---------------------------------------------------------
# Anything the running app reads off disk at runtime (not just imports)
# has to be listed explicitly -- PyInstaller only follows Python imports
# automatically, not template/static lookups.
datas = [
    # Django app templates (attendance/templates/**) -- APP_DIRS template
    # loading walks the filesystem at runtime, so these must ship as data,
    # not get compiled in.
    (str(PROJECT_ROOT / 'attendance' / 'templates'), 'attendance/templates'),
    # collectstatic output (admin CSS/JS + whitenoise's compressed/hashed
    # copies) -- build_windows.bat runs collectstatic before this spec,
    # so this directory must exist by the time PyInstaller runs.
    (str(PROJECT_ROOT / 'staticfiles'), 'staticfiles'),
    # App icon, used by the pywebview window itself (see launcher.py).
    (str(PROJECT_ROOT / 'desktop_app' / 'assets' / 'icon.png'), 'desktop_app/assets'),
]

# django.contrib.admin and django-import-export both ship their own
# templates/static as package data (not under attendance/) -- collect
# those the generic way rather than hand-listing every file.
datas += collect_data_files('django.contrib.admin')
datas += collect_data_files('django.contrib.admin.templates', include_py_files=False)
datas += collect_data_files('import_export')
datas += collect_data_files('xhtml2pdf')
datas += collect_data_files('reportlab')  # xhtml2pdf's PDF backend needs its font/afm data
datas += collect_data_files('tzdata')  # the actual IANA tz database files -- see requirements.txt note on why this is required on Windows

# --- Hidden imports ------------------------------------------------------
# PyInstaller's static analysis can't see Django's INSTALLED_APPS-driven
# imports, management-command autodiscovery, or WSGI-server plugin
# loading, so these need to be named explicitly or the exe will crash on
# first launch with a "No module named ..." instead of failing at build
# time where it's easy to catch.
hiddenimports = (
    collect_submodules('django.contrib.admin')
    + collect_submodules('django.contrib.auth')
    + collect_submodules('django.contrib.sessions')
    + collect_submodules('django.contrib.messages')
    + collect_submodules('django.contrib.staticfiles')
    + collect_submodules('attendance')
    + collect_submodules('attendance.management.commands')
    + collect_submodules('import_export')
    + collect_submodules('xhtml2pdf')
    + collect_submodules('whitenoise')
    + collect_submodules('reportlab')  # xhtml2pdf pulls in reportlab.graphics.barcode, which dynamically imports its submodules (e.g. code128) via exec() -- collect_data_files alone doesn't catch this, only collect_submodules does
    + [
        'waitress',
        'webview',
        'webview.platforms.winforms',
        'webview.platforms.edgechromium',
        'sqlite3',
        'tzdata',
        'payroll_system.settings',
        'payroll_system.desktop_config',
        'payroll_system.urls',
        'payroll_system.wsgi',
    ]
)

a = Analysis(
    ['launcher.py'],
    pathex=[str(PROJECT_ROOT), str(PROJECT_ROOT / 'desktop_app')],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'test', 'unittest'],
    noarchive=False,
    cipher=block_cipher,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PayrollSystem',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # Step 9.0/9.3: no console window -- this is the whole point
    icon=str(PROJECT_ROOT / 'desktop_app' / 'assets' / 'icon.ico'),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='PayrollSystem',  # -> dist/PayrollSystem/ (onedir, per Step 9.4)
)
