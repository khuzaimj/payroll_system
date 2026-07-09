# Phase 9 — Windows Desktop App

A plan only — nothing in this document has been built yet. Read
through, especially **Step 9.0**, then say go and I'll implement it the
same way Phases 3-5 were done: step by step, tested as I go.

## The core idea

Nothing about the actual application changes. Every screen you already
have (daily entry, admin, payroll summary, payslips) stays exactly as
built — it's still a Django app under the hood. What changes is how it's
launched: instead of you starting `manage.py runserver` and opening a
browser tab, a single `.exe` will:

1. Start that same Django app in the background (invisibly, no console
   window),
2. Open a plain window with no address bar, tabs, or browser chrome
   around it — just the app's own screens,
3. Shut the background server down cleanly when that window is closed.

The library that makes step 2 possible is **`pywebview`** — it opens a
native Windows window and points it at a local address, using the same
Chromium engine Edge already uses under the hood (via the WebView2
runtime, which comes preinstalled on Windows 10/11). Visually, there's
no "browser" in sight — no address bar, no tabs, no back button — just
your app's own interface in its own window with its own taskbar icon.

## Step 9.0 — Decisions worth confirming before I build this

I'll go with the defaults below (marked **→**) unless you say otherwise
— none of them are hard to change later, but they do affect what I
build, so flagging them now rather than assuming silently.

**Who can use it — one PC only, or the whole office network?**
Wrapping it as a desktop app naturally suggests one dedicated PC (the
one where the icon lives, using its own local `db.sqlite3`). If more
than one person ever needs to enter attendance or run payroll from a
different computer, that needs a different shape entirely — one PC runs
the real server (as in the original Phase 7 plan) and every other PC's
desktop app just points at that server's network address instead of its
own `localhost`.
**→ Default: single PC for now, but built so multi-PC later is a config
change, not a rebuild** — see the "Keeping the door open" note after
Step 9.3. You mentioned this might be needed down the line but not yet,
so it's worth the small amount of extra care today to avoid painting
myself into a corner.

**Where the data file lives.**
An installed `.exe` normally lives in `Program Files`, which Windows
treats as read-only for regular use — not a place to keep a database
that changes every day. It also shouldn't live wherever PyInstaller
unpacks the program's own internal files, since a reinstall or update
could wipe that.
**→ Default: `C:\ProgramData\PayrollSystem\`** — a shared, writable
folder any Windows user account on that PC can reach (rather than
`%LOCALAPPDATA%`, which is tied to one Windows login — worth avoiding
in case different Windows accounts share that PC over time).

**How payroll gets run without a terminal.**
Right now, `run_payroll` is a command line only you can run. A
double-click desktop app has no terminal at all — so this needs a
proper page/button in the app itself. This isn't optional; without it,
the desktop app can't do its one monthly job. Covered in Step 9.1 below.

**Packaging shape — a single portable `.exe`, or a proper installer?**
A "true desktop app" (what you asked for) points toward a real
installer — Start Menu entry, Desktop icon, "Uninstall" listed in
Windows' Add/Remove Programs — rather than a loose `.exe` file someone
has to know where to put.
**→ Default: build a proper installer** (via Inno Setup, a free,
widely-used Windows installer builder), covered in Step 9.5.

## Step 9.1 — Move `run_payroll` into the app itself ✅ done

Add a small page (linked from the Payroll Summary screen): pick a month,
click "Run Payroll," see a confirmation — the same logic the
`run_payroll` command already runs, just reachable from a button instead
of a terminal. The command stays too, unchanged, for anyone who does
have terminal access (e.g. you, debugging something) — both will share
the same underlying calculation function so there's only one place the
payroll math lives.

This step doesn't depend on anything else here and is useful even before
the desktop app exists, so it's a reasonable one to build first.

**Built as:** `attendance/payroll.py` holds the calculation
(`run_payroll_for_month()`); both the `run_payroll` command and a new
`/attendance/payroll/run/` page call it. Linked from the Payroll Summary
page and the `PayrollRun` admin list. Tested over HTTP, including a real
bug this caught: the summary page wasn't rendering Django's status
messages at all, so the "Payroll run complete" confirmation was silently
disappearing after the redirect — fixed as part of this step.

## Step 9.2 — Settings changes for running packaged ✅ done

A few things in `payroll_system/settings.py` need to behave differently
when running as a packaged app versus when you're developing with
`manage.py runserver` as usual:

- **Database location** — read from `C:\ProgramData\PayrollSystem\`
  when packaged (see Step 9.0), otherwise keep using the project folder
  as it does now. Detected automatically (PyInstaller sets a flag,
  `sys.frozen`, that the settings file can check), not something you
  need to remember to configure.
- **`DEBUG`** — `False` when packaged (this app will hold real salary
  data, so Phase 7.2's advice applies here regardless of it being a
  desktop app), still `True` for your own dev use as today.
- **`ALLOWED_HOSTS`** — `['127.0.0.1']`, since a single-PC app only ever
  talks to itself.
- **Static files (the admin's CSS/JS)** — normally Django's dev server
  serves these automatically only when `DEBUG=True`. With `DEBUG=False`
  in the packaged app, add **`whitenoise`** (a small, well-established
  library made exactly for this — serving static files directly from a
  Django app without needing a separate web server) so the admin still
  looks right.
- **First login, with no terminal to run `createsuperuser`** — add a
  one-time setup page: if no admin account exists yet, the app opens
  straight to a simple "Create your admin login" form instead of the
  normal login page. After that first account is created, it behaves
  exactly like the admin login you already have.

**Built as:** `IS_PACKAGED` detection in `settings.py` (true when either
PyInstaller's `sys.frozen` flag is set, or the env var
`PAYROLL_DESKTOP_MODE=1` — useful for testing this without an actual
Windows build); `payroll_system/desktop_config.py` reads/creates
`config.ini` next to the database; a new `/setup/` page + `/` redirect
in `attendance/views.py`. Verified: normal dev mode is completely
unaffected; in simulated packaged mode, static files, daily entry,
payroll summary, and payslip PDFs all confirmed working over real HTTP
with `DEBUG=False`, and the full first-run → create admin → auto-login
→ subsequent-visits-skip-setup flow was tested end to end.

## Step 9.3 — The launcher ✅ done (except the window itself)

A new small script (not a Django view — this is what actually runs when
someone double-clicks the icon):

1. Set up Django, then run migrations automatically (equivalent to
   `manage.py migrate`, just done in code instead of typed) — so a
   future update to the app can ship a schema change and it applies
   itself on next launch, no manual step.
2. Start the Django app on a local port (e.g. `127.0.0.1:8642`), using
   **`waitress`** instead of the `manage.py runserver` you use for
   development — `runserver` is explicitly documented as unsuitable for
   anything beyond development; `waitress` is a small, pure-Python
   production-grade server that (unlike the more common `gunicorn`)
   actually runs on Windows.
3. Open a `pywebview` window pointed at that address — sized reasonably,
   titled "Payroll System," no address bar.
4. When that window is closed, shut everything down cleanly (no
   leftover background process still running).
5. While it's running, do the daily backup: copy `db.sqlite3` into a
   `backups\` folder next to it, once per calendar day, pruning anything
   older than 30 days — the same policy as `scripts/backup_db.sh`
   (Phase 7.3), just written in Python and triggered automatically on
   launch rather than needing Windows' Task Scheduler or a cron-like
   setup, since the app already opens daily for attendance entry anyway.
   `backup_db.sh` itself is a bash script and won't run on Windows
   without WSL or Git Bash — this replaces it for the desktop app
   specifically; the original stays relevant only if you ever run the
   LAN/server version from the original Phase 7 plan on Linux.

**Built as:** `desktop_app/launcher.py`. Everything is tested and
confirmed working here *except opening the actual window* — this dev
environment has no display (no GTK/QT), so `pywebview.start()` can't run
end-to-end here. What *is* verified: port-finding (falls back to an OS-assigned
port if the preferred one's taken), the once-daily backup logic (won't
double-back-up if run twice the same day, prunes old backups), and —
the important part — that `waitress` correctly serves the exact same
Django app real users will see, over real HTTP, with migrations applied
and `DEBUG=False` in effect. The `pywebview` call itself was confirmed
to reach the platform-specific window code and fail only on the missing
Linux GUI backend, which doesn't apply on the real Windows target (it
uses WebView2 there instead). Real confirmation of the window itself is
Step 9.6, on an actual Windows machine.

## Keeping the door open for multi-PC, later, cheaply

Since you might need multiple computers down the line, the launcher in
Step 9.3 is worth designing with that fork built in from day one, even
though only the single-PC path gets switched on now. Concretely:

- The launcher reads its behavior from one small settings file (e.g.
  `config.ini` next to the `.exe`), rather than having "run on my own,
  bound to 127.0.0.1" hardcoded into the script. That file says which
  address to bind the server to, and — the part that matters for later —
  a `mode` of either `standalone` (default, what ships now) or `client`.
- **In `standalone` mode** (today's build), nothing changes from
  everything described above: the launcher starts its own local Django
  server bound to `127.0.0.1` and its own local database, exactly as
  planned.
- **If a PC later needs to become the shared server,** switching it over
  is a one-line edit to that same config file (changing the bind address
  from `127.0.0.1` to the office network, plus opening one firewall
  port) — not new code, not a reinstall, not a rebuild.
- **A `client` build** (for every other computer that joins later) is a
  much smaller version of the same installer — no Django, no database,
  no `waitress` bundled at all, since it's not running a server of its
  own. It's just the `pywebview` window, pointed at whatever address that
  config file says the server lives at. This variant doesn't need to
  exist yet — only the fork point in today's design needs to exist, so
  building it later is additive rather than a rewrite of what's already
  working.
- **The database itself (SQLite) doesn't need to change** to support
  this — one server PC with one database file, reached over the network
  by everyone else's `client` windows, comfortably handles the scale
  here (70 employees, at most a couple of people ever entering data at
  once). A swap to something like PostgreSQL would only become worth
  discussing if it ever needs to handle many people saving at the exact
  same moment — Django doesn't care which database engine it's talking
  to, so that swap, if it's ever actually needed, is a settings change
  and a migration, not an application rewrite.

Net effect: today's single-PC build costs nothing extra to use, and
turning on multi-PC access later is a config edit plus a smaller/simpler
second installer — not a redesign.



## Step 9.4 — Package it with PyInstaller ✅ done

Bundles the launcher, Django itself, all its dependencies, and the
app's templates/static files into a single folder containing
`PayrollSystem.exe` plus its supporting files (a "onedir" build, as
opposed to a single giant `.exe` — onedir starts almost instantly;
a single-file build has to silently unpack itself somewhere temporary
on every single launch, adding a few seconds' delay each time, which
adds up over a year of daily use).

This step needs testing on an actual clean Windows machine that doesn't
have Python installed — the whole point is that it shouldn't need to.

**Built as:** `desktop_app/PayrollSystem.spec` + `desktop_app/build_windows.bat`
(runs `collectstatic` then `pyinstaller`, in order, with error-checking
between them) + a placeholder `desktop_app/assets/icon.ico`. Actually ran
the spec end to end (as a Linux build — PyInstaller can't cross-compile
a Windows `.exe` from here, so this doesn't replace the real Windows
test above, but it's real execution, not just a written spec): caught
and fixed a genuine bug where `whitenoise.storage` wasn't being bundled,
which crashed the frozen app on startup. After the fix, the frozen
build's migrations, daily backup, and `waitress`-served app all verified
working; it stops only at `pywebview`'s window step, for the expected
reason (no GTK/Qt on this Linux box — the real Windows target uses
WebView2 instead). Full breakdown in `docs/PHASE_9_TESTING_CHECKLIST.md`.

## Step 9.5 — Build a proper installer ✅ done

Using **Inno Setup** (free, the standard tool for this): takes the
folder from Step 9.4 and produces a single `PayrollSystemSetup.exe` that,
when run, installs to `Program Files`, adds a Start Menu entry (and
optionally a Desktop icon), and registers a proper uninstaller in
Windows' Add/Remove Programs.

One thing worth knowing upfront: since this won't be a
publicly-distributed, code-signed application, Windows SmartScreen will
show an "unrecognized publisher" warning the first time it's installed
(one click through "More info → Run anyway" and it's done). Getting rid
of that warning entirely means buying a code-signing certificate — worth
it for something sold publicly, overkill for one office's internal tool,
so the plan is to just note the click-through step rather than pay for
signing. Let me know if that's a hard requirement for you and I'll
factor it in.

**Built as:** `desktop_app/PayrollSystemSetup.iss`. Installs
`dist\PayrollSystem\` (Step 9.4's output) to Program Files, Start Menu
entry, optional Desktop-icon checkbox, real Add/Remove-Programs
uninstaller. `[UninstallDelete]` is scoped to `{app}` only, so
uninstalling never touches `C:\ProgramData\PayrollSystem\` — matches
Step 9.0's data-location choice; deleting salary records has to be a
deliberate, separate action, not a side effect of removing the program.
Compiling this and running the resulting installer both need Windows +
Inno Setup, so this is verified by inspection here and needs the same
real-machine pass as Step 9.6 below.

## Step 9.6 — Testing checklist

- Install on a clean Windows machine (no Python), confirm it launches
  without errors.
- Complete first-run setup (create the admin account), confirm it only
  appears once.
- Enter a day's attendance, run a month's payroll from the new in-app
  button (Step 9.1), download a payslip and a CSV — all from inside the
  window, no browser involved anywhere.
- Close the app, check no leftover process is still running in the
  background (Windows Task Manager).
- Reopen the app — confirm all the data from before is still there.
- Simulate an update: install a newer build over the old one, confirm
  data still isn't touched (it lives outside `Program Files`, per Step
  9.0).

**Status:** split into "done here" vs. "needs a real Windows machine" in
`docs/PHASE_9_TESTING_CHECKLIST.md` — everything that *can* be verified
without a Windows display has been (and caught the whitenoise bug
above); the items that are inherently Windows-only (the actual native
window, the actual installer GUI, Task Manager, SmartScreen) are listed
there as a short checklist for whenever you're at the machine to run
them — none of them require touching code first.

## Step 9.7 — Shipping updates later

Because the database lives in `ProgramData` rather than inside the
installed program folder, running a newer version of the installer over
an old one upgrades the app in place without touching any existing
data — the same idea as Phase 7.3's backup design, just extended to the
whole app, not only its database.

**Status:** true by construction, nothing new to build — Step 9.2 put
the database outside Program Files specifically so this would be the
case. Listed as the last item in `docs/PHASE_9_TESTING_CHECKLIST.md`
("simulate an update") as the one thing worth actually confirming on
Windows rather than just trusting the reasoning.

---

## What I need from you to start

Nothing, really — the defaults above (single PC today with the
multi-PC fork built in but dormant, `ProgramData`, a real installer) are
reasonable and I'll proceed with them unless you tell me otherwise. Say
the word whenever you want me to start on Step 9.1.
