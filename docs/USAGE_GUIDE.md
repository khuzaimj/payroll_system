# Payroll System — Usage Guide

For whoever does daily attendance entry and runs the monthly payroll.
Keep this nearby — everything you need for routine use is here.

---

## Logging in

Go to `http://<server-address>/admin/` (ask whoever set up the system for
the actual address — e.g. `http://localhost:8000/admin/` if you're on the
same office computer it runs on). Log in with the username and password
you were given.

---

## Every day: entering attendance

1. Log in, then go to **`/attendance/daily-entry/`** — or from the admin
   home page, click **Attendance**, then the **Daily Attendance Entry**
   button in the top right.
2. Check the date at the top — it defaults to today. Change it if you're
   entering a previous day's sheet.
3. You'll see every active employee listed with an **In** and **Out**
   time box.
4. Type in each person's clock-in and clock-out time from the paper
   sheet. Times use the 24-hour clock (e.g. 5:30pm is `17:30`).
5. If someone didn't come in at all, **leave both boxes blank** for them.
6. When you've gone through the list, click **Save attendance** at the
   bottom.
7. You'll see a confirmation message at the top telling you how many
   people were saved.

**Correcting a mistake:** go back to the same date (change the date at
the top and click **Go**, or just revisit the page for that day) — it'll
show whatever was already entered, ready to edit. Fix the time and save
again.

**Clearing an entry by mistake:** if you leave both boxes blank for
someone who already had an entry, saving will delete that entry for that
day. Only do this if you actually mean "no record for this day" (e.g.
you typed the wrong person's time by mistake).

---

## Managing employees

All of this is done in the **admin panel** (`/admin/`), not the daily
entry page.

- **New employee:** Admin home → **Employees** → **Add employee**. Fill
  in name, their scheduled shift start/end time, monthly salary, and the
  date they joined. Save.
- **Employee leaves:** Do **not** delete them — this would erase their
  payroll history. Instead, open their record and un-check **Active**,
  then save. They'll stop showing up in the daily entry page but their
  past payroll stays on record.
- **Salary advance:** Admin home → **Advances** → **Add advance**. Pick
  the employee, the date the advance was given, and the amount. This
  will automatically get deducted from their pay for whichever month
  that date falls in.

---

## Once a month: running payroll

This is normally done after the last day of the month, once all
attendance for that month is entered.

1. Ask whoever manages the server to run this command (or do it
   yourself if you have terminal access):
   ```bash
   python manage.py run_payroll 2026-07
   ```
   (replace `2026-07` with the actual year and month you're running
   payroll for).
2. Go to **`/attendance/payroll/summary/?month=2026-07`** (same
   year-month), or from the admin home page click **Payroll runs**, then
   the **Payroll Summary** button in the top right.
3. You'll see every employee's attendance %, gross salary, advances
   deducted, and net salary for that month, with a total at the bottom.
4. **To download one person's payslip:** click **Payslip** next to
   their row — a PDF will download, ready to print or send.
5. **To get everyone's numbers into a spreadsheet:** click **Export
   CSV** at the top of the summary page. Open the downloaded file in
   Excel/Google Sheets.

**If you need to re-run a month** (e.g. you found and fixed a mistake in
someone's attendance after the fact), just run the same command again
with the same month — it safely recalculates and updates, it won't
create duplicates.

---

## If something looks wrong

- **A number looks off for one person:** check their attendance entries
  for that month first (Admin home → Attendance, filter by their name
  and the month) — most issues trace back to a missing or wrong daily
  entry.
- **An employee's payslip is missing from the summary:** check they're
  marked **Active**, and that payroll was actually run for that month
  (Step 1 above).
- **Anything else:** contact whoever set up and maintains the system for
  you.
