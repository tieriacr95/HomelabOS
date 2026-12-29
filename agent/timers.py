"""systemd timers with the outcome of their last run. User timers can be run now."""
import json
import re
import subprocess
import time

NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.@:-]{0,150}\.timer\Z")


def command(*argv, timeout=10):
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
        return result.returncode, result.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""


def _results(scope, units):
    """One systemctl call for every service: blocks come back in the order asked."""
    if not units:
        return {}
    _, out = command("systemctl", "--" + scope, "show", *units, "-p", "Id", "-p", "Result",
                     "-p", "ActiveState", "-p", "ExecMainStatus")
    found = {}
    for block in out.split("\n\n"):
        row = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if row.get("Id"):
            found[row["Id"]] = row
    return found


def inventory():
    items, errors = [], []
    for scope in ("user", "system"):
        code, out = command("systemctl", "--" + scope, "list-timers", "--all", "--output=json", "--no-pager")
        try:
            rows = json.loads(out) if code == 0 else None
        except ValueError:
            rows = None
        if rows is None:
            errors.append(scope)
            continue
        rows = [r for r in rows if NAME.fullmatch(str(r.get("unit", "")))][:100]
        details = _results(scope, [r["activates"] for r in rows if r.get("activates")])
        for row in rows:
            detail = details.get(row.get("activates"), {})
            last = (row.get("last") or 0) // 1_000_000
            state = ("running" if detail.get("ActiveState") in ("active", "activating") else
                     "never" if not last else "ok" if detail.get("Result") == "success" else "failed")
            items.append({"name": row["unit"], "service": row.get("activates") or "", "scope": scope,
                          "next": (row.get("next") or 0) // 1_000_000 or None, "last": last or None,
                          "state": state, "exit_code": detail.get("ExecMainStatus"),
                          "runnable": scope == "user"})
    return {"items": items, "errors": errors, "timestamp": int(time.time())}


def run_now(name, text):
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("invalid_timer")
    if text != "EJECUTAR " + name:
        raise PermissionError("confirmation_required")
    match = next((t for t in inventory()["items"] if t["name"] == name and t["scope"] == "user"), None)
    if not match or not match["service"]:
        raise LookupError("timer_not_found")
    code, _ = command("systemctl", "--user", "start", "--no-block", match["service"])
    if code:
        raise RuntimeError("timer_start_failed")
    return {"ok": True}
