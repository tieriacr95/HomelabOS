"""Drive health from UDisks2 (no root needed) and which filesystems live on each drive."""
import json
import subprocess

import psutil

UD = "org.freedesktop.UDisks2."


def _objects():
    try:
        out = subprocess.run(
            ["busctl", "--json=short", "call", "org.freedesktop.UDisks2", "/org/freedesktop/UDisks2",
             "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"],
            capture_output=True, text=True, timeout=10, check=False)
        return json.loads(out.stdout)["data"][0] if out.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, IndexError):
        return None


def _value(interface, key, default=None):
    return (interface or {}).get(key, {}).get("data", default)


def _text(raw):
    """D-Bus byte paths arrive as arrays of integers ending in zero."""
    return bytes(raw or []).rstrip(b"\0").decode("utf-8", "replace")


def _celsius(kelvin):
    return round(kelvin - 273.15) if isinstance(kelvin, (int, float)) and kelvin > 0 else None


def _mounts(objects):
    by_device = {}
    for part in psutil.disk_partitions(all=False):
        by_device.setdefault(part.device, []).append(part.mountpoint)
    result = {}
    for item in objects.values():
        block = item.get(UD + "Block")
        if not block:
            continue
        drive = _value(block, "Drive", "/")
        if drive == "/":  # LUKS and LVM volumes point at the partition behind them.
            backing = objects.get(_value(block, "CryptoBackingDevice", "/"), {})
            drive = _value(backing.get(UD + "Block"), "Drive", "/")
        for device in {_text(_value(block, "Device")), _text(_value(block, "PreferredDevice"))}:
            result.setdefault(drive, set()).update(by_device.get(device, []))
    return result


def status():
    objects = _objects()
    if objects is None:
        return {"available": False, "error": "UDisks2 no está disponible", "items": []}
    mounts, items = _mounts(objects), []
    for path, item in objects.items():
        drive = item.get(UD + "Drive")
        ata, nvme = item.get(UD + "Drive.Ata"), item.get(UD + "NVMe.Controller")
        if not drive or not (ata or nvme):
            continue
        problems = []
        if ata:
            known = bool(_value(ata, "SmartSupported") and _value(ata, "SmartEnabled")
                         and _value(ata, "SmartUpdated"))
            hours = _value(ata, "SmartPowerOnSeconds", 0) // 3600
            selftest = _value(ata, "SmartSelftestStatus", "")
            if _value(ata, "SmartFailing"):
                problems.append("SMART anuncia un fallo inminente")
            if _value(ata, "SmartNumBadSectors", 0) > 0:
                problems.append(f"{_value(ata, 'SmartNumBadSectors')} sectores defectuosos")
            if _value(ata, "SmartNumAttributesFailing", 0) > 0:
                problems.append("Hay atributos SMART fuera de rango")
            updated, kelvin = _value(ata, "SmartUpdated"), _value(ata, "SmartTemperature")
        else:
            known = bool(_value(nvme, "SmartUpdated"))
            hours = _value(nvme, "SmartPowerOnHours", 0)
            selftest = _value(nvme, "SmartSelftestStatus", "")
            problems += ["Aviso NVMe: " + str(w)[:40] for w in _value(nvme, "SmartCriticalWarning", [])]
            updated, kelvin = _value(nvme, "SmartUpdated"), _value(nvme, "SmartTemperature")
        if selftest not in ("", "success", "inprogress", "interrupted", "aborted", "aborted_ctrl_reset"):
            problems.append("La última autoprueba falló")
        items.append({
            "id": path.rsplit("/", 1)[-1][:120], "model": _value(drive, "Model", "Disco")[:80],
            "kind": "NVMe" if nvme else "HDD" if _value(drive, "RotationRate", 0) else "SSD",
            "known": known, "problems": problems,
            "celsius": _celsius(kelvin) if known else None, "hours": hours if known else None,
            "updated": updated or None, "mounts": sorted(mounts.get(path, []))})
    return {"available": True, "error": None, "items": sorted(items, key=lambda d: d["model"])}
