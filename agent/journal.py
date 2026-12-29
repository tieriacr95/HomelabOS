"""Read-only journal search with fixed, validated filters."""
import json
import re
import subprocess

try:
    from .docker_manager import ANSI
except ImportError:
    from docker_manager import ANSI

UNIT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.@:\\-]{0,200}\.(service|timer|socket|scope|mount|target)\Z")
SINCE = {"1h": "-1h", "6h": "-6h", "24h": "-24h", "7d": "-7d", "30d": "-30d"}
PRIORITIES = {"all": None, "warning": "warning", "err": "err", "crit": "crit"}


def search(unit="", scope="system", since="24h", priority="all", text="", limit=200):
    if since not in SINCE or priority not in PRIORITIES or scope not in ("system", "user"):
        raise ValueError("invalid_filter")
    if (unit and not UNIT.fullmatch(unit)) or len(text) > 100 or not 1 <= limit <= 500:
        raise ValueError("invalid_filter")
    argv = ["journalctl", "--no-pager", "-q", "-r", "-o", "json", "--since", SINCE[since],
            "-n", str(limit), "--output-fields=MESSAGE,PRIORITY,_SYSTEMD_UNIT,_SYSTEMD_USER_UNIT,SYSLOG_IDENTIFIER"]
    if unit:
        argv.append(("--user-unit=" if scope == "user" else "--unit=") + unit)
    if PRIORITIES[priority]:
        argv.append("--priority=" + PRIORITIES[priority])
    if text:
        # A literal search: the user's text is never interpreted as a pattern.
        argv += ["--case-sensitive=false", "--grep=" + re.sub(r"([^\w\s])", r"\\\1", text)]
    try:
        result = subprocess.run(argv, capture_output=True, timeout=20, check=False)
    except subprocess.TimeoutExpired:
        return {"items": [], "error": "La búsqueda tardó demasiado. Reduce el periodo o elige un servicio."}
    except OSError:
        return {"items": [], "error": "journalctl no está disponible"}
    items = []
    for line in result.stdout.decode("utf-8", "replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        message = row.get("MESSAGE") or ""
        if isinstance(message, list):  # Non-UTF-8 messages arrive as byte arrays.
            message = bytes(message).decode("utf-8", "replace")
        items.append({"at": int(row.get("__REALTIME_TIMESTAMP", 0)) // 1_000_000,
                      "priority": int(row.get("PRIORITY", 6)),
                      "unit": str(row.get("_SYSTEMD_USER_UNIT") or row.get("_SYSTEMD_UNIT")
                                  or row.get("SYSLOG_IDENTIFIER") or "")[:120],
                      "message": ANSI.sub("", str(message))[:2000]})
    # journalctl exits with 1 when a --grep has no matches.
    failed = result.returncode not in (0, 1) and not items
    return {"items": items, "error": "No se pudo leer el journal" if failed else None}
