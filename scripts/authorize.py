#!/usr/bin/env python3
"""Choose which containers and user services HomeLab OS may control.

  python3 scripts/authorize.py                    show what is authorized
  python3 scripts/authorize.py plex demo.service  authorize
  python3 scripts/authorize.py --remove plex      withdraw
"""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEYS = ("HOMELAB_ALLOWED_CONTAINERS", "HOMELAB_ALLOWED_SYSTEMD_UNITS")
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.@-]{0,127}\Z")


def read(text):
    found = dict(line.split("=", 1) for line in text.splitlines() if line.startswith(KEYS) and "=" in line)
    return {key: [x.strip() for x in found.get(key, "").split(",") if x.strip()] for key in KEYS}


def update(text, names, remove=False):
    """Return the .env text with only the two lists changed."""
    lists = read(text)
    for name in names:
        if not NAME.fullmatch(name):
            raise ValueError("Nombre no válido: " + name)
        target = lists[KEYS[name.endswith(".service")]]
        if remove and name in target:
            target.remove(name)
        elif not remove and name not in target:
            target.append(name)
    lines = [line for line in text.splitlines() if not line.startswith(KEYS)]
    return "\n".join(lines + [f"{key}={','.join(lists[key])}" for key in KEYS]) + "\n"


def main():
    env = ROOT / ".env"
    text = env.read_text(encoding="utf-8")
    names = [a for a in sys.argv[1:] if a != "--remove"]
    if names:
        text = update(text, names, "--remove" in sys.argv)
        temporary = env.with_name(".env.tmp")
        with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(text)
        temporary.replace(env)
        subprocess.run([sys.executable, str(ROOT / "scripts/install_agent.py")], check=True)
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "restart", "homelabos-agent"], check=True)
    for key, title in zip(KEYS, ("Contenedores", "Servicios de usuario")):
        print(f"{title}: {', '.join(read(text)[key]) or 'ninguno'}")


if __name__ == "__main__":
    main()
