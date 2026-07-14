"""
Step 9.3 -- the desktop app launcher.

This is NOT used by `manage.py runserver` -- it's what the packaged
Windows .exe (Step 9.4) actually runs when someone double-clicks the
icon. By default (mode=standalone in config.ini) it starts the same
Django app used throughout this project in the background, then opens
a plain native window pointed at it (no browser chrome, via pywebview),
and shuts everything down cleanly when that window is closed.

Step 9.3.1 (multi-PC): if config.ini has mode=client instead, this PC
runs no server and no database of its own -- it just opens a window
pointed at another PC's server. See payroll_system/desktop_config.py.

Can be run directly for testing without a PyInstaller build:

    PAYROLL_DESKTOP_MODE=1 python desktop_app/launcher.py

(the real packaged .exe sets PAYROLL_DESKTOP_MODE itself by virtue of
sys.frozen being set by PyInstaller -- see settings.py.)
"""
import os
import shutil
import socket
import sys
import threading
import time
from datetime import date, timedelta
from pathlib import Path

# Make the Django project importable whether this is run from source
# (`python desktop_app/launcher.py`) or from inside a PyInstaller bundle.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'payroll_system.settings')
# Belt-and-braces: sys.frozen (set by PyInstaller) already triggers
# packaged-mode settings, but setting this too means the exact same code
# path can be exercised by running this script directly, e.g. for testing.
os.environ.setdefault('PAYROLL_DESKTOP_MODE', '1')

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402


def find_free_port(preferred_port, host='127.0.0.1'):
    """Use the preferred port if it's free; otherwise let the OS pick one."""
    for port in (preferred_port, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError('Could not find a free port to run on.')


def run_daily_backup():
    """
    Step 9.3/7.3: copy db.sqlite3 into DATA_DIR/backups/ once per
    calendar day, pruning anything older than 30 days -- the same policy
    as scripts/backup_db.sh, just in pure Python so it also runs on
    Windows (the shell script needs WSL/Git Bash there), and triggered
    automatically on launch rather than needing Task Scheduler, since
    the app already opens daily for attendance entry anyway.
    """
    db_path = Path(settings.DATABASES['default']['NAME'])
    if not db_path.exists():
        return  # first-ever launch, nothing to back up yet

    backups_dir = Path(settings.DATA_DIR) / 'backups'
    backups_dir.mkdir(parents=True, exist_ok=True)

    marker = backups_dir / '.last_backup_date'
    today_str = date.today().isoformat()
    if marker.exists() and marker.read_text().strip() == today_str:
        return  # already backed up today

    dest = backups_dir / f'db-{today_str}.sqlite3'
    shutil.copy2(db_path, dest)
    marker.write_text(today_str)

    cutoff = date.today() - timedelta(days=30)
    for f in backups_dir.glob('db-*.sqlite3'):
        try:
            file_date = date.fromisoformat(f.stem.replace('db-', ''))
        except ValueError:
            continue
        if file_date < cutoff:
            f.unlink()


def start_server(host, port):
    """Runs forever (until the process exits) -- call this in a thread."""
    from waitress import serve

    from payroll_system.wsgi import application

    serve(application, host=host, port=port)


def wait_until_serving(host, port, timeout=10):
    """Poll the port until the server is actually accepting connections,
    rather than opening the window against a guess of how long startup
    takes."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            try:
                s.connect((host, port))
                return True
            except OSError:
                time.sleep(0.1)
    return False


def show_error_window(title, message):
    """
    A plain, dependency-free way to show a fatal config problem to
    someone who has no console to read (Step 9.0/9.3) -- built as raw
    HTML passed straight to pywebview rather than e.g. tkinter, since
    tkinter is deliberately excluded from the PyInstaller build (see
    desktop_app/PayrollSystem.spec) to keep the bundle smaller.
    """
    import webview

    html = f"""
    <html><body style="font-family: sans-serif; padding: 2rem; max-width: 640px;">
    <h2 style="color: #b91c1c;">{title}</h2>
    <p style="white-space: pre-line; line-height: 1.5;">{message}</p>
    </body></html>
    """
    webview.create_window('Payroll System -- Setup needed', html=html, width=700, height=420)
    webview.start()


def run_client_mode(config):
    """
    Step 9.3.1 (multi-PC): this PC runs no server and no database of
    its own -- it just opens a window pointed at another PC's server.
    See payroll_system/desktop_config.py for how 'mode' and
    'server_host' get set.
    """
    server_host = config['server_host'].strip()
    port = config['port']

    if not server_host:
        show_error_window(
            'server_host is not set',
            "This PC is configured to connect to another computer's Payroll "
            "System (mode = client), but no server_host is set in "
            "config.ini.\n\n"
            "Open config.ini next to this app (see the folder this shortcut "
            "points to) and set server_host to the other computer's network "
            "address, e.g.:\n\n    server_host = 192.168.1.50\n\n"
            "Then restart this app."
        )
        return

    import webview
    webview.settings['ALLOW_DOWNLOADS'] = True

    webview.create_window(
        'Payroll System',
        f'http://{server_host}:{port}/',
        width=1280,
        height=840,
        min_size=(900, 600),
    )
    webview.start()


def run_standalone_mode(config):
    """Steps 9.0-9.3: this PC runs its own server and its own database
    -- the default, single-PC behavior."""
    call_command('migrate', interactive=False, verbosity=0)
    run_daily_backup()

    bind_host = config['bind_host']
    port = find_free_port(int(config['port']), host=bind_host)

    server_thread = threading.Thread(target=start_server, args=(bind_host, port), daemon=True)
    server_thread.start()

    if not wait_until_serving(bind_host if bind_host != '0.0.0.0' else '127.0.0.1', port):
        raise RuntimeError('Server did not start in time.')

    import webview
    webview.settings['ALLOW_DOWNLOADS'] = True

    webview.create_window(
        'Payroll System',
        f'http://127.0.0.1:{port}/',
        width=1280,
        height=840,
        min_size=(900, 600),
    )
    webview.start()
    # webview.start() blocks until the window is closed; once it returns,
    # the script (and with it, the daemon server thread) simply exits.


def main():
    from payroll_system.desktop_config import is_client_mode, load_config

    config = load_config(Path(settings.DATA_DIR) / 'config.ini')

    # Deliberately checked before anything else runs: client mode must
    # never call migrate, never run the backup, and never bind a local
    # port -- all three assume this PC owns a database, which in client
    # mode it doesn't (see desktop_config.py).
    if is_client_mode(config):
        run_client_mode(config)
    else:
        run_standalone_mode(config)


if __name__ == '__main__':
    main()
