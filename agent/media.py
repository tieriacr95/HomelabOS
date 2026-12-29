"""Plex sessions and qBittorrent transfers. Read-only.

Credentials live in ~/.config/homelabos/media.json (0600), written by
scripts/media_setup.py. They never reach the browser or the web container.
"""
import http.cookiejar
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CONFIG = Path.home() / ".config/homelabos/media.json"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def settings():
    try:
        info = CONFIG.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            return {}
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _local(url):
    parts = urllib.parse.urlsplit(url if isinstance(url, str) else "")
    if parts.scheme not in ("http", "https") or parts.hostname not in LOOPBACK:
        raise ValueError("not_local")
    return url.rstrip("/")


def _open(opener, url, data=None, headers=None):
    request = urllib.request.Request(url, data=data, headers=headers or {})
    with opener.open(request, timeout=6) as response:
        return response.read(3_000_000)


def _opener(*handlers):
    # Never send credentials through a proxy taken from the environment.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), *handlers)


def plex(conf):
    if not conf.get("token"):
        return {"configured": False}
    try:
        raw = _open(_opener(), _local(conf.get("url")) + "/status/sessions",
                    headers={"X-Plex-Token": conf["token"], "Accept": "application/json"})
        rows = json.loads(raw).get("MediaContainer", {}).get("Metadata", [])
    except urllib.error.HTTPError as exc:
        return {"configured": True, "error": "Plex rechazó el token" if exc.code == 401 else "Plex no respondió bien"}
    except (OSError, ValueError, AttributeError):
        return {"configured": True, "error": "No se pudo consultar Plex"}
    sessions = []
    for row in rows[:30]:
        title = " · ".join(str(row[k]) for k in ("grandparentTitle", "parentTitle", "title") if row.get(k))
        duration = row.get("duration") or 0
        sessions.append({
            "title": title[:200], "user": str(row.get("User", {}).get("title", ""))[:80],
            "device": str(row.get("Player", {}).get("title", ""))[:80],
            "state": str(row.get("Player", {}).get("state", ""))[:20],
            "progress": round(100 * (row.get("viewOffset") or 0) / duration) if duration else None,
            "transcoding": row.get("TranscodeSession", {}).get("videoDecision") == "transcode"})
    return {"configured": True, "error": None, "sessions": sessions}


def qbittorrent(conf):
    if not conf.get("user") or not conf.get("password"):
        return {"configured": False}
    try:
        base = _local(conf.get("url"))
        opener = _opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        headers = {"Origin": base, "Referer": base + "/"}
        login = urllib.parse.urlencode({"username": conf["user"], "password": conf["password"]}).encode()
        if _open(opener, base + "/api/v2/auth/login", login, headers).strip() == b"Fails.":
            return {"configured": True, "error": "qBittorrent rechazó las credenciales"}
        rows = json.loads(_open(opener, base + "/api/v2/torrents/info?sort=added_on&reverse=true&limit=200", headers=headers))
        speed = json.loads(_open(opener, base + "/api/v2/transfer/info", headers=headers))
        try:
            _open(opener, base + "/api/v2/auth/logout", b"", headers)
        except OSError:
            pass
    except urllib.error.HTTPError as exc:
        return {"configured": True, "error": "qBittorrent rechazó las credenciales" if exc.code in (401, 403)
                else "qBittorrent no respondió bien"}
    except (OSError, ValueError):
        return {"configured": True, "error": "No se pudo consultar qBittorrent"}
    torrents = [{"name": str(t.get("name", ""))[:200], "progress": round(100 * float(t.get("progress") or 0)),
                 "state": str(t.get("state", ""))[:30], "down": int(t.get("dlspeed") or 0),
                 "up": int(t.get("upspeed") or 0), "eta": int(t.get("eta") or 0)} for t in rows]
    # Unfinished first, then whatever is moving, then the newest.
    torrents.sort(key=lambda t: (t["progress"] == 100, not (t["down"] or t["up"])))
    return {"configured": True, "error": None, "down": int(speed.get("dl_info_speed") or 0),
            "up": int(speed.get("up_info_speed") or 0), "torrents": torrents[:30],
            "downloading": sum(t["progress"] < 100 for t in torrents)}


def status():
    conf = settings()
    return {"plex": plex(conf.get("plex") or {}), "qbittorrent": qbittorrent(conf.get("qbittorrent") or {})}
