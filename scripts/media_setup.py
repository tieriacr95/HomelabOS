#!/usr/bin/env python3
"""Connect Plex and qBittorrent. Credentials stay in a private file on this host."""
import getpass
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent import media  # noqa: E402


def main():
    conf = media.settings()
    print("Deja un dato vacío para conservar el actual o saltar ese servicio.\n")
    plex = conf.get("plex") or {}
    print("Plex — cómo obtener el token: https://support.plex.tv/articles/204059436")
    token = getpass.getpass("Token de Plex: ") or plex.get("token", "")
    conf["plex"] = {"url": plex.get("url", "http://127.0.0.1:32400"), "token": token}
    qb = conf.get("qbittorrent") or {}
    print("\nqBittorrent — los datos de su interfaz web")
    url = input(f"Dirección [{qb.get('url', 'http://127.0.0.1:8080')}]: ").strip() or qb.get("url", "http://127.0.0.1:8080")
    user = input(f"Usuario [{qb.get('user', '')}]: ").strip() or qb.get("user", "")
    password = getpass.getpass("Contraseña: ") or qb.get("password", "")
    conf["qbittorrent"] = {"url": url, "user": user, "password": password}
    media.CONFIG.parent.mkdir(parents=True, exist_ok=True)
    temporary = media.CONFIG.with_suffix(".tmp")
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(conf, f)
    temporary.replace(media.CONFIG)
    result = media.status()
    for name, key in (("Plex", "plex"), ("qBittorrent", "qbittorrent")):
        state = result[key]
        print(f"{name}: " + ("sin configurar" if not state["configured"] else state["error"] or "conectado"))


if __name__ == "__main__":
    main()
