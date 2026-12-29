"""Administration modules with every host command faked."""
import importlib.machinery
import importlib.util
import json
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from agent import (catalog, cleanup, container_update as cu, disks, firewall, journal, media, operations,
                   power, privileged, remote, timers)
from app import main, store
from scripts import authorize

ROOT = Path(__file__).resolve().parent.parent
A, B, C = ("sha256:" + x * 64 for x in "abc")


def done(code=0, out=""):
    return subprocess.CompletedProcess([], code, out, "")


@pytest.fixture
def helper(monkeypatch):
    loader = importlib.machinery.SourceFileLoader("system_helper", str(ROOT / "helpers/system-helper"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("system_helper", loader))
    monkeypatch.setattr("sys.dont_write_bytecode", True)
    loader.exec_module(module)
    monkeypatch.setattr(module.os, "geteuid", lambda: 0)
    module.world = {"rules": {"22/tcp"}, "permanent": set(), "pending": None, "calls": [], "timer_fails": False}

    def run(*argv):
        w = module.world
        w["calls"].append(argv)
        if "firewall-cmd" in argv[0]:
            verb, value = argv[-1][2:].split("=", 1)[0].split("-")[0], argv[-1].split("=", 1)[1]
            target = w["permanent"] if "--permanent" in argv else w["rules"]
            if verb == "query":
                return (0 if value in target else 1), ""
            (target.add if verb == "add" else target.discard)(value)
        elif "systemd-run" in argv[0]:
            if w["timer_fails"]:
                return 1, ""
            w["pending"] = next(a for a in argv if a.startswith("--description=")).split("=", 1)[1]
        elif argv[1] == "show":
            return 0, f"ActiveState={'active' if w['pending'] else 'inactive'}\nDescription={w['pending'] or ''}"
        elif argv[1] == "stop":
            w["pending"] = None
        return 0, ""
    monkeypatch.setattr(module, "run", run)
    return module


@pytest.mark.parametrize("args", [
    [], ["sh"], ["power", "halt"], ["power", "reboot", "x"], ["firewall-try", "add", "public", "port", "0/tcp"],
    ["firewall-try", "add", "public", "port", "90-80/tcp"], ["firewall-try", "add", "public", "port", "80/tcp --panic-on"],
    ["firewall-try", "add", "--permanent", "port", "80/tcp"], ["firewall-try", "add", "public", "rich-rule", "x"],
    ["firewall-try", "add", "public", "service", "../x"], ["firewall-try", "add", "public", "port", "80/tcp\n"]])
def test_helper_rejects_everything_else(helper, args):
    with pytest.raises(SystemExit):
        helper.main(args)
    assert helper.world["calls"] == []


def test_helper_arms_the_way_back_before_changing(helper):
    helper.main(["firewall-try", "add", "public", "port", "8443/tcp"])
    names = [c[0].rsplit("/", 1)[1] + (" change" if "--add-port=8443/tcp" in c else "") for c in helper.world["calls"]]
    assert names.index("systemd-run") < names.index("firewall-cmd change")
    revert = next(c for c in helper.world["calls"] if "systemd-run" in c[0])
    assert revert[-6:] == (helper.SELF, "firewall-revert", "remove", "public", "port", "8443/tcp")
    assert "8443/tcp" in helper.world["rules"] and not helper.world["permanent"]
    with pytest.raises(SystemExit):  # One change at a time.
        helper.main(["firewall-try", "remove", "public", "port", "22/tcp"])
    helper.main(["firewall-confirm"])
    assert helper.world["permanent"] == {"8443/tcp"} and helper.world["pending"] is None


def test_helper_does_not_change_anything_without_timer(helper):
    helper.world["timer_fails"] = True
    with pytest.raises(SystemExit):
        helper.main(["firewall-try", "remove", "public", "port", "22/tcp"])
    assert helper.world["rules"] == {"22/tcp"}


def test_helper_undo_and_late_confirm(helper):
    helper.main(["firewall-try", "remove", "public", "port", "22/tcp"])
    helper.main(["firewall-undo"])
    assert helper.world["rules"] == {"22/tcp"} and not helper.world["permanent"]
    helper.main(["firewall-try", "add", "public", "port", "8443/tcp"])
    helper.world["rules"].discard("8443/tcp")  # The timer fired first.
    with pytest.raises(SystemExit):
        helper.main(["firewall-confirm"])
    assert not helper.world["permanent"]


def test_privileged_actions_need_helper_and_phrase(monkeypatch):
    ran = []
    monkeypatch.setattr(privileged, "_run", lambda argv, t: ran.append(argv) or (0, "ok"))
    monkeypatch.setattr(privileged, "authorized", lambda *a: False)
    with pytest.raises(PermissionError, match="system_helper_missing"):
        power.execute("reboot", "REINICIAR FEDORA")
    monkeypatch.setattr(privileged, "authorized", lambda *a: True)
    with pytest.raises(PermissionError):
        power.execute("reboot", "reiniciar")
    with pytest.raises(ValueError):
        power.execute("halt", "")
    assert not ran
    power.execute("reboot", "REINICIAR FEDORA")
    assert ran[0][-4:] == ["-n", privileged.SYSTEM_HELPER, "power", "reboot"]
    monkeypatch.setattr(firewall, "status", lambda: {"zones": [{"name": "public"}]})
    for bad in (("add", "docker", "port", "80/tcp"), ("add", "public", "port", "70000/tcp"), ("add", "public", "zone", "x")):
        with pytest.raises(ValueError):
            firewall.change(*bad, "ABRIR " + bad[3])
    firewall.change("remove", "public", "port", "80/tcp", "CERRAR 80/tcp")
    assert ran[-1][-5:] == ["firewall-try", "remove", "public", "port", "80/tcp"]


def test_reboot_advice(monkeypatch):
    monkeypatch.setattr(power.psutil, "boot_time", lambda: 1000)
    monkeypatch.setattr(power.platform, "release", lambda: "1-1.x")
    out = "kernel-core 900 1-1.x\nkernel-core 2000 2-1.x\nglibc 1500 2.x\nglibc 1501 2.i\nsystemd 900 9.x\npackage foo is not installed\n"
    monkeypatch.setattr(power.subprocess, "run", lambda *a, **k: done(0, out))
    assert power.reboot_reasons() == ["kernel 2-1.x", "glibc"]


def test_disks_report_problems(monkeypatch):
    val = lambda **k: {key: {"data": v} for key, v in k.items()}
    ata = dict(SmartSupported=True, SmartEnabled=True, SmartUpdated=5, SmartPowerOnSeconds=7200, SmartTemperature=313.15,
               SmartSelftestStatus="success")
    objects = {
        "/d/good": {disks.UD + "Drive": val(Model="G", RotationRate=0), disks.UD + "Drive.Ata": val(**ata)},
        "/d/bad": {disks.UD + "Drive": val(Model="B", RotationRate=7200), disks.UD + "Drive.Ata": val(**ata, SmartFailing=True, SmartNumBadSectors=4)},
        "/d/off": {disks.UD + "Drive": val(Model="O"), disks.UD + "Drive.Ata": val(SmartSupported=False)},
        "/d/usb": {disks.UD + "Drive": val(Model="U")},
        "/b/luks": {disks.UD + "Block": val(Drive="/", Device=[47, 120, 0], CryptoBackingDevice="/b/part")},
        "/b/part": {disks.UD + "Block": val(Drive="/d/good", Device=[47, 121, 0])}}
    monkeypatch.setattr(disks, "_objects", lambda: objects)
    monkeypatch.setattr(disks.psutil, "disk_partitions", lambda all: [type("P", (), {"device": "/x", "mountpoint": "/data"})])
    bad, good, off = disks.status()["items"]
    assert (good["kind"], good["celsius"], good["hours"], good["problems"], good["mounts"]) == ("SSD", 40, 2, [], ["/data"])
    assert len(bad["problems"]) == 2 and not off["known"] and off["celsius"] is None


def test_journal_filters_are_fixed_and_text_is_literal(monkeypatch):
    seen = []
    line = json.dumps({"MESSAGE": list("ñ\x1b[31m!".encode()), "PRIORITY": "3", "_SYSTEMD_UNIT": "a.service", "__REALTIME_TIMESTAMP": "5000000"})
    monkeypatch.setattr(journal.subprocess, "run", lambda argv, **k: seen.append(argv) or subprocess.CompletedProcess(argv, 0, (line + "\nxx\n").encode(), b""))
    assert journal.search(unit="a.service", text=".*(--x")["items"] == [{"at": 5, "priority": 3, "unit": "a.service", "message": "ñ!"}]
    assert "--unit=a.service" in seen[0] and r"--grep=\.\*\(\-\-x" in seen[0]
    for bad in ({"unit": "a; rm"}, {"unit": "--file=/x"}, {"since": "ever"}, {"priority": "9"}, {"limit": 9999}):
        with pytest.raises(ValueError):
            journal.search(**bad)
    assert len(seen) == 1


def test_timers_only_run_listed_user_timers(monkeypatch):
    ran = []

    def command(*argv, timeout=10):
        ran.append(argv)
        if "list-timers" in argv:
            rows = [{"unit": "copy.timer", "activates": "copy.service", "last": 5_000_000, "next": 9_000_000}] if "--user" in argv else [
                {"unit": "sys.timer", "activates": "sys.service", "last": None}]
            return 0, json.dumps(rows)
        if "show" in argv:
            return 0, "Id=copy.service\nResult=exit-code\nActiveState=failed\nExecMainStatus=2\n"
        return 0, ""
    monkeypatch.setattr(timers, "command", command)
    items = {t["name"]: t for t in timers.inventory()["items"]}
    assert (items["copy.timer"]["state"], items["copy.timer"]["exit_code"], items["sys.timer"]["state"]) == ("failed", "2", "never")
    with pytest.raises(LookupError):
        timers.run_now("sys.timer", "EJECUTAR sys.timer")
    with pytest.raises(PermissionError):
        timers.run_now("copy.timer", "")
    timers.run_now("copy.timer", "EJECUTAR copy.timer")
    assert ran[-1] == ("systemctl", "--user", "start", "--no-block", "copy.service")


@pytest.fixture
def docker(monkeypatch):
    calls = []
    rows = {"ps": [{"ID": "a" * 64, "Names": "web", "State": "running"},
                   {"ID": "b" * 64, "Names": "angry_bell", "State": "exited", "Labels": "x=1,com.docker.compose.project=demo"}],
            "image": [{"ID": A, "Repository": "used", "Tag": "1"}, {"ID": B, "Repository": "old", "Tag": "1"},
                      {"ID": B, "Repository": "old", "Tag": "2"}, {"ID": C, "Repository": "<none>", "Tag": "<none>"}],
            "volume": [{"Name": "data"}], "system": [{"Type": "Build Cache", "Size": "2GB", "Reclaimable": "1GB"}]}
    monkeypatch.setattr(cleanup.dm, "json_lines", lambda *a, **k: (rows[a[0]], None))

    def command(*argv, **k):
        if "inspect" in argv:
            return 0, json.dumps([A]) + "\n", ""
        calls.append(argv)
        return 0, "", ""
    monkeypatch.setattr(cleanup.dm, "command", command)
    return calls


def test_cleanup_only_offers_and_removes_unused(docker):
    inv = cleanup.inventory()
    assert [(c["name"], c["project"], c["automatic"]) for c in inv["containers"]] == [("angry_bell", "demo", True)]
    assert [(i["id"], i["tags"]) for i in inv["images"]] == [(B, ["old:1", "old:2"]), (C, [])]
    with pytest.raises(LookupError):
        cleanup.remove(["a" * 64], [], False, cleanup.PHRASE)  # Running.
    with pytest.raises(LookupError):
        cleanup.remove([], [A], False, cleanup.PHRASE)  # In use.
    with pytest.raises(PermissionError):
        cleanup.remove(["b" * 64], [], False, "sí")
    with pytest.raises(ValueError):
        cleanup.remove(["--force"], [], False, cleanup.PHRASE)
    assert docker == []
    assert cleanup.remove(["b" * 64], [B, C], True, cleanup.PHRASE) == {"ok": True, "removed": 4, "failed": []}
    assert docker == [("docker", "rm", "b" * 64), ("docker", "image", "rm", "old:1"), ("docker", "image", "rm", "old:2"),
                      ("docker", "image", "rm", C), ("docker", "builder", "prune", "--force")]
    assert not any("volume" in c or "--volumes" in c for c in docker)


def test_scan_only_known_mounts(monkeypatch):
    monkeypatch.setattr(cleanup.psutil, "disk_partitions", lambda all: [])
    with pytest.raises(ValueError):
        cleanup.scan("/etc")


def container(ident="old" + "0" * 61, health=None):
    return {"Id": ident, "Image": A, "RestartCount": 0, "State": {"Status": "running", "Running": True, **({"Health": {"Status": health}} if health else {})},
            "Config": {"Image": "app:1", "Hostname": ident[:12], "Cmd": ["serve"], "Entrypoint": None, "Env": ["PATH=/old", "KEY=mine"],
                       "Labels": {"base": "1", "own": "1"}, "Volumes": {"/anon": {}}, "ExposedPorts": {"80/tcp": {}}},
            "HostConfig": {"NetworkMode": "net", "Binds": ["named:/data"], "Mounts": None},
            "Mounts": [{"Type": "volume", "Name": "named", "Destination": "/data", "RW": True},
                       {"Type": "volume", "Name": "f" * 64, "Destination": "/anon", "RW": False}],
            "NetworkSettings": {"Networks": {"net": {"Aliases": ["web", ident[:12]], "IPAMConfig": None}}}}


BASE = {"Config": {"Cmd": ["serve"], "Env": ["PATH=/old"], "Labels": {"base": "1"}, "ExposedPorts": {"80/tcp": {}}, "Volumes": {"/anon": {}}}}


def test_definition_keeps_the_owners_settings_only():
    body = cu.definition(container(), BASE, "app:1")
    assert "Cmd" not in body and "Hostname" not in body
    assert body["Env"] == ["KEY=mine"] and body["Labels"] == {"own": "1"}
    assert body["HostConfig"]["Binds"] == ["named:/data", "f" * 64 + ":/anon:ro"]
    assert body["NetworkingConfig"]["EndpointsConfig"]["net"]["Aliases"] == ["web"]


@pytest.mark.parametrize("health, fails", [("healthy", False), ("unhealthy", True)])
def test_replace_keeps_or_restores_the_old_container(monkeypatch, health, fails):
    calls, old = [], container()

    def engine(method, path, body=None, timeout=60):
        if method == "GET":
            return BASE if "/images/" in path else container("new", health) if "/new/" in path else old
        calls.append(method + " " + path.replace(old["Id"], "OLD"))
        return {"Id": "new"} if "create" in path else None
    monkeypatch.setattr(cu, "engine", engine)
    if fails:
        with pytest.raises(RuntimeError, match="unhealthy"):
            cu.replace("web", "app:1", lambda s: None)
        assert calls[-3:] == ["DELETE /containers/new?force=1", "POST /containers/OLD/rename?name=web", "POST /containers/OLD/start"]
        assert "DELETE /containers/OLD" not in calls
    else:
        cu.replace("web", "app:1", lambda s: None)
        assert calls[-1] == "DELETE /containers/OLD"


def test_failed_backup_stops_the_update(monkeypatch):
    monkeypatch.setattr(cu.image_updates, "inspect_target", lambda n, a: {"running_image_id": A, "image": "app:1"})
    monkeypatch.setattr(cu.dm, "command", lambda *a, **k: (0, B, ""))
    monkeypatch.setattr(cu.backup_manager, "start", lambda *a, **k: {"state": "failed"})
    monkeypatch.setattr(cu, "engine", lambda *a, **k: container())
    monkeypatch.setattr(cu, "replace", lambda *a: pytest.fail("must not replace"))
    job = {"container": "web", "image": "app:1", "running_image_id": A, "backup": True}
    cu._worker(job, {"web"})
    assert (job["state"], job["error"], job["still_running"]) == ("failed", "backup_failed", True)


def test_tunnel_routes_use_the_latest_configuration():
    def entry(host):
        conf = json.dumps({"ingress": [{"hostname": host, "service": "http://web:80"}, {"service": "http_status:404"}]})
        return "INF Updated to new configuration config=" + json.dumps(conf) + " version=1\n"
    routes = remote.parse_routes(entry("old.test") + entry("new.test"))
    assert [(r["hostname"], r["target"], r["port"]) for r in routes] == [("new.test", "web", 80)]
    assert remote.parse_routes("nothing") == []


def test_public_urls_do_not_guess():
    services = {"a": {"ports": [[0, 80]], "hosts": {"api"}}, "b": {"ports": [[0, 81]], "hosts": {"api", "web"}}}
    route = lambda target, port, path="": {"hostname": f"{target}-{port}.test", "target": target, "port": port, "path": path}
    tunnels = [{"routes": [route("web", 80), route("api", 80), route("127.0.0.1", 80, "/x"), route("192.0.2.1", 81)]}]
    assert catalog.public_urls(services, tunnels) == {"b": "https://web-80.test"}


def test_watch_builds_the_address_itself(monkeypatch, tmp_path):
    monkeypatch.setattr(catalog, "EXTRA", tmp_path / "s.json")
    monkeypatch.setattr(catalog, "BASE", tmp_path / "base.json")
    catalog.BASE.write_text(json.dumps([{"name": "file", "url": "http://127.0.0.1:1/", "enabled": True}]))
    monkeypatch.setattr(catalog, "discover", lambda *a: ({"project:x": {"name": "x", "ports": [[0, 8000]]}}, None))
    monkeypatch.setattr(catalog, "_speaks_http", lambda url: True)
    with pytest.raises(ValueError):
        catalog.watch("project:x", 22)
    with pytest.raises(LookupError):
        catalog.watch("project:y", 8000)
    catalog.watch("project:x", 8000)
    catalog.watch("project:x", 8000)
    assert [m["url"] for m in catalog.monitored()] == ["http://127.0.0.1:1/", "http://127.0.0.1:8000/"]
    assert catalog.EXTRA.stat().st_mode & 0o077 == 0
    with pytest.raises(LookupError, match="defined_in_file"):
        catalog.unwatch("http://127.0.0.1:1/")
    catalog.unwatch("http://127.0.0.1:8000/")
    assert len(catalog.monitored()) == 1


def test_media_only_talks_to_this_machine(monkeypatch, tmp_path):
    monkeypatch.setattr(media, "_open", lambda *a, **k: pytest.fail("no request expected"))
    assert media.plex({"url": "http://evil.test", "token": "t"})["error"]
    assert media.qbittorrent({"url": "http://evil.test", "user": "u", "password": "p"})["error"]
    monkeypatch.setattr(media, "CONFIG", tmp_path / "m.json")
    media.CONFIG.write_text('{"plex": {"token": "t"}}')
    media.CONFIG.chmod(0o644)
    assert media.settings() == {}


def test_media_parsing(monkeypatch):
    session = {"grandparentTitle": "Serie", "title": "Uno", "viewOffset": 50, "duration": 200, "Player": {"state": "playing"}}
    monkeypatch.setattr(media, "_open", lambda o, url, *a, **k: json.dumps({"MediaContainer": {"Metadata": [session]}}).encode())
    row = media.plex({"url": "http://127.0.0.1:1", "token": "t"})["sessions"][0]
    assert (row["title"], row["progress"], row["transcoding"]) == ("Serie · Uno", 25, False)
    replies = {"login": b"", "torrents": b'[{"name":"done","progress":1},{"name":"half","progress":0.5,"dlspeed":9}]', "transfer": b'{"dl_info_speed":9}', "logout": b""}
    monkeypatch.setattr(media, "_open", lambda o, url, *a, **k: next(v for key, v in replies.items() if key in url))
    qb = media.qbittorrent({"url": "http://localhost:1", "user": "u", "password": "p"})
    assert [t["name"] for t in qb["torrents"]] == ["half", "done"] and qb["downloading"] == 1


def test_dispatch_hides_unknown_errors(monkeypatch, capsys):
    monkeypatch.setattr(operations.disks, "status", lambda: 1 / 0)
    assert operations.get("/v1/disks", "", set(), set()) == (500, {"error": "failed"})
    assert operations.post("/v1/power", {}, set()) == (422, {"error": "failed"})
    assert operations.get("/v1/other", "", set(), set()) is None


def test_authorize_changes_only_the_lists():
    text = "TOKEN=a=b\nHOMELAB_ALLOWED_CONTAINERS=plex\n"
    changed = authorize.update(text, ["web", "plex", "demo.service"])
    assert changed == "TOKEN=a=b\nHOMELAB_ALLOWED_CONTAINERS=plex,web\nHOMELAB_ALLOWED_SYSTEMD_UNITS=demo.service\n"
    assert "plex" not in authorize.update(changed, ["plex"], remove=True)
    with pytest.raises(ValueError):
        authorize.update(text, ["a\nTOKEN=x"])


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "db.sqlite")
    monkeypatch.setattr(main, "SETUP_TOKEN", "t")
    monkeypatch.setattr(main, "AGENT_TOKEN", "a" * 60)
    with TestClient(main.app) as c:
        r = c.post("/api/auth/setup", json={"username": "admin", "password": "x" * 12, "setup_token": "t"})
        c.headers["X-CSRF-Token"] = r.json()["csrf"]
        yield c


def test_api_requires_session_csrf_and_audits(client, monkeypatch):
    paths = ["services", "disks", "cleanup", "cleanup/scans", "timers", "power", "firewall", "remote", "media", "journal", "updates/jobs", "updates/web/preview"]
    calls = []

    async def agent(method, path, timeout=9, body=None):
        calls.append((method, path, body))
        return {"ok": True}
    monkeypatch.setattr(main, "agent_request", agent)
    assert all(client.get("/api/ops/" + p).status_code == 200 for p in paths)
    client.get("/api/ops/journal", params={"text": "a&unit=b"})
    assert "text=a%26unit%3Db" in calls[-1][1]
    body = {"containers": [], "images": [], "cache": True, "confirmation_text": "BORRAR SELECCIÓN"}
    assert client.post("/api/ops/cleanup/remove", json=body).status_code == 200
    assert client.get("/api/audit").json()["items"][0]["action"] == "cleanup"
    client.headers.pop("X-CSRF-Token")
    before = len(calls)
    assert client.post("/api/ops/cleanup/remove", json=body).status_code == 403
    client.cookies.clear()
    assert all(client.get("/api/ops/" + p).status_code == 401 for p in paths)
    assert len(calls) == before


def test_api_explains_agent_errors(client, monkeypatch):
    async def agent(method, path, timeout=9, body=None):
        response = httpx.Response(409, json={"error": "not_http"}, request=httpx.Request("POST", "http://x"))
        raise httpx.HTTPStatusError("x", request=response.request, response=response)
    monkeypatch.setattr(main, "agent_request", agent)
    r = client.post("/api/ops/services/watch", json={"id": "project:x", "port": 53})
    assert (r.status_code, r.json()["detail"]) == (409, "Ese puerto no responde como una página web")


def test_disk_forecast(client):
    now = int(time.time())
    with store.connect() as db:
        for i in range(20):
            db.execute("INSERT INTO disk_metrics VALUES(?,?,?,?)", (now - (19 - i) * 43200, "/data", 1000 + i * 50, 1000 - i * 50))
            db.execute("INSERT INTO disk_metrics VALUES(?,?,?,?)", (now - (19 - i) * 43200, "/flat", 500, 500))
        db.execute("INSERT INTO disk_metrics VALUES(?,?,?,?)", (now, "/new", 1, 1))
    f = store.disk_forecast()
    assert (f["/data"]["per_day"], f["/data"]["days_left"]) == (100, 0) or f["/data"]["days_left"] in (0, 1)
    assert f["/flat"]["days_left"] is None and f["/new"] == {"ready": False}
