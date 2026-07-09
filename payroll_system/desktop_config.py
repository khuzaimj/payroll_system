"""
Shared config loader for the desktop app (Step 9.2/9.3).

Read by both settings.py (to determine ALLOWED_HOSTS) and the desktop
launcher (to know which host/port to actually bind, or which server to
connect to -- Step 9.3.1's multi-PC mode) -- kept in one place so the
multi-PC upgrade is a config.ini edit, not a code change.
"""
import configparser
from pathlib import Path

DEFAULTS = {
    # 'standalone' (default): this PC runs its own local server and its
    # own local database -- everything Steps 9.0-9.3 describe.
    # 'client': this PC runs no server and no database of its own --
    # it just opens a window pointed at server_host below, which must
    # be another PC on the network running in 'standalone' mode (or,
    # in principle, a Linux server running the same Django app some
    # other way -- 'client' mode doesn't care what's on the other end,
    # only that something is listening there).
    'mode': 'standalone',
    # Which network interface(s) this PC's server listens on -- only
    # read when mode=standalone. '127.0.0.1' (default) means only this
    # PC can reach it. '0.0.0.0' means every network interface this PC
    # has, which is what lets other PCs on the office network connect --
    # that's the "one-line edit" the plan refers to for turning this PC
    # into the shared server. You'll also need to open this port
    # (inbound) in Windows Firewall, and update allowed_hosts below.
    'bind_host': '127.0.0.1',
    'port': '8642',
    # A comma-separated list of hostnames/IPs this PC will accept
    # requests addressed to -- Django rejects anything not on this list
    # as a security measure (see Django's ALLOWED_HOSTS docs). Only
    # read when mode=standalone. If you set bind_host to 0.0.0.0 above,
    # add this PC's LAN IP (or hostname) here too, e.g.:
    #     allowed_hosts = 127.0.0.1, 192.168.1.50
    # Client PCs connect using whatever address you put here, so make
    # sure server_host on each client (below) matches one of these.
    'allowed_hosts': '127.0.0.1',
    # Only read when mode=client: the server PC's address (the same one
    # you added to that PC's allowed_hosts above), e.g.:
    #     server_host = 192.168.1.50
    # Leave blank in standalone mode -- it's ignored there.
    'server_host': '',
}

# Written into config.ini above the [server] section on first creation,
# so the file explains itself to whoever opens it later -- configparser
# doesn't preserve hand-written comments across a read+write round trip,
# which is why this is assembled as plain text rather than generated
# from DEFAULTS' own comments (see above) via configparser.write().
_FILE_HEADER = """\
# Payroll System -- desktop app configuration
#
# This file controls how the app runs on THIS PC. Most installs never
# need to touch it -- it's only relevant if more than one computer in
# the office needs to use the app (see docs/PHASE_9_DESKTOP_APP_PLAN.md,
# "Keeping the door open for multi-PC, later, cheaply").
#
# Quick reference:
#   - Leave everything as-is for a single, standalone PC (the default).
#   - To make THIS PC the shared server other PCs connect to:
#       mode = standalone          (unchanged)
#       bind_host = 0.0.0.0
#       allowed_hosts = 127.0.0.1, <this PC's LAN IP>
#     ...then open this port (see 'port' below) inbound in Windows
#     Firewall, and restart the app.
#   - To make ANOTHER PC connect to that shared server instead of
#     running its own copy, edit THAT PC's config.ini:
#       mode = client
#       server_host = <the server PC's LAN IP, matching allowed_hosts above>
#     ...then restart the app on that PC. It will not create its own
#     database or run its own server -- it only opens a window pointed
#     at the server.
#
# Changes take effect the next time the app is launched, not while
# it's already running.

"""


def load_config(config_path: Path):
    """
    Load config.ini from config_path (a pathlib.Path), creating it with
    the defaults above (plus the explanatory header) on first run if it
    doesn't exist yet, so it's a real, editable file sitting next to the
    database rather than something invisible baked into the app.
    """
    parser = configparser.ConfigParser()
    parser['server'] = dict(DEFAULTS)

    if config_path.exists():
        parser.read(config_path)
    else:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        with open(config_path, 'w') as f:
            f.write(_FILE_HEADER)
            parser.write(f)

    return parser['server']


def is_client_mode(config) -> bool:
    """True if this PC should connect to another PC's server instead of
    running its own -- see the 'mode' key above."""
    return config['mode'].strip().lower() == 'client'
