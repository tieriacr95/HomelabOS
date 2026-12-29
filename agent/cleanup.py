"""See what uses disk space and remove chosen Docker leftovers.

Only stopped containers, unused images and build cache can be removed, each one
selected by the user. Volumes are listed but never deleted: they hold data.
"""
import json
import re
import subprocess
import threading
import time

import psutil

try:
    from . import docker_manager as dm
except ImportError:
    import docker_manager as dm

ID = re.compile(r"(sha256:)?[a-f0-9]{12,64}\Z")
AUTOMATIC = re.compile(r"[a-z]+_[a-z]+\d*\Z")
PHRASE = "BORRAR SELECCIÓN"
LOCK = threading.Lock()
SCANS = {}
SCANNING = None


def inspect(kind, ids, template):
    if not ids:
        return []
    code, out, _ = dm.command("docker", kind, "inspect", "--format", template, *ids, timeout=25)
    rows = []
    for line in out.splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def inventory():
    containers, error = dm.json_lines("ps", "-a", "--no-trunc", "--size", "--format", "{{json .}}", timeout=40)
    if error:
        return {"connected": False, "error": error, "containers": [], "images": [], "volumes": [], "cache": None}
    used = {row[0] for row in inspect(
        "container", [c["ID"] for c in containers], '[{{json .Image}}]')}
    stopped = [{
        "id": c["ID"], "name": c.get("Names", "").lstrip("/")[:128], "image": c.get("Image", "")[:200],
        "status": c.get("Status", "")[:80], "size": c.get("Size", "")[:60],
        "project": re.search(r"com\.docker\.compose\.project=([^,]*)", c.get("Labels", "") or "")[1]
                   if "com.docker.compose.project=" in (c.get("Labels") or "") else "",
        "automatic": bool(AUTOMATIC.fullmatch(c.get("Names", "")))}
        for c in containers if c.get("State") in ("exited", "created", "dead")]
    images, _ = dm.json_lines("image", "ls", "--no-trunc", "--format", "{{json .}}")
    unused = {}
    for i in images:
        if i.get("ID") in used or not ID.fullmatch(i.get("ID", "")):
            continue
        tag = "" if i.get("Repository") == "<none>" else f"{i.get('Repository')}:{i.get('Tag')}"
        entry = unused.setdefault(i["ID"], {"id": i["ID"], "tags": [], "size": i.get("Size", "")[:40],
                                            "created": i.get("CreatedSince", "")[:60]})
        if tag:
            entry["tags"].append(tag[:200])
    volumes, _ = dm.json_lines("volume", "ls", "--filter", "dangling=true", "--format", "{{json .}}")
    totals, _ = dm.json_lines("system", "df", "--format", "{{json .}}", timeout=40)
    cache = next((t for t in totals if t.get("Type") == "Build Cache"), None)
    return {"connected": True, "error": None, "containers": stopped, "images": list(unused.values()),
            "volumes": [v.get("Name", "")[:200] for v in volumes], "phrase": PHRASE,
            "cache": {"size": cache.get("Size"), "reclaimable": cache.get("Reclaimable")} if cache else None}


def remove(containers, images, cache, text):
    if text != PHRASE:
        raise PermissionError("confirmation_required")
    if not isinstance(containers, list) or not isinstance(images, list) or not isinstance(cache, bool):
        raise ValueError("invalid_selection")
    if len(containers) + len(images) > 200 or not all(
            isinstance(x, str) and ID.fullmatch(x) for x in containers + images):
        raise ValueError("invalid_selection")
    # Recalculate now: something may have started since the page was opened.
    now = inventory()
    if not now["connected"]:
        raise RuntimeError("docker_unavailable")
    if not set(containers) <= {c["id"] for c in now["containers"]} or \
            not set(images) <= {i["id"] for i in now["images"]}:
        raise LookupError("selection_changed")
    done, failed = 0, []
    for ident in containers:  # No --force and no --volumes, ever.
        code, _, err = dm.command("docker", "rm", ident, timeout=60)
        done, failed = (done + 1, failed) if code == 0 else (done, failed + [err.strip()[:160]])
    tags = {i["id"]: i["tags"] for i in now["images"]}
    for ident in images:
        # An image with several tags is removed one tag at a time, still without --force.
        for ref in tags.get(ident) or [ident]:
            code, _, err = dm.command("docker", "image", "rm", ref, timeout=120)
            if code:
                failed.append(err.strip()[:160])
                break
        else:
            done += 1
    if cache:
        code, _, err = dm.command("docker", "builder", "prune", "--force", timeout=600)
        done, failed = (done + 1, failed) if code == 0 else (done, failed + [err.strip()[:160]])
    return {"ok": not failed, "removed": done, "failed": failed[:20]}


def _worker(mount):
    global SCANNING
    items, error = [], None
    try:
        # One filesystem, lowest I/O priority; permission errors are expected.
        result = subprocess.run(
            ["nice", "-n", "19", "ionice", "-c", "3", "du", "-xk", "--max-depth=2", mount],
            capture_output=True, text=True, errors="replace", timeout=900, check=False)
        rows = []
        for line in result.stdout.splitlines():
            size, _, path = line.partition("\t")
            if size.isdigit() and path != mount:
                rows.append({"path": path[:300], "bytes": int(size) * 1024})
        items = sorted(rows, key=lambda r: r["bytes"], reverse=True)[:40]
    except subprocess.TimeoutExpired:
        error = "El análisis superó los 15 minutos"
    except OSError:
        error = "No se pudo analizar el disco"
    with LOCK:
        SCANS[mount] = {"mount": mount, "state": "failed" if error else "done", "error": error,
                        "items": items, "finished": int(time.time())}
        SCANNING = None


def scan(mount):
    global SCANNING
    if mount not in {p.mountpoint for p in psutil.disk_partitions(all=False)}:
        raise ValueError("unknown_mount")
    with LOCK:
        if SCANNING:
            raise RuntimeError("scan_running")
        SCANNING = mount
        SCANS[mount] = {"mount": mount, "state": "running", "items": [], "error": None}
    threading.Thread(target=_worker, args=(mount,), daemon=True).start()
    return {"ok": True}


def scans():
    with LOCK:
        return {"items": list(SCANS.values())}
