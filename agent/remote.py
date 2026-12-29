"""What can be reached from outside: Tailscale and Cloudflare Tunnel. Read-only."""
import json
import re
import subprocess
import time
from urllib.parse import urlsplit

try:
    from . import docker_manager as dm
except ImportError:
    import docker_manager as dm

CONFIG = re.compile(r'Updated to new configuration config="((?:[^"\\]|\\.)*)"')
_CACHE = {"at": 0, "data": None}


def tailscale():
    try:
        result = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True,
                                timeout=6, check=False)
        data = json.loads(result.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {"installed": False, "running": False, "devices": []}
    devices = []
    for peer, own in [(data.get("Self") or {}, True)] + [(p, False) for p in (data.get("Peer") or {}).values()]:
        if peer:
            devices.append({"name": str(peer.get("HostName") or "")[:80], "os": str(peer.get("OS") or "")[:30],
                            "address": str((peer.get("TailscaleIPs") or [""])[0])[:60],
                            "online": bool(peer.get("Online")), "self": own})
    return {"installed": True, "running": data.get("BackendState") == "Running",
            "devices": sorted(devices, key=lambda d: (not d["self"], not d["online"], d["name"]))[:100]}


def parse_routes(log):
    """cloudflared logs its remote configuration; keep the most recent one."""
    found = CONFIG.findall(log)
    if not found:
        return []
    try:
        config = json.loads(json.loads('"' + found[-1] + '"'))
    except ValueError:
        return []
    routes = []
    for rule in config.get("ingress", []) if isinstance(config, dict) else []:
        host, service = rule.get("hostname"), str(rule.get("service") or "")
        if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9.*-]{1,253}", host):
            continue
        url = urlsplit(service)
        try:
            port = url.port or {"http": 80, "https": 443}.get(url.scheme)
        except ValueError:
            port = None
        routes.append({"hostname": host, "path": str(rule.get("path") or "")[:120], "service": service[:200],
                       "target": url.hostname or "", "port": port})
    return routes[:100]


def tunnels():
    snap = dm.inventory()
    items = []
    for c in snap["containers"]:
        if "cloudflared" not in c["image"].lower():
            continue
        routes = []
        if c["state"] == "running":
            try:
                result = subprocess.run(["docker", "logs", c["name"]], stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, timeout=12, check=False)
                routes = parse_routes(result.stdout.decode("utf-8", "replace"))
            except (OSError, subprocess.TimeoutExpired):
                pass
        items.append({"name": c["name"], "running": c["state"] == "running", "routes": routes})
    return items


def status(refresh=False):
    if refresh or not _CACHE["data"] or time.monotonic() - _CACHE["at"] > 300:
        _CACHE.update(at=time.monotonic(), data=tunnels())
    return {"tailscale": tailscale(), "tunnels": _CACHE["data"]}
