"""Reboot and power off with a one-minute grace period, plus reboot advice."""
import platform
import subprocess

import psutil

try:
    from . import privileged
except ImportError:
    import privileged

PHRASES = {"reboot": "REINICIAR FEDORA", "poweroff": "APAGAR FEDORA", "cancel": ""}
SCHEDULED = "/run/systemd/shutdown/scheduled"
# The packages dnf itself considers to need a reboot, besides the kernel.
CORE = ("glibc", "systemd", "dbus-broker", "openssl-libs", "linux-firmware")


def reboot_reasons():
    """Compare installed packages with the running system. dnf takes ~40 s for this."""
    try:
        out = subprocess.run(
            ["rpm", "-q", "--qf", "%{NAME} %{INSTALLTIME} %{VERSION}-%{RELEASE}.%{ARCH}\\n",
             "kernel-core", *CORE],
            capture_output=True, text=True, timeout=10, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    boot, reasons, kernels = psutil.boot_time(), [], []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) != 3 or not parts[1].isdigit():
            continue
        if parts[0] == "kernel-core":
            kernels.append((int(parts[1]), parts[2]))
        elif int(parts[1]) > boot and parts[0] not in reasons:
            reasons.append(parts[0])
    if kernels and max(kernels)[1] != platform.release():
        reasons.insert(0, "kernel " + max(kernels)[1])
    return reasons


def status():
    pending = None
    try:
        with open(SCHEDULED, encoding="utf-8") as handle:
            data = dict(line.strip().split("=", 1) for line in handle if "=" in line)
        pending = {"mode": data.get("MODE", "")[:20], "at": int(data["USEC"]) // 1_000_000}
    except (OSError, KeyError, ValueError):
        pass
    reasons = reboot_reasons()
    return {"available": privileged.authorized(privileged.SYSTEM_HELPER, "ping"),
            "scheduled": pending, "reboot_needed": bool(reasons), "reasons": reasons or [],
            "checked": reasons is not None, "kernel": platform.release(),
            "phrases": {k: v for k, v in PHRASES.items() if v}}


def execute(action, text):
    if action not in PHRASES:
        raise ValueError("invalid_action")
    if text != PHRASES[action]:
        raise PermissionError("confirmation_required")
    privileged.system("power", action)
    return {"ok": True}
