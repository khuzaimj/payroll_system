# Step 9.6 — Testing checklist

This build environment is Linux with no display, so the checklist from
the Phase 9 plan splits into two groups: what's already been verified
here, and what still needs a few minutes on an actual Windows PC before
this ships. **Nothing below is a "trust me, it'll work" — everything in
the first group was actually run and observed, including one real bug
it caught (see note under the first item).**

## ⚠️ Known gaps this checklist already caught

**`collect_submodules()` on local (non-pip) packages needs the project
root on `sys.path` at spec-parse time.** `desktop_app/PayrollSystem.spec`
calls `collect_submodules('attendance')` to bundle all of the `attendance`
app's modules -- but `pyinstaller` is a normal installed console-script,
not `python -c "..."`, so the project root isn't on `sys.path` just
because the build is run from there. `collect_submodules()` against a
package it can't import returns `[]` silently -- no error, no build-log
warning, nothing. The result: `attendance.urls`, `.admin`, `.apps`,
`.management.*`, `.migrations.*`, and `.tests` were silently missing
from every frozen build this whole phase, and it only didn't show up
sooner because `.forms`/`.models`/`.payroll`/`.views` happened to get
bundled anyway via genuine static analysis of `launcher.py`'s real
import chain -- `.urls` never had that path in. Showed up as
`ModuleNotFoundError: No module named 'payroll_system.urls'` (Django's
`ROOT_URLCONF`, also dynamically imported by string) on literally every
request. Fixed by inserting `PROJECT_ROOT` onto `sys.path` before any
`collect_submodules()` call targeting a local package. If a future spec
change adds another `collect_submodules()` call for a project-local
package, make sure it comes after that `sys.path.insert`, not before.

**Windows has no system IANA timezone database** (Linux/macOS both do).
Anything that touches `zoneinfo` -- Django's own `TIME_ZONE` handling,
or, as happened here, a dependency doing it internally (`xhtml2pdf` →
`pyhanko` hardcodes a timezone lookup at import time) -- crashes on
Windows unless the `tzdata` PyPI package is installed and bundled.
This showed up as a plain "Internal Server Error" on every page after
a real Windows install, and could **not** have been caught by testing
on this (Linux) dev environment, since Linux papers over a missing
`tzdata` package with its own system database. Fixed by adding
`tzdata` to `requirements.txt` and to the PyInstaller spec's
`hiddenimports`/`datas`; reproduced and confirmed fixed by running with
`PYTHONTZPATH` pointed at nothing to simulate Windows' lack of a system
database. See the CHANGELOG entry for the full trace.

If a future dependency update introduces another module that does
something timezone-related at import time, the same failure mode could
resurface -- worth keeping the `PYTHONTZPATH=` reproduction trick in
mind rather than assuming "it worked in dev" means it'll work on
Windows.

## ✅ Verified in this environment

- **`collectstatic` in packaged mode** (`PAYROLL_DESKTOP_MODE=1`) —
  runs clean, 130 static files copied and whitenoise-post-processed.
- **`migrate` against a fresh `DATA_DIR`** — all migrations apply in
  order against an empty folder, `db.sqlite3` and `config.ini` both get
  created exactly where `desktop_config.py` says they should.
- **The real Django app served through `waitress` with `DEBUG=False`**
  — `/` redirects correctly (first-run setup vs. admin), `/setup/`
  renders, static files 200 through whitenoise, all against the actual
  WSGI app (not a dev-server stand-in).
- **A full PyInstaller build from `desktop_app/PayrollSystem.spec`** —
  ran the real spec end-to-end. This is a Linux ELF, not a Windows
  `.exe` (PyInstaller doesn't cross-compile), so it can't stand in for
  Step 9.4's "clean Windows machine" test — but it did catch a real
  packaging bug: `whitenoise.storage` (the `STORAGES` backend Step 9.2
  configures) wasn't being pulled in by the original hidden-imports
  list, and the frozen build crashed on startup with
  `ModuleNotFoundError: No module named 'whitenoise.storage'`. Fixed by
  collecting all of `whitenoise`'s submodules instead of naming
  individual ones — confirmed fixed by rebuilding and rerunning.
- **The fixed frozen build, run for real** — migrations applied, daily
  backup ran (`backups/` + `db-<date>.sqlite3` created), `waitress`
  served the real app (verified `/`, `/setup/`, and a static file all
  responded correctly while the process was up), and it only stopped at
  `pywebview`'s window step — which failed for the expected reason
  (`No module named 'gi'` / `'qtpy'`, i.e. no GTK or Qt installed on
  this Linux box), not a packaging bug. On the real Windows target,
  `pywebview` uses the WebView2/WinForms backend instead, which this
  environment can't exercise at all.

## ⬜ Needs a real Windows machine (ideally one without Python installed)

These are the parts that, by definition, only a native Windows GUI
session can actually confirm:

- [ ] Run `desktop_app\build_windows.bat` on Windows, confirm it
      produces `dist\PayrollSystem\PayrollSystem.exe`.
- [ ] Copy just `dist\PayrollSystem\` to a clean Windows machine (no
      Python), double-click `PayrollSystem.exe`, confirm it opens a
      window with no console flashing up first.
- [ ] Complete first-run setup (create the admin account), confirm it
      only appears once — reopen the app and confirm it goes straight
      to `/admin/`.
- [ ] Enter a day's attendance, run a month's payroll from the in-app
      button (Step 9.1), download a payslip and a CSV — all inside the
      window, no browser involved anywhere.
- [ ] Close the app, check Task Manager for a leftover `PayrollSystem`
      or `python` process still running.
- [ ] Reopen the app, confirm all the data from before is still there,
      and that `C:\ProgramData\PayrollSystem\` now has `db.sqlite3`,
      `config.ini`, and a `backups\` folder with today's copy in it.
- [ ] Run `desktop_app\PayrollSystemSetup.iss` through Inno Setup
      (Step 9.5), install the resulting `PayrollSystemSetup.exe` on a
      clean machine, confirm: Start Menu entry exists, optional Desktop
      icon works if checked, "Uninstall" shows up correctly in
      Add/Remove Programs, and SmartScreen's "unrecognized publisher"
      warning appears exactly once and is click-through-able (expected
      — see the note in Step 9.5 of the plan about code signing).
  - [ ] Uninstall, confirm `C:\ProgramData\PayrollSystem\` (and its
        data) is left alone — only the Program Files install is
        removed.
- [ ] Simulate an update: install a newer build over the old one (just
      re-run `PayrollSystemSetup.exe`), confirm existing data in
      `ProgramData` survives untouched.

None of these require any code changes to run — they're purely a
"does this behave as designed on the real target" pass.
