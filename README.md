# Payroll system — Phase 1–5

This is the scaffolded Django project, the four core models
(`Employee`, `Attendance`, `Advance`, `PayrollRun`), a working
data-entry interface, the payroll calculation logic, and reports/payslips
— matching Phase 1 (environment setup), Phase 2 (data model), Phase 3
(data-entry interface), Phase 4 (payroll calculation), and Phase 5
(reports and payslips) of the implementation plan.

## Setup

```bash
python3 -m venv payroll-env
source payroll-env/bin/activate   # Windows: payroll-env\Scripts\activate

pip install -r requirements.txt

python manage.py migrate
python manage.py createsuperuser   # Step 3.2 — your own admin login
python manage.py runserver
```

Visit `http://localhost:8000/admin/` and log in with the superuser
account you just created.

## What's in Phase 4

- **Step 4.1 — `hours_worked` calculation.** Moved into
  `attendance/models.py` as `calculate_hours_worked()`, called from
  `Attendance.save()` every time a row is saved (not just once), since
  it's fully derived from `actual_in`/`actual_out`. Uses the plan's
  recommended **proportional** rule, capped at that day's
  `scheduled_hours` (Phase 0.3 default: no overtime credit). An overnight
  day (`actual_out` earlier on the clock than `actual_in`) is treated as
  running into the next day, same as the shift-length calculation.
  Missing either clock time scores 0 for that day.
- **Step 4.2 — `run_payroll` command.**
  `attendance/management/commands/run_payroll.py`. Run it with:
  ```bash
  python manage.py run_payroll 2026-07
  ```
  It's safe to re-run for the same month — existing `PayrollRun` rows are
  updated in place (`update_or_create`), not duplicated. Add
  `--include-inactive` to also process employees who've since left (e.g.
  to run a final payroll for someone who resigned mid-month).
- **Step 4.3 — mid-month joiners.** An employee's scheduled hours only
  count from `max(period_start, join_date)` onward, so someone who
  joined on the 20th isn't scored against the whole month.

### An important design choice: scheduled hours come from the calendar, not from Attendance rows

The plan's own Phase 4.2 example sums `scheduled_hours` from *existing*
`Attendance` rows. That works only if a row gets created for every
working day, including total no-shows. But Phase 3.5's daily-entry page
does the opposite on purpose — leaving both times blank **deletes** any
existing row for that day, so a day nobody showed up for and nobody
bothered to log has *no row at all*.

Summing from rows would silently drop those absences from the
denominator instead of counting against attendance % — a no-show would
cost nothing. So `run_payroll` instead computes each employee's total
scheduled hours directly from the calendar (days in the month, from
their join date if later, times their shift length) and sums
`hours_worked` from whatever Attendance rows *do* exist for actually
worked hours. A day with no row simply contributes 0 worked hours
against its scheduled hours — which is what "absent" should mean.
Verified with a "Ghost" test employee who had zero Attendance rows all
month: correctly came out to 0% attendance instead of not showing up in
the payroll run at all.

This also means Phase 0.2 (which days count as "working days") is
answered for now as **every calendar day** — there's no weekly-off or
holiday calendar yet. That's a single function,
`is_working_day()` at the top of `run_payroll.py`, with a comment on
where to add one later (e.g. excluding Sundays, or checking a future
`Holiday` model) — the payroll math doesn't need to change, just that
one function.

### Advances (Step 0.4)

Advances are deducted from the month they're **dated in**
(`Advance.date_given`), not the month the payroll is run. If your
company deducts advances from the *following* month instead, that's a
one-line change in `run_payroll.py` (shift the date range used for the
`Advance` filter).

### A known limitation

There's no `leave_date` on `Employee` yet — only `active`. If someone
resigns mid-month, their scheduled hours still run through the end of
the month unless you run payroll for them with `--include-inactive` and
manually account for the gap, or add a `leave_date` field later (small
addition, same shape as `join_date`).

## Verifying Phase 4 yourself

```bash
python manage.py shell
```
```python
from datetime import time, date
from decimal import Decimal
from attendance.models import Employee, Attendance

emp = Employee.objects.create(
    name="Test Employee", shift_start=time(9, 0), shift_end=time(17, 0),
    monthly_salary=Decimal("50000"), join_date=date(2026, 1, 1),
)
for day in range(1, 32):
    Attendance.objects.create(employee=emp, work_date=date(2026, 7, day),
                               actual_in=time(9, 0), actual_out=time(17, 0))
```
```bash
python manage.py run_payroll 2026-07
```
Then check the `PayrollRun` admin list, or:
```python
from attendance.models import PayrollRun
PayrollRun.objects.get(employee=emp, month_year="2026-07")
```
Full attendance all month should come out to 100% and a full
`monthly_salary` as `net_salary` (assuming no advances).

## Verifying Phase 3 yourself

1. `python manage.py runserver`, log in at `/admin/`.
2. Add a couple of `Employee` rows (Employees → Add employee).
3. Go to the Attendance list in the admin and click **Daily Attendance
   Entry** in the top right, or visit `/attendance/daily-entry/` directly.
4. Enter in/out times for a few employees and click **Save attendance**.
5. Check the Attendance admin list — rows should appear with
   `scheduled_hours` and `hours_worked` filled in automatically.

## What's in Phase 5

- **Step 5.1 — Payroll summary view.** `/attendance/payroll/summary/?month=2026-07`
  lists every employee's numbers for a chosen month (attendance %, gross,
  advances, net, plus a running total), with a month picker. Linked from
  the `PayrollRun` admin list ("Payroll Summary" button, top right).
  There's also a **"Run Payroll"** button right on this page (see Phase 9
  below) so payroll can be run from the browser, not just the terminal.
- **Step 5.2 — Individual payslips (PDF).** Each row on the summary page
  (and each row in the `PayrollRun` admin list) has a "Download" link
  that renders `attendance/templates/attendance/payslip.html` to a PDF
  via [xhtml2pdf](https://github.com/xhtml2pdf/xhtml2pdf) and serves it
  as a download. xhtml2pdf was picked over weasyprint (the plan's other
  suggestion) because it's pure-Python — no system libraries
  (Cairo/Pango) to install on whatever machine ends up hosting this.
- **Step 5.3 — CSV export.** `/attendance/payroll/export/2026-07/`
  streams the whole month's `PayrollRun` table as a CSV (via Python's
  `csv` module), also linked from the summary page's "Export CSV" button.
  Ready to feed into a bank's bulk-transfer format or double-check in
  Excel.

All three views are staff-only (`@staff_member_required`, same as the
Phase 3 daily-entry page).

## Verifying Phase 5 yourself

1. Make sure you've run `python manage.py run_payroll 2026-07` (or
   whichever month you have `Attendance` data for) — the summary page
   and payslips both read from `PayrollRun`, not from raw attendance.
2. Visit `/attendance/payroll/summary/?month=2026-07` — you should see
   one row per employee paid that month.
3. Click "Payslip" on any row — a PDF should download, showing scheduled
   hours, worked hours, %, gross, advances, and net for that employee.
4. Click "Export CSV" — a `payroll_2026-07.csv` should download with the
   same numbers.

## What's in Phase 9 (desktop app — all steps built, Windows-machine testing still pending)

See `docs/PHASE_9_DESKTOP_APP_PLAN.md` for the full plan (now annotated
with what each step was actually built as) and
`docs/PHASE_9_TESTING_CHECKLIST.md` for exactly what's verified vs. what
still needs a real Windows machine.

- **Step 9.1 — Run payroll from the browser, not just the terminal.**
  `/attendance/payroll/run/` — a page with a month picker and an
  "Include inactive employees" checkbox, linked from the Payroll Summary
  page and the `PayrollRun` admin list. Does exactly what
  `python manage.py run_payroll <month>` does — both now call the same
  shared function (`attendance/payroll.py`), so the payroll math only
  lives in one place. This was the first thing built because a packaged
  desktop app has no terminal at all — without this, the app would have
  no way to actually run payroll once it's not being launched from a
  command line.
- **Step 9.2 — Settings for running packaged.** `settings.py` now
  detects packaged mode (`sys.frozen`, set by PyInstaller — or
  `PAYROLL_DESKTOP_MODE=1` to exercise the same code path without an
  actual build) and, only when packaged: turns `DEBUG` off, points the
  database at `C:\ProgramData\PayrollSystem\` instead of the project
  folder, serves static files via `whitenoise` (since `DEBUG=False`
  means Django's dev server stops doing that itself), and reads
  `ALLOWED_HOSTS` from a small `config.ini` file that lives next to the
  database (see `payroll_system/desktop_config.py` — this is also the
  file you'd edit for the multi-PC upgrade the plan describes). A new
  `/setup/` page stands in for `manage.py createsuperuser` on first
  launch, since there's no terminal to run that from either — `/`
  redirects there automatically until an admin account exists, then
  redirects to `/admin/` from then on.
- **Step 9.3 — The launcher.** `desktop_app/launcher.py` — not used by
  `manage.py runserver`, this is what the packaged `.exe` actually runs.
  Migrates the database automatically, runs a once-daily backup (pure
  Python, so it works on Windows unlike `scripts/backup_db.sh`), starts
  the app via `waitress` (a production WSGI server that, unlike
  `gunicorn`, runs on Windows) on a free local port, and opens a
  `pywebview` window pointed at it.
- **Step 9.4 — Package it with PyInstaller.**
  `desktop_app/PayrollSystem.spec` (a onedir build — starts almost
  instantly, unlike a single-file exe) + `desktop_app/build_windows.bat`
  (runs `collectstatic` then `pyinstaller`, in that order). Actually
  built and ran this spec (as a Linux build, since PyInstaller can't
  cross-compile a Windows `.exe` from here) and it caught a real bug:
  `whitenoise.storage` wasn't being bundled, crashing the frozen app on
  startup. Fixed, rebuilt, and confirmed the frozen build's migrations,
  daily backup, and `waitress`-served app all work — it stops only at
  `pywebview`'s window step, for the expected reason (no GTK/Qt on this
  Linux box; the real Windows target uses WebView2 instead).
- **Step 9.5 — Build a proper installer.**
  `desktop_app/PayrollSystemSetup.iss` (Inno Setup) — wraps Step 9.4's
  output into `PayrollSystemSetup.exe`: Program Files install, Start
  Menu entry, optional Desktop icon, real Add/Remove-Programs
  uninstaller that leaves `C:\ProgramData\PayrollSystem\` (i.e. all the
  actual data) alone.
- **Step 9.6 — Testing checklist.** Split in
  `docs/PHASE_9_TESTING_CHECKLIST.md` into what's been verified here
  and the short list of things that need an actual Windows machine
  (the native window, the installer GUI, Task Manager, SmartScreen) —
  none of which need code changes first.
- **Step 9.7 — Shipping updates later.** No new code — true by
  construction once Step 9.2 put the database outside Program Files.
- **Step 9.3.1 — A second PC entering attendance.** Same installer on
  both PCs — one runs the server (`bind_host = 0.0.0.0` in its
  `config.ini`), the other points at it (`mode = client`,
  `server_host = <server's LAN IP>`). No database, server, or extra
  install on the client PC — it only opens a window pointed at the
  server. `config.ini` is now self-documenting (it explains both edits
  inline) so this doesn't require reading this README at 2am. See the
  CHANGELOG for exactly what was tested.

To try Step 9.2/9.3 yourself right now (without a Windows build):
```bash
PAYROLL_DESKTOP_MODE=1 PAYROLL_DATA_DIR=/some/test/folder python desktop_app/launcher.py
```
This runs the exact packaged code path — migrations, backup, `waitress`,
`DEBUG=False`, the lot — and will attempt to open a real window if your
machine has a GUI available (Linux needs GTK or QT bindings installed;
this is a non-issue on Windows, which is the actual target).

To build the actual Windows `.exe` and installer, on a Windows machine:
```bat
python -m venv payroll-env
payroll-env\Scripts\activate
pip install -r requirements.txt -r requirements-build.txt
desktop_app\build_windows.bat
REM then open desktop_app\PayrollSystemSetup.iss in Inno Setup and compile
```

## What's already done vs. what's next

- Settings: `attendance` app registered, `TIME_ZONE` set to `Asia/Karachi`
  (change this in `payroll_system/settings.py` if that's not where the
  business actually runs payroll from).
- SQLite is the default database — fine for 70 employees / one data-entry
  user. Swap to Postgres later by editing `DATABASES` in `settings.py` and
  uncommenting `psycopg2-binary` in `requirements.txt`.
- Migrations for all four models, plus the Phase 3.4 field tweak, are
  already generated — just run `python manage.py migrate`.
- **Not done yet:** actually running Phases 6-8 — see `docs/PHASES_6_7_8_GUIDE.md`
  for step-by-step instructions (testing checklist, deployment, backups,
  rollout), and `docs/USAGE_GUIDE.md` for the day-to-day operator guide
  to hand off to whoever does daily attendance entry and monthly payroll.
  A `seed_test_data` management command and a `scripts/backup_db.sh`
  script are included to make Phase 6 (testing) and Phase 7.3 (backups)
  easier — both are explained in the guide.

## A note on Phase 0

Phase 0.1 (lateness scoring) is implemented as **proportional**
(`hours_worked / scheduled_hours`, capped at 100%) — the plan's
recommended default. If your company actually uses a grace-period +
half-day-deduction model instead, that's a change to
`calculate_hours_worked()` in `attendance/models.py` only; nothing else
depends on which rule you pick.

Phase 0.2 (working days) is currently "every calendar day" — see the
`is_working_day()` note under Phase 4 above.

Phase 0.4 (advance timing) is implemented as "advances dated in the
month are deducted from that month" — see the Advances note under
Phase 4 above if your company does it differently.
