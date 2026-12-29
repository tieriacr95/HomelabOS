"""Everything this host serves, grouped as the owner thinks of it.

A service is a compose project, a standalone container or one of the owner's
own systemd user units. Monitoring is chosen per service: entries come from
config/services.json (kept by hand) plus a private file written from the panel.
"""
import ipaddress
import json
import os
import re
import socket
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

try:
    from . import backup_manager, docker_manager as dm, enhancements, privileged, remote
except ImportError:
    import backup_manager
    import docker_manager as dm
    import enhancements
    import privileged
    import remote

BASE = Path(__file__).resolve().parent.parent / "config/services.json"
EXTRA = Path.home() / ".config/homelabos/services.json"
UNITS = Path.home() / ".config/systemd/user"
PUBLISHED = re.compile(r"(?:(\d+\.\d+\.\d+\.\d+|\[[0-9a-f:]*\]):)?(\d+)->\d+/tcp")
WEB_HINTS = ("web", "proxy", "front", "nginx", "app", "ui")
LOCK = threading.Lock()


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [x for x in data if isinstance(x, dict) and isinstance(x.get("name"), str)
                and isinstance(x.get("url"), str)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def monitored():
    """Hand-written entries win over panel entries for the same address."""
    result, seen = [], set()
    for source, path in (("file", BASE), ("panel", EXTRA)):
        for entry in _read(path):
            if entry.get("enabled", True) and entry["url"] not in seen:
                seen.add(entry["url"])
                result.append({"name": entry["name"][:60], "url": entry["url"][:300], "source": source})
    return result[:60]


def panel_entries():
    return _read(EXTRA)


def port_of(url):
    try:
        parts = urlsplit(url)
        return parts.port or {"http": 80, "https": 443}.get(parts.scheme)
    except ValueError:
        return None


def _listening():
    """TCP ports by process ID. Only the owner's processes are visible.

    The agent's private namespace hides which process owns a socket, so ss
    runs outside it.
    """
    try:
        out = subprocess.run(privileged.outside("ss", "-Hltnp"), capture_output=True, text=True, timeout=6, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    ports = {}
    for line in out.splitlines():
        fields = line.split()
        port = fields[3].rsplit(":", 1)[-1] if len(fields) > 3 else ""
        for pid in re.findall(r"pid=(\d+)", line):
            if port.isdigit():
                ports.setdefault(int(pid), set()).add(int(port))
    return ports


def _unit_pids(unit):
    _, group, _ = enhancements.command("systemctl", "--user", "show", unit, "-p", "ControlGroup", "--value")
    try:
        path = Path("/sys/fs/cgroup") / group.strip().lstrip("/") / "cgroup.procs"
        return [int(x) for x in path.read_text().split()]
    except (OSError, ValueError):
        return []


def discover(allowed=frozenset(), units_allowed=frozenset()):
    services, listening = {}, _listening()
    snap = dm.inventory(allowed)
    for c in snap["containers"]:
        project = c["project"]
        # Stopped one-off containers are leftovers, not services: see Limpieza.
        if not project and c["state"] != "running":
            continue
        ident = "project:" + project if project else "container:" + c["name"]
        entry = services.setdefault(ident, {
            "id": ident, "name": project or c["name"], "kind": "docker", "containers": [], "ports": [],
            "critical": False, "hosts": set()})
        entry["hosts"] |= {c["name"], c["service"]} - {""}
        entry["containers"].append({"name": c["name"], "state": c["state"], "status": c["status"],
                                    "image": c["image"], "allowed": bool(c["allowed_actions"])})
        entry["critical"] |= bool(c["critical_reason"])
        rank = 0 if any(h in (c["service"] or c["name"]).lower() for h in WEB_HINTS) else 1
        for _, port in PUBLISHED.findall(c["ports"]):
            if [rank, int(port)] not in entry["ports"]:
                entry["ports"].append([rank, int(port)])
        if not c["ports"] and c["state"] == "running":  # Host networking publishes nothing.
            code, pid, _ = dm.command("docker", "inspect", "--format", "{{.State.Pid}} {{.HostConfig.NetworkMode}}", c["name"])
            pid, _, mode = pid.strip().partition(" ")
            if code == 0 and mode == "host" and pid.isdigit():
                entry["ports"] += [[rank, p] for p in sorted(listening.get(int(pid), ()))]
    own = {p.name for p in UNITS.glob("*.service")} if UNITS.is_dir() else set()
    groups = enhancements.systemd_units(units_allowed)["groups"]
    timers = {p.stem for p in UNITS.glob("*.timer")} if own else set()
    for unit in next((g["items"] for g in groups if g["scope"] == "user"), []):
        name = unit["name"]
        if name not in own or name[:-8] in timers or not enhancements.UNIT_RE.fullmatch(name):
            continue
        ports = sorted({p for pid in _unit_pids(name) for p in listening.get(pid, ())})
        services["unit:" + name] = {
            "id": "unit:" + name, "name": name[:-8], "kind": "systemd", "containers": [], "unit": name,
            "state": unit["active"], "allowed": unit["manageable"], "critical": False, "hosts": set(),
            "ports": [[0, p] for p in ports]}
    return services, snap


def _is_this_host(address):
    """Only a local address can be bound. Listing interfaces needs netlink, which the sandbox denies."""
    if address == "localhost":
        return True
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind((str(ipaddress.IPv4Address(address)), 0))
        return True
    except (OSError, ValueError):
        return False


def public_urls(services, tunnels):
    """Match tunnel routes to services: by port when they point at this machine,
    by container name otherwise. An ambiguous name is left unmatched."""
    found = {}
    for route in (r for t in tunnels for r in t["routes"]):
        if route["path"]:
            continue
        if _is_this_host(route["target"]):
            matches = [i for i, s in services.items() if route["port"] in [p for _, p in s["ports"]]]
        else:
            matches = [i for i, s in services.items() if route["target"] in s["hosts"]]
        if len(matches) == 1:
            found.setdefault(matches[0], "https://" + route["hostname"])
    return found


def catalog(allowed=frozenset(), units_allowed=frozenset()):
    services, snap = discover(allowed, units_allowed)
    public = public_urls(services, remote.status()["tunnels"])
    conf, _ = backup_manager.settings()
    sources = conf["sources"] if conf else []
    last = next((j.get("finished") for j in backup_manager.jobs()
                 if j.get("operation") == "backup" and j.get("state") == "success"), None)
    watch, used = monitored(), set()
    items = []
    for service in services.values():
        ports = [p for _, p in sorted(service["ports"])]
        service["ports"] = list(dict.fromkeys(ports))
        service["monitors"] = [w for w in watch if port_of(w["url"]) in service["ports"]]
        used |= {w["url"] for w in service["monitors"]}
        service["public_url"] = public.get(service["id"])
        service.pop("hosts")
        if service["kind"] == "docker":
            running = sum(c["state"] == "running" for c in service["containers"])
            total = len(service["containers"])
            service["state"] = "active" if running == total else "stopped" if not running else "partial"
            names = {c["name"] for c in service["containers"]}
            prefix = service["name"] + "_"
            service["backup"] = [s["name"] for s in sources if s.get("type") != "directory" and (
                s.get("name") in names or str(s.get("name", "")).startswith(prefix))]
            service["allowed"] = all(c["allowed"] for c in service["containers"])
        else:
            service["backup"] = []
        items.append(service)
    return {"docker": snap["connected"], "backup_at": last,
            "items": sorted(items, key=lambda s: s["name"].lower()),
            "unmatched": [w for w in watch if w["url"] not in used]}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _speaks_http(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        opener.open(url, timeout=4).close()
        return True
    except urllib.error.HTTPError as exc:
        return exc.code < 500
    except (OSError, ValueError):
        return False
    except Exception:  # http.client raises its own types for non-HTTP replies.
        return False


def _write(entries):
    EXTRA.parent.mkdir(parents=True, exist_ok=True)
    temporary = EXTRA.with_suffix(".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(entries, handle, ensure_ascii=False, indent=2)
    temporary.replace(EXTRA)


def watch(ident, port):
    """The address is built here from a discovered port, never taken from the browser."""
    services, _ = discover()
    service = services.get(ident)
    if not service:
        raise LookupError("service_not_found")
    if port not in [p for _, p in service["ports"]]:
        raise ValueError("port_not_published")
    url = f"http://127.0.0.1:{port}/"
    if not _speaks_http(url):
        raise RuntimeError("not_http")
    with LOCK:
        entries = _read(EXTRA)
        if port not in [port_of(w["url"]) for w in monitored()]:
            _write(entries + [{"name": service["name"][:60], "url": url, "enabled": True}])
    return {"ok": True}


def unwatch(url):
    with LOCK:
        entries = _read(EXTRA)
        kept = [e for e in entries if e["url"] != url]
        if len(kept) == len(entries):
            raise LookupError("defined_in_file" if any(e["url"] == url for e in _read(BASE)) else "service_not_found")
        _write(kept)
    return {"ok": True}
