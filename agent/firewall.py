"""firewalld rules for active zones. Changes undo themselves unless confirmed."""
import re
import subprocess

try:
    from . import privileged
except ImportError:
    import privileged

PORT = re.compile(r"(\d{1,5})(?:-(\d{1,5}))?/(tcp|udp)\Z")
SERVICE = re.compile(r"[a-z0-9][a-z0-9_-]{0,40}\Z")
# Zones whose rules belong to other software.
MANAGED = {"docker", "libvirt", "libvirt-routed"}
TIMER = "homelabos-fw-revert.timer"


def command(*argv):
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=8, check=False)
        return result.returncode, result.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""


def _pending():
    _, out = command("systemctl", "show", TIMER, "-p", "ActiveState", "-p", "Description")
    info = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    rule = info.get("Description", "").split()
    if info.get("ActiveState") != "active" or len(rule) != 4:
        return None
    return dict(zip(("verb", "zone", "kind", "value"), rule))


def status():
    code, out = command("firewall-cmd", "--get-active-zones")
    if code:
        return {"running": False, "zones": [], "pending": None, "available": False}
    zones = []
    for line in out.splitlines():
        if not line or line[0].isspace():
            continue
        name = line.split()[0]
        if name in MANAGED or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name):
            continue
        zones.append({"name": name,
                      "ports": command("firewall-cmd", "--zone=" + name, "--list-ports")[1].split(),
                      "services": command("firewall-cmd", "--zone=" + name, "--list-services")[1].split()})
    return {"running": True, "zones": zones, "pending": _pending(),
            "available": privileged.authorized(privileged.SYSTEM_HELPER, "ping")}


def phrase(verb, value):
    return ("ABRIR " if verb == "add" else "CERRAR ") + value


def change(verb, zone, kind, value, text):
    if verb not in ("add", "remove") or kind not in ("port", "service") or not isinstance(value, str):
        raise ValueError("invalid_rule")
    if kind == "service":
        valid = SERVICE.fullmatch(value)
    else:
        match = PORT.fullmatch(value)
        valid = match and 1 <= int(match[1]) <= int(match[2] or match[1]) <= 65535
    if not valid:
        raise ValueError("invalid_rule")
    if text != phrase(verb, value):
        raise PermissionError("confirmation_required")
    if zone not in {z["name"] for z in status()["zones"]}:
        raise ValueError("zone_not_active")
    privileged.system("firewall-try", verb, zone, kind, value)
    return {"ok": True, "seconds": 90}


def resolve(keep):
    privileged.system("firewall-confirm" if keep else "firewall-undo")
    return {"ok": True}
