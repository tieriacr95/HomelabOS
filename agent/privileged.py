"""Run the root-owned helpers without giving up the agent's sandbox.

sudo cannot work inside this unit (NoNewPrivileges and a private user
namespace), so each call runs in a transient user unit that contains nothing
but `sudo -n <helper> <fixed arguments>`. sudoers and the helper decide.
"""
import os
import subprocess
import time

DIRECTORY = "/usr/local/libexec/homelabos/"
SYSTEM_HELPER = DIRECTORY + "system-helper"
ERRORS = {"change_pending", "no_change", "revert_timer_failed", "firewall_rejected",
          "nothing_pending", "already_reverted", "power_failed"}
_CACHE = {}


def outside(*argv):
    """A fixed command in its own transient unit, outside this unit's namespaces."""
    return ["systemd-run", "--user", "--quiet", "--wait", "--pipe", "--collect", *argv]


def wrap(*argv):
    return outside("sudo", "-n", *argv)


def _run(argv, timeout):
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
        return result.returncode, result.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""


def authorized(helper, *args):
    """Whether sudoers grants this exact command. Nothing is executed."""
    key, now = (helper, args), time.monotonic()
    if key in _CACHE and now - _CACHE[key][0] < 60:
        return _CACHE[key][1]
    granted = os.path.isfile(helper) and _run(wrap("-l", helper, *args), 8)[0] == 0
    _CACHE[key] = (now, granted)
    return granted


def system(*args, timeout=40):
    if not authorized(SYSTEM_HELPER, "ping"):
        raise PermissionError("system_helper_missing")
    code, out = _run(wrap(SYSTEM_HELPER, *args), timeout)
    if code:
        raise RuntimeError(out if out in ERRORS else "helper_failed")
