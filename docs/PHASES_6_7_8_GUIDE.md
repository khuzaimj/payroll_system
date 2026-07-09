# Phases 6–8: Testing, Deployment, and Rollout

This picks up where the built system (Phases 1–5) leaves off. These
phases are mostly things *you* do rather than code to write — this
document is the instructions for doing them, plus the two small tools
included to make Phase 6 easier.

---

## Phase 6 — Test with real and edge-case data

Run this in parallel with everyday use, not as a one-time gate before
going live.

### Step 6.1 — Load a test dataset (now scripted)

Instead of typing sample data by hand, run:

```bash
python manage.py seed_test_data 2026-07
python manage.py run_payroll 2026-07
```

This creates six `[TEST]`-prefixed employees covering the standard edge
cases below, for the month you specify (defaults to the current month
if you omit it). It refuses to run if you already have real employee
data, unless you pass `--force` (test employees stay clearly labeled and
separable either way). To clear test data and reseed:

```bash
python manage.py seed_test_data 2026-07 --wipe
```

**Do this on a throwaway/dev copy of the database, not your real one** —
`--wipe` only ever touches `[TEST]`-prefixed records, but it's still
good practice to keep test runs off the production database entirely.

### Step 6.2 — Edge cases and expected results

The seed command's six employees map directly to the cases the plan
calls out. After running `run_payroll`, check the Payroll Summary page
against this table:

| Case | Test employee | Expected result |
|---|---|---|
| Normal, full attendance | `[TEST] Perfect Attendance` | 100% attendance, full salary |
| An absent day (repeated) | `[TEST] Some Absences` | ~80.6% (misses every 5th day, no attendance row at all for those days) |
| A late arrival | `[TEST] Late Arrival + Overtime` (day 15) | That day scores 6/8 hours (proportional) |
| Overtime (no OT credit) | `[TEST] Late Arrival + Overtime` (day 10) | That day caps at 8 hours worked, not 11 |
| An advance taken mid-month | `[TEST] Late Arrival + Overtime` | 2000 deducted from that month's net pay |
| Employee joined mid-month | `[TEST] Mid-Month Joiner` | 100% — only scored from their join date onward, not the whole month |
| Zero attendance all month | `[TEST] Overnight Shift, Zero Attendance` | 0% attendance, 0 net pay |
| Overnight shift | `[TEST] Overnight Shift, Zero Attendance` | shift length still calculates correctly (22:00–06:00 = 8h) even though this employee has no attendance to work with |
| Employee left the company | `[TEST] Inactive (Left Company)` | excluded from the payroll run unless you pass `--include-inactive` |

If any of these don't match, that's a real bug worth chasing down before
trusting the system with a live payroll — start by checking the
`Attendance` rows for that employee/month in the admin panel.

### Step 6.3 — Run a "shadow month" alongside the old paper system

This is the real safety net, and it can't be scripted — it needs an
actual payroll cycle with real people.

1. Pick the next full calendar month. Keep doing payroll the old way
   (paper/spreadsheet) as usual **and**, in parallel, enter the same
   attendance into this system daily.
2. At month-end, run `python manage.py run_payroll <that month>` and pull
   up the Payroll Summary.
3. Compare every employee's net salary, side by side with the old
   process. A simple tracking sheet:

   | Employee | Old system net pay | New system net pay | Match? | If not, why |
   |---|---|---|---|---|
   | | | | | |

4. Investigate every mismatch — don't just re-enter data until it
   matches. Common causes: a missing daily entry, an advance dated in
   the wrong month, or a Phase 0 rule (see below) that doesn't actually
   match how your company does it.
5. Once a full month matches (or every discrepancy is understood and
   fixed), you're safe to rely on the new system alone going forward.

**If a mismatch traces back to a business rule, not a bug:** the three
Phase 0 defaults baked into this system are:
- **Attendance scoring:** proportional (`hours_worked / scheduled_hours`),
  capped at 100% — no overtime credit. Changeable in
  `calculate_hours_worked()` in `attendance/models.py`.
- **Working days:** every calendar day counts (no weekly off-days or
  holiday calendar yet). Changeable in `is_working_day()` in
  `attendance/management/commands/run_payroll.py`.
- **Advance timing:** deducted from the month the advance is *dated*,
  not the month it's paid out. Changeable in the `Advance` date filter
  in the same file.

---

## Phase 7 — Deployment and data safety

### Step 7.1 — Choose where it runs

- **Simplest (recommended for v1):** a dedicated office PC, started with
  `python manage.py runserver 0.0.0.0:8000` so it's reachable from other
  computers on the same office network at `http://<that-PC's-local-IP>:8000/`.
- **If you need remote access** (entering attendance from home, multiple
  offices, etc.): a small VPS with `gunicorn` + `nginx` in front of it.
  This is a bigger step — worth doing once the office-PC version has
  proven itself in Phase 6.

### Step 7.2 — Turn off debug mode and secure the admin

Before any real employee data goes in, in `payroll_system/settings.py`:

```python
DEBUG = False
ALLOWED_HOSTS = ['<the-server-address-or-IP-you-picked-in-7.1>']
```

`DEBUG = True` (the current default) is fine for local testing, but
exposes internal details if the site is ever reachable beyond your own
machine — don't leave it on once real data is involved.

Also make sure the superuser account has a genuinely strong, unique
password (not the `testpass123`-style one you might have used while
testing) — this account can see and edit every employee's salary data.

### Step 7.3 — Set up backups

A ready-to-use script is included at `scripts/backup_db.sh`. It backs up
`db.sqlite3` safely (using SQLite's own `.backup` command when
available, so it won't grab a half-written file mid-write) and prunes
backups older than 30 days by default.

**Manual run:**
```bash
./scripts/backup_db.sh /path/to/payroll_system/db.sqlite3 /path/to/backups
```

**Daily automatic backup via cron** (`crontab -e`, then add):
```
30 23 * * * /path/to/payroll_system/scripts/backup_db.sh /path/to/payroll_system/db.sqlite3 /path/to/backups >> /path/to/backups/backup.log 2>&1
```
This runs every night at 11:30pm. Adjust the time and paths for your
setup.

**Restoring from a backup** (if the live database is ever lost or
corrupted): stop the server, then replace `db.sqlite3` with the backup
file you want to restore:
```bash
cp /path/to/backups/db-20260731-233000.sqlite3 /path/to/payroll_system/db.sqlite3
```
Restart the server afterward. It's worth actually testing this restore
process once on a copy, rather than assuming it'll work when you need it.

**If you switch to PostgreSQL instead of SQLite** (see `README.md`),
replace the backup script's `sqlite3 ... .backup` step with a scheduled
`pg_dump` instead — the cron/pruning logic stays the same.

---

## Phase 8 — Rollout and handover

### Step 8.1 — Usage guide

Already written: see `docs/USAGE_GUIDE.md`. It covers daily attendance
entry and the monthly payroll run for whoever does that day to day —
hand that document to them directly; they shouldn't need this one.

### Step 8.2 — Train the person who'll use it day-to-day

Ideally during the Phase 6 shadow month, so mistakes get caught while
the paper system is still the source of truth. A short hands-on session
covering, in order:
1. Logging in.
2. Walking through `docs/USAGE_GUIDE.md`'s daily entry section together,
   using that day's real (or test) attendance sheet.
3. Showing them what a mistake looks like and how to fix it (re-enter
   the date, correct the time, save again).
4. At month-end, walking through running payroll and downloading a
   payslip together once, so it's not their first time doing it alone.

### Handover checklist

- [ ] Phase 6 shadow month completed, discrepancies understood and fixed
- [ ] `DEBUG = False` and `ALLOWED_HOSTS` set (Step 7.2)
- [ ] Superuser password changed from any testing password
- [ ] Backups running automatically and restore tested once (Step 7.3)
- [ ] Data-entry person trained and has run at least one payroll cycle
      with supervision
- [ ] `docs/USAGE_GUIDE.md` handed to them, this document kept for
      whoever maintains the system
