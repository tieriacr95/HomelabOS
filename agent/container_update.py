"""Replace a container with one from a newer image, and go back if it fails.

Works through the Docker Engine API from the container's own definition, so no
compose file is read or executed. The old container is kept, stopped and
renamed, until the new one proves healthy.
"""
import http.client
import json
import re
import socket
import threading
import time
import uuid
from urllib.parse import quote

try:
    from . import backup_manager, docker_manager as dm, image_updates
except ImportError:
    import backup_manager
    import docker_manager as dm
    import image_updates

SOCKET = "/var/run/docker.sock"
SUFFIX = "-homelabos-previo"
HEALTH_SECONDS = 120
SETTLE_SECONDS = 12
LOCK = threading.Lock()
JOBS = {}
ACTIVE = None
ERRORS = {"pull_failed", "image_changed_since_preview", "backup_failed", "create_failed", "start_failed",
          "unhealthy", "stop_failed", "rename_failed", "docker_unavailable"}


class DockerError(Exception):
    pass


class _Connection(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(SOCKET)


def engine(method, path, body=None, timeout=60):
    connection = _Connection("docker", timeout=timeout)
    try:
        connection.request(method, path, json.dumps(body) if body is not None else None,
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        raw = response.read()
        if response.status >= 400:
            raise DockerError(str(response.status))
        return json.loads(raw) if raw.strip().startswith((b"{", b"[")) else None
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise DockerError("unreachable") from exc
    finally:
        connection.close()


def definition(old, old_image, image_ref):
    """Rebuild a create request, leaving out whatever came from the old image.

    Otherwise the new image's own defaults (entrypoint, PATH, labels) would be
    frozen at the previous version.
    """
    config, base = dict(old["Config"]), old_image.get("Config") or {}
    config["Image"] = image_ref
    for key in ("Cmd", "Entrypoint", "WorkingDir", "User", "Healthcheck", "StopSignal", "Shell"):
        if config.get(key) == base.get(key):
            config.pop(key, None)
    # An entrypoint set by the user makes Docker discard the image's command.
    if "Entrypoint" in config and old["Config"].get("Cmd"):
        config["Cmd"] = old["Config"]["Cmd"]
    config["Env"] = [e for e in config.get("Env") or [] if e not in (base.get("Env") or [])]
    labels = base.get("Labels") or {}
    config["Labels"] = {k: v for k, v in (config.get("Labels") or {}).items() if labels.get(k) != v}
    for key in ("Volumes", "ExposedPorts"):
        config[key] = {k: v for k, v in (config.get(key) or {}).items() if k not in (base.get(key) or {})}
    if config.get("Hostname") == old["Id"][:12]:
        config.pop("Hostname")
    host = dict(old["HostConfig"])
    # Anonymous volumes would be replaced by empty ones: attach them by name.
    known = {b.split(":")[1] for b in host.get("Binds") or [] if ":" in b}
    known |= {m.get("Target") for m in host.get("Mounts") or []}
    host["Binds"] = list(host.get("Binds") or []) + [
        f"{m['Name']}:{m['Destination']}" + ("" if m.get("RW", True) else ":ro")
        for m in old.get("Mounts", []) if m.get("Type") == "volume" and m["Destination"] not in known]
    networks = {}
    if host.get("NetworkMode") not in ("host", "none"):
        for name, net in (old["NetworkSettings"].get("Networks") or {}).items():
            networks[name] = {"IPAMConfig": net.get("IPAMConfig"), "Links": net.get("Links"),
                              "DriverOpts": net.get("DriverOpts"),
                              "Aliases": [a for a in net.get("Aliases") or [] if a != old["Id"][:12]]}
    return {**config, "HostConfig": host, "NetworkingConfig": {"EndpointsConfig": networks}}


def preview(name, allowed):
    plan = image_updates.inspect_target(name, allowed)
    try:
        info = engine("GET", "/containers/" + quote(name, safe="") + "/json")
    except DockerError as exc:
        raise RuntimeError("docker_unavailable") from exc
    if info["HostConfig"].get("AutoRemove") or str(info["HostConfig"].get("NetworkMode", "")).startswith("container:"):
        raise ValueError("unsupported_container")
    if info["State"]["Status"] != "running":
        raise ValueError("container_not_running")
    conf, _ = backup_manager.settings()
    return {"container": name, "image": plan["image"], "running_image_id": plan["running_image_id"],
            "critical": plan["critical"], "confirmation_phrase": "ACTUALIZAR " + name,
            "has_healthcheck": bool(info["State"].get("Health")),
            "backup_available": bool(conf and conf["sources"])}


def _wait_healthy(ident):
    deadline, stable_since = time.monotonic() + HEALTH_SECONDS, None
    while time.monotonic() < deadline:
        state = engine("GET", f"/containers/{ident}/json")
        status, health = state["State"], state["State"].get("Health")
        if status["Status"] != "running" or state.get("RestartCount", 0):
            return False
        if health and health["Status"] != "none":
            if health["Status"] == "healthy":
                return True
            if health["Status"] == "unhealthy":
                return False
        else:  # Without a health check, staying up is the only signal available.
            stable_since = stable_since or time.monotonic()
            if time.monotonic() - stable_since >= SETTLE_SECONDS:
                return True
        time.sleep(1.5)
    return False


def replace(name, image_ref, step):
    encoded = quote(name, safe="")
    old = engine("GET", f"/containers/{encoded}/json")
    old_id, previous = old["Id"], name + SUFFIX
    body = definition(old, engine("GET", f"/images/{old['Image']}/json"), image_ref)
    step("Deteniendo la versión anterior")
    new_id = None
    try:
        engine("POST", f"/containers/{old_id}/stop?t=30", timeout=60)
        engine("POST", f"/containers/{old_id}/rename?name={quote(previous, safe='')}")
        step("Creando la versión nueva")
        new_id = engine("POST", f"/containers/create?name={encoded}", body)["Id"]
        engine("POST", f"/containers/{new_id}/start")
        step("Comprobando que funciona")
        if not _wait_healthy(new_id):
            raise DockerError("unhealthy")
    except DockerError as exc:
        step("Volviendo a la versión anterior")
        _restore(name, old_id, new_id)
        raise RuntimeError("unhealthy" if str(exc) == "unhealthy" else "create_failed") from exc
    try:
        engine("DELETE", f"/containers/{old_id}")  # Keeps its volumes: v=1 is never sent.
    except DockerError:
        pass


def _restore(name, old_id, new_id):
    """Best effort at every step: the goal is to have the old container running."""
    if new_id:
        try:
            engine("DELETE", f"/containers/{new_id}?force=1")
        except DockerError:
            pass
    for method in (f"/containers/{old_id}/rename?name={quote(name, safe='')}", f"/containers/{old_id}/start"):
        try:
            engine("POST", method)
        except DockerError:
            pass  # Already has its name, or never stopped.


def _set(job, **values):
    with LOCK:
        job.update(values)


def _worker(job, allowed):
    global ACTIVE
    try:
        _set(job, state="running", step="Descargando la imagen")
        plan = image_updates.inspect_target(job["container"], allowed)
        if plan["running_image_id"] != job["running_image_id"] or plan["image"] != job["image"]:
            raise RuntimeError("image_changed_since_preview")
        code, _, _ = dm.command("docker", "pull", "--quiet", "--", job["image"], timeout=900, max_output=256)
        if code:
            raise RuntimeError("pull_failed")
        code, latest, _ = dm.command("docker", "image", "inspect", "--format", "{{.Id}}", job["image"])
        if code == 0 and latest.strip() == job["running_image_id"]:
            _set(job, state="success", changed=False, step="Ya tenía la última versión")
            return
        if job["backup"]:
            _set(job, step="Haciendo el respaldo previo")
            try:
                saved = backup_manager.start("backup", "EJECUTAR RESPALDO", background=False)
            except backup_manager.BackupError as exc:
                raise RuntimeError("backup_failed") from exc
            if saved["state"] != "success":
                raise RuntimeError("backup_failed")
        replace(job["container"], job["image"], lambda text: _set(job, step=text))
        _set(job, state="success", changed=True, step="Actualizado y funcionando")
    except (RuntimeError, PermissionError, ValueError, DockerError, KeyError) as exc:
        code = str(exc) if str(exc) in ERRORS else "docker_unavailable"
        alive = False
        try:
            alive = engine("GET", "/containers/" + quote(job["container"], safe="") + "/json")["State"]["Running"]
        except DockerError:
            pass
        _set(job, state="failed", error=code, still_running=alive)
    finally:
        with LOCK:
            job["finished"] = int(time.time())
            ACTIVE = None


def submit(name, text, expected_id, backup, allowed):
    global ACTIVE
    plan = preview(name, allowed)
    if text != plan["confirmation_phrase"] or expected_id != plan["running_image_id"]:
        raise PermissionError("confirmation_or_digest_mismatch")
    if not isinstance(backup, bool) or (backup and not plan["backup_available"]):
        raise ValueError("backup_not_configured")
    with LOCK:
        if ACTIVE:
            raise RuntimeError("update_running")
        job = {"id": uuid.uuid4().hex, "container": name, "image": plan["image"], "backup": backup,
               "running_image_id": plan["running_image_id"], "state": "queued", "step": "En cola",
               "created": int(time.time())}
        JOBS[job["id"]] = job
        ACTIVE = job["id"]
        for stale in list(JOBS)[:-20]:
            JOBS.pop(stale, None)
        result = dict(job)
    threading.Thread(target=_worker, args=(job, allowed), daemon=True).start()
    return result


def jobs():
    with LOCK:
        return {"items": [dict(j) for j in JOBS.values()][::-1]}
