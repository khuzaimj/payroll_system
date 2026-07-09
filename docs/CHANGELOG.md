# Changelog

Everything built in this conversation, in the order it happened. Phases
1-2 (project scaffold, the four models) were already done before this
started; this covers everything since.

## Phase 3 — Data-entry interface

- **`attendance/admin.py`** *(new content)* — registered `Employee`,
  `Attendance`, `Advance`, `PayrollRun`. `AttendanceAdmin` got
  `list_editable` on in/out times, date filtering/drilldown. `PayrollRun`
  was made view/delete-only (it's generated, not hand-typed).
- **`attendance/models.py`** — added `shift_duration_hours()` (computes a
  shift's length from its start/end time, handling overnight shifts);
  `Attendance.scheduled_hours` changed to `blank=True`; `Attendance.save()`
  now auto-fills `scheduled_hours` from the employee's shift if not
  already set.
- **`attendance/forms.py`** *(new file)* — `DailyAttendanceEntryForm` +
  formset for the bulk entry screen.
- **`attendance/views.py`** *(new file)* — `daily_entry` view: one page
  listing every active employee with in/out fields for one date,
  submitted in a single batch.
- **`attendance/urls.py`** *(new file)*, **`payroll_system/urls.py`**
  *(updated)* — wired up `/attendance/daily-entry/`.
- **Templates** — `attendance/daily_entry.html` (the bulk-entry page);
  `admin/attendance/attendance/change_list.html` (adds a "Daily
  Attendance Entry" button to the admin).
- **Migration** `0002_alter_attendance_scheduled_hours`.

## Phase 4 — Payroll calculation

- **`attendance/models.py`** — `shift_duration_hours()` now returns
  `Decimal` (was `float`, to avoid rounding drift); added
  `calculate_hours_worked()` — proportional hours worked, capped at that
  day's scheduled hours (no overtime credit), overnight-aware.
  `Attendance.save()` now recomputes `hours_worked` on every save, not
  just once.
- **`attendance/management/commands/run_payroll.py`** *(new file)* — the
  `run_payroll <month>` command. Computes each employee's scheduled hours
  from the **calendar** (not from existing `Attendance` rows — see the
  design note in `README.md`, this matters for correctly counting
  genuine no-shows), from their join date onward, sums worked hours,
  computes attendance %, gross pay, deducts advances dated in that
  month, and writes/updates `PayrollRun` (safe to re-run, no duplicates).
  Supports `--include-inactive`.
- Tested by hand against a multi-employee scenario covering: perfect
  attendance, repeated absences, a late arrival, a capped overtime day, a
  mid-month joiner, an overnight-shift employee with zero attendance, an
  advance excluded because it was dated the prior month, and an inactive
  employee correctly skipped by default.

## Phase 5 — Reports and payslips

- **`requirements.txt`** — added `xhtml2pdf`.
- **`attendance/views.py`** — added `payroll_summary` (month view of every
  employee's numbers), `payslip_pdf` (renders a payslip to PDF), and
  `payroll_csv_export` (CSV download of a month's `PayrollRun` table).
- **`attendance/urls.py`** — added the three routes under `/attendance/payroll/`.
- **Templates** — `payroll_summary.html`, `payslip.html` (the printable
  payslip layout).
- **`attendance/admin.py`** — `PayrollRunAdmin` got a per-row "Download"
  payslip link and a "Payroll Summary" button; new admin template
  `admin/attendance/payrollrun/change_list.html`.
- Verified end-to-end over HTTP (login → summary page → CSV download →
  PDF download) and visually inspected the rendered payslip PDF.

## Documentation and tooling (for Phases 6-8)

- **`attendance/management/commands/seed_test_data.py`** *(new file)* —
  generates six test employees covering every edge case (perfect
  attendance, absences, late arrival + overtime, mid-month joiner,
  overnight shift with zero attendance, inactive) for a given month, with
  guards against clobbering real data. (Caught and fixed a duplication
  bug during testing — running it twice without `--wipe` used to
  silently double up test employees; it now refuses and tells you to
  `--wipe` first.)
- **`scripts/backup_db.sh`** *(new file)* — safe SQLite backup (uses
  `sqlite3 .backup`, falls back to a plain copy), with automatic pruning,
  ready for a cron job. (Note: this is a bash script — see the desktop
  app plan for why it's being replaced with a Python equivalent there,
  since it won't run on Windows without WSL/Git Bash.)
- **`docs/USAGE_GUIDE.md`** *(new file)* — plain-language guide for
  whoever does daily attendance entry and runs monthly payroll.
- **`docs/PHASES_6_7_8_GUIDE.md`** *(new file)* — technical instructions
  for testing (edge-case checklist + shadow-month process), deployment
  (hosting, `DEBUG`/`ALLOWED_HOSTS`, backups/cron/restore), and rollout
  (training outline + handover checklist).
- **`README.md`** — updated throughout to document each phase as it
  landed, plus links to the two guides above.

## CSRF troubleshooting (no code changed)

Diagnosed (and reproduced with a curl script) the "CSRF token from POST
incorrect" error you hit — caused by resubmitting an already-used login
page after Django rotates the session token on a successful login, not a
bug in the app itself. No code changes were needed; the fix was a fresh
page load.

## Phase 9 — Desktop app (Steps 9.0-9.3 done, continued below)

- **`docs/PHASE_9_DESKTOP_APP_PLAN.md`** *(new file)* — the full plan for
  wrapping the app as a native Windows desktop app, including a built-in
  fork for adding multi-PC access later without a rewrite.
- **`attendance/payroll.py`** *(new file)* — the payroll calculation
  logic, pulled out of the `run_payroll` management command into a
  shared `run_payroll_for_month()` function.
- **`attendance/management/commands/run_payroll.py`** — slimmed down to
  a thin wrapper around `run_payroll_for_month()`; behavior unchanged
  (verified the CLI still works identically after the refactor).
- **`attendance/views.py`** — added `run_payroll_view` (Step 9.1): a page
  to run payroll from the browser instead of the terminal, since a
  packaged desktop app won't have one. Shares the same calculation
  function as the CLI command.
- **`attendance/urls.py`** — added `/attendance/payroll/run/`.
- **Templates** — new `run_payroll.html`; `payroll_summary.html` got a
  "Run Payroll" button and (a real bug caught in testing) now actually
  renders Django's status messages, which it silently wasn't doing
  before — the "Payroll run complete" confirmation was vanishing after
  the redirect from the new Run Payroll page.
- **`attendance/admin.py`** + its change-list template — added a "Run
  Payroll" button next to "Payroll Summary" on the `PayrollRun` admin
  list.
- Tested over HTTP end-to-end: running payroll from the browser,
  including inactive employees via the checkbox, and invalid month
  input showing a proper error message instead of a server error.

- **`payroll_system/desktop_config.py`** *(new file)* — shared
  `config.ini` loader (host/port/mode), read by both `settings.py` and
  the launcher, so a future multi-PC upgrade is a one-line config edit.
- **`payroll_system/settings.py`** — added `IS_PACKAGED` detection
  (`sys.frozen` or `PAYROLL_DESKTOP_MODE=1`); when packaged: `DEBUG`
  off, database moved to `DATA_DIR` (`C:\ProgramData\PayrollSystem\` on
  Windows), `whitenoise` added to `MIDDLEWARE` + `STORAGES` configured
  for it, `ALLOWED_HOSTS` read from `config.ini`. Verified dev mode is
  completely unaffected, and packaged mode works end-to-end (static
  files, daily entry, payroll summary, payslip PDF all tested over real
  HTTP with `DEBUG=False`).
- **`attendance/views.py`** — added `home_redirect` and
  `first_run_setup` (+ `FirstRunSetupForm`): a one-time "create your
  admin account" page standing in for `manage.py createsuperuser`,
  since the packaged app has no terminal. `/` redirects to `/setup/`
  until an admin exists, then to `/admin/` from then on. Tested the
  full flow: first visit → setup form → account created and
  auto-logged-in → subsequent visits skip straight to `/admin/`, and
  revisiting `/setup/` directly afterward correctly bounces away too.
- **`payroll_system/urls.py`** — added `/` and `/setup/` routes.
- **Template** — `attendance/first_run_setup.html`.
- **`desktop_app/launcher.py`** *(new file)* — the actual entry point
  the packaged `.exe` will run: migrates on startup, runs a once-daily
  SQLite backup in pure Python (works on Windows, unlike
  `scripts/backup_db.sh`), starts the app via `waitress` on a free
  local port, then opens a `pywebview` window pointed at it. Tested
  everything short of the actual native window (no display in this
  environment) — port-finding, the backup logic (including "don't
  double-back-up the same day"), and confirmed `waitress` correctly
  serves the real Django app end-to-end. `pywebview`'s own window code
  was confirmed to fail only due to the missing GTK/QT backend here, not
  a bug — a non-issue on the actual Windows target, which uses the
  WebView2 backend instead.
- **`requirements.txt`** — added `whitenoise`, `waitress`, `pywebview`
  (and a commented note for `pyinstaller`, needed only at build time).

## Phase 9 continued — Steps 9.4-9.7 (packaging, installer, testing)

- **`desktop_app/PayrollSystem.spec`** *(new file)* — PyInstaller spec
  for the onedir build (Step 9.4): bundles `desktop_app/launcher.py` as
  the entry point, `attendance/templates/`, the `collectstatic` output,
  and everything `django.contrib.admin`, `import_export`, `xhtml2pdf`
  (and its `reportlab` PDF backend) need as data files, plus explicit
  hidden-imports for the modules Django/PyInstaller's static analysis
  can't see on its own (management commands, `waitress`, `webview`,
  `whitenoise`). PROJECT_ROOT is derived from PyInstaller's own
  `SPECPATH` rather than the caller's cwd, so it builds the same way
  regardless of where it's invoked from.
- **`desktop_app/build_windows.bat`** *(new file)* — runs the two
  required steps in order (`collectstatic`, then `pyinstaller`) with
  error-checking between them, so a failed `collectstatic` can't
  silently produce a build with no admin CSS.
- **`desktop_app/assets/icon.ico` / `icon.png`** *(new files)* — a
  placeholder app icon (simple "PS" badge) so the `.exe`, taskbar, and
  installer aren't unbranded; easy to swap for real branding later,
  just replace the file.
- **`requirements-build.txt`** *(new file)* — `pyinstaller`, kept
  separate from `requirements.txt` so a normal dev/runtime install
  doesn't pull in a build-only tool.
- **Actually built and ran the spec** (as a Linux ELF — PyInstaller
  doesn't cross-compile, so this can't replace real Windows testing,
  but it's a real execution of the real spec, not just a read-through):
  caught a genuine bug where `whitenoise.storage` (the `STORAGES`
  backend Step 9.2 configures for `DEBUG=False`) wasn't being collected,
  causing an immediate crash on startup (`ModuleNotFoundError`). Fixed
  by collecting all of `whitenoise`'s submodules in the spec instead of
  naming individual ones, rebuilt, and confirmed the frozen build then
  runs migrations, the daily backup, and serves the real app through
  `waitress` correctly — it only stops at `pywebview`'s window step,
  and only because this Linux box has neither GTK nor Qt installed
  (expected; the real Windows target uses WebView2 instead). See
  `docs/PHASE_9_TESTING_CHECKLIST.md` for the full breakdown of what
  that does and doesn't verify.
- **`desktop_app/PayrollSystemSetup.iss`** *(new file)* — Inno Setup
  script (Step 9.5): wraps `dist\PayrollSystem\` (Step 9.4's output)
  into `PayrollSystemSetup.exe` — installs to Program Files, Start
  Menu entry, optional Desktop icon, registers a real uninstaller in
  Add/Remove Programs. Explicitly does *not* delete
  `C:\ProgramData\PayrollSystem\` on uninstall (`[UninstallDelete]`
  only targets `{app}`), matching Step 9.0's "data lives outside
  Program Files" design — an uninstall removes the program, not
  anyone's salary records, unless someone deletes that folder
  themselves on purpose. Notes the expected one-time SmartScreen
  "unrecognized publisher" warning rather than paying for code signing,
  per the plan.
- **`docs/PHASE_9_TESTING_CHECKLIST.md`** *(new file)* — Step 9.6,
  split into what's actually been verified in this (Linux, no display)
  environment vs. what still needs a few minutes on a real Windows
  machine. Nothing in the "verified" half is a rubber stamp — it's
  what was actually run, including the whitenoise bug above.
- **Step 9.7 (shipping updates)** — no new code needed; this was
  already true by construction once Step 9.2 put the database outside
  Program Files. Documented in the plan and the testing checklist
  ("simulate an update" item) rather than built, since there's nothing
  to build — installing a newer `PayrollSystemSetup.exe` over an older
  one just overwrites the program folder and leaves `ProgramData`
  alone.

## Phase 9 bugfix — Internal Server Error on first real Windows launch

After building and installing on an actual Windows machine (Step 9.4/9.6
in practice, not simulation), the app opened a window but every page
showed Django's generic "Internal Server Error" (expected with
`DEBUG=False` -- no traceback shown, per Step 9.2).

**Root cause:** Python's `zoneinfo` module (used by Django for all
timezone handling, since `USE_TZ = True`) has no IANA timezone database
of its own on Windows -- Linux and macOS both ship one system-wide,
Windows doesn't. Without the `tzdata` PyPI package to supply it,
`zoneinfo.ZoneInfo(...)` raises `ZoneInfoNotFoundError`. This didn't
just affect our own `TIME_ZONE = 'Asia/Karachi'` setting -- it turned
out `xhtml2pdf`'s PDF-signing dependency (`pyhanko`) hardcodes a
`zoneinfo.ZoneInfo('Europe/Brussels')` call at **import time**, in a
module `attendance/views.py` imports at startup. So the app crashed
before serving a single request, on every page, every time.

This is exactly the kind of bug that couldn't have been caught by any
testing done on Linux (this dev environment included) or macOS, since
both have a system tz database that silently papers over a missing
`tzdata` package. Reproduced it directly by running with `PYTHONTZPATH`
pointed at nothing (simulating Windows having no system database) and
got the identical `ZoneInfoNotFoundError` traceback through
`xhtml2pdf` → `pyhanko`.

**Fix:**
- **`requirements.txt`** -- added `tzdata`, with a comment explaining
  why it's required specifically on Windows.
- **`desktop_app/PayrollSystem.spec`** -- added `tzdata` to both
  `hiddenimports` (zoneinfo imports it implicitly by key lookup, not by
  name, so PyInstaller's static analysis can't discover it on its own)
  and the bundled `datas` via `collect_data_files('tzdata')` (it's a
  pure-data package -- the actual timezone files -- not just importable
  code).
- Rebuilt the frozen bundle and re-ran the exact failure scenario
  (`PYTHONTZPATH` empty): migrations, the daily backup, and
  `db.sqlite3`/`config.ini` creation all now succeed with no
  `zoneinfo` errors anywhere in the log, confirming the fix.

This is a good example of why the "onedir Linux build" testing in Step
9.4 isn't a full substitute for testing on real Windows (Step 9.6) --
it validates the packaging *mechanics* (all files bundled, all imports
resolve) but a platform-specific runtime gap like this one only shows
up on the actual target OS. Worth keeping in mind for anything else
that might quietly rely on Linux/macOS having files Windows doesn't.

## Phase 9 fix — error logging (so "Internal Server Error" is diagnosable)

While chasing the tzdata bug above, realized `DEBUG=False` + no console
window + no `LOGGING` config meant an unhandled error had nowhere to
go -- it just vanished. That made every future "Internal Server Error"
report a guessing game with no way to see the real cause.

**`payroll_system/settings.py`** -- added a `LOGGING` config, packaged
mode only: any Django 500 (`django.request` logger, which Django's own
exception handler always logs to) now writes the full traceback to
`error.log`, a plain text file right next to `db.sqlite3` and
`config.ini` in `C:\ProgramData\PayrollSystem\`.

Verified two ways: a direct log call confirmed the file/handler wiring
works, and a forced real exception through Django's actual request
path (`Client().get(...)` against a view monkeypatched to raise)
confirmed the full traceback -- not just a one-line message -- lands in
the file exactly as it would for a real 500.

**If "Internal Server Error" shows up again:** open
`C:\ProgramData\PayrollSystem\error.log` -- the traceback at the bottom
of the file says exactly what broke and where.

## Phase 9 fix — the actual "Internal Server Error" cause

The tzdata fix and the logging fix above were both real and both stay,
but neither was the actual cause of this particular report. The real
cause, found from the user's `error.log`:

```
ModuleNotFoundError: No module named 'payroll_system.urls'
```

**Root cause:** Django's `ROOT_URLCONF` is a *string*
(`'payroll_system.urls'`), imported dynamically the first time a
request needs URL resolution -- not a normal `import` statement
PyInstaller's static analysis can see. `desktop_app/PayrollSystem.spec`
only listed `payroll_system.settings`, `.desktop_config`, and `.wsgi` as
explicit hidden-imports -- `.urls` was missing, so it was never bundled.

Fixed that specific gap, then reproduced the exact failure on Linux
(hammering the frozen build's port with rapid-fire `curl` retries to
beat pywebview's near-instant crash here) and got the identical
traceback, which then led to two more of the same *category* of bug
hiding behind it, found only by actually fixing one and rebuilding to
see what broke next:

- `reportlab.graphics.barcode` (a `xhtml2pdf` dependency) imports its
  own submodules (e.g. `code128`) via `exec()`, which
  `collect_data_files('reportlab')` doesn't catch — needed
  `collect_submodules('reportlab')` too.
- **The actual root cause under both of the above:**
  `collect_submodules('attendance')` -- and by extension anything else
  the spec asks `collect_submodules()` to introspect from *this*
  project, as opposed to an installed pip package -- was silently
  returning an empty list the entire time. `pyinstaller` is a normal
  installed console-script, not `python -c "..."`, so the project root
  is *not* on `sys.path` when the `.spec` file's top-level code runs,
  and `collect_submodules()` fails to `import attendance` as a result
  -- silently, no error, nothing in the build log. Confirmed by
  reproducing it directly: stripping the project root out of `sys.path`
  and calling `collect_submodules('attendance')` returns `[]` with no
  exception. The only reason `attendance.forms`/`.models`/`.payroll`/
  `.views` ever made it into any earlier build was that PyInstaller's
  real static analysis found them anyway, via actual `import` statements
  reachable from `launcher.py` -- `attendance.urls`, `.admin`, `.apps`,
  `.management.*`, `.migrations.*`, and `.tests` never had that path in,
  so they were silently absent from every build so far, this whole
  phase, regardless of what the hiddenimports list said.

**Fix:** `desktop_app/PayrollSystem.spec` now inserts `PROJECT_ROOT`
onto `sys.path` *before* any `collect_submodules()` call, so those
calls can actually see local project packages the same way an
installed pip package is seen. Verified by rebuilding and listing the
frozen archive's contents directly (`python -m
PyInstaller.utils.cliutils.archive_viewer -r`) -- all 16 of
`attendance`'s submodules are present now, `attendance.urls` and
`payroll_system.urls` included, versus 5 (and 4 respectively) before.
Then ran the full first-run flow end to end against the rebuilt
package: setup page loads, admin account creation actually submits and
redirects, `/` afterwards correctly serves the real Django admin
dashboard, `error.log` stays empty throughout.

This is worth remembering for any future spec changes: a hiddenimports
list is only as good as whatever generated it, and `collect_submodules()`
against a local (non-pip-installed) package needs the project root on
`sys.path` *at spec-parse time*, not just at `Analysis()`/`pathex` time
-- those are two different points PyInstaller resolves paths at, and
only one of them was covered before this fix.

## Step 9.3.1 — Multi-PC: a second computer entering attendance

Implements the fork Step 9.0 deliberately left dormant: a second
person on a different office PC can now enter/view attendance and run
payroll, using the exact same installer, no rebuild.

Went with the middle of three options discussed (a plain browser tab
on the second PC; this; or a fully separate, smaller "client-only"
installer) -- same native window and installer as the main app, just a
config.ini switch away from pointing at another PC's server instead of
running its own.

- **`payroll_system/desktop_config.py`** -- `load_config()` now writes
  a heavily-commented `config.ini` on first creation (previously bare
  key=value pairs with no explanation in the file itself) explaining
  exactly what to edit on the server PC vs. a client PC, so whoever
  flips these switches later doesn't need to go find this codebase's
  docs first. Added `is_client_mode(config)` as a small readability
  helper.
- **`desktop_app/launcher.py`** -- `main()` now loads config and
  branches *before* doing anything else, into two clearly separate
  functions:
  - `run_standalone_mode()` -- today's existing behavior, unchanged
    (migrate, daily backup, bind a local port, open a window at it).
  - `run_client_mode()` -- new: does **not** migrate, does **not**
    back up, does **not** bind any port -- it only opens a window
    pointed at `server_host` from config.ini. If `server_host` is
    blank, shows a plain-language in-window error explaining what to
    set, instead of crashing.
  - `show_error_window()` -- new: a small helper for showing a fatal
    config problem to someone with no console (Step 9.0/9.3), built as
    raw HTML handed to pywebview directly rather than pulling in
    tkinter (which stays excluded from the build -- see the spec's
    `excludes` list).

**Testing note:** none of this can involve two real machines from this
environment, but the logic itself was fully exercised: ran a
"standalone/server" instance (`bind_host = 0.0.0.0`) and a separate
"client" instance (`mode = client`, pointed at the server's address)
side by side, using different `DATA_DIR`s to stand in for two separate
PCs. Confirmed: the server instance's folder gets `db.sqlite3` +
`backups/`; the client instance's folder gets neither; the client opens
its window pointed at exactly the `server_host:port` from its own
config.ini; the server, bound to `0.0.0.0`, actually answers a real
HTTP request. Also tested the blank-`server_host` error path (shows the
explanatory window rather than crashing) and rebuilt the actual frozen
`.exe` to confirm all of this still holds inside a packaged build, not
just from source.

**What you'd actually do to turn this on:**
1. On the PC that should be the shared server: open
   `C:\ProgramData\PayrollSystem\config.ini`, set `bind_host = 0.0.0.0`
   and add that PC's LAN IP to `allowed_hosts` (e.g.
   `allowed_hosts = 127.0.0.1, 192.168.1.50`), open that port inbound
   in Windows Firewall, restart the app.
2. Install the exact same `PayrollSystemSetup.exe` on the second PC.
   Open its `config.ini`, set `mode = client` and
   `server_host = 192.168.1.50` (the server PC's address from step 1),
   restart the app.

No code changes needed for step 1 or 2 -- both are just editing the
file the app already writes for you on first launch.
