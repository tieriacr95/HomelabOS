"""Authenticated administration API. Every operation runs in the host agent."""
import re
from urllib.parse import quote, urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .second_factor import require_fresh_code

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
DIGEST = r"^sha256:[a-f0-9]{64}$"
MESSAGES = {
    "system_helper_missing": "Falta autorizarlo en Fedora: ejecuta bash scripts/install_system_helper.sh",
    "helper_failed": "Fedora rechazó la operación",
    "change_pending": "Hay otro cambio del firewall esperando confirmación",
    "no_change": "Esa regla ya está como la pides",
    "revert_timer_failed": "No se pudo programar la vuelta atrás, así que no se cambió nada",
    "firewall_rejected": "El firewall rechazó el cambio",
    "nothing_pending": "Ya no hay ningún cambio pendiente",
    "already_reverted": "Se acabó el tiempo y el cambio ya se deshizo",
    "power_failed": "Fedora no aceptó la orden",
    "confirmation_required": "Escribe la confirmación indicada",
    "selection_changed": "La lista cambió desde que la abriste. Actualízala y vuelve a elegir.",
    "docker_unavailable": "Docker no está disponible",
    "scan_running": "Ya hay un análisis en marcha",
    "update_running": "Ya hay una actualización en marcha",
    "not_http": "Ese puerto no responde como una página web",
    "defined_in_file": "Este monitor está en config/services.json y se quita desde ahí",
    "service_not_found": "No se encontró el servicio",
    "port_not_published": "El servicio ya no publica ese puerto",
    "container_not_running": "El contenedor está detenido",
    "unsupported_container": "Este contenedor no se puede recrear con seguridad",
    "backup_not_configured": "No hay respaldos configurados",
    "image_ref_unsupported": "La imagen no se puede actualizar desde un registro",
    "timer_start_failed": "No se pudo iniciar la tarea",
    "timer_not_found": "No se encontró la tarea",
    "container_not_allowlisted": "El contenedor no está autorizado: ejecuta python3 scripts/authorize.py",
    "zone_not_active": "Esa zona del firewall no está activa",
    "invalid_rule": "Puerto o servicio no válido",
}


class WatchBody(BaseModel):
    id: str = Field(max_length=200)
    port: int = Field(ge=1, le=65535)


class UnwatchBody(BaseModel):
    url: str = Field(max_length=300)


class RemoveBody(BaseModel):
    containers: list[str] = Field(max_length=200)
    images: list[str] = Field(max_length=200)
    cache: bool
    confirmation_text: str = Field(max_length=40)


class ScanBody(BaseModel):
    mount: str = Field(max_length=300)


class TimerBody(BaseModel):
    name: str = Field(max_length=170)
    confirmation_text: str = Field(max_length=200)


class PowerBody(BaseModel):
    action: str = Field(pattern=r"^(reboot|poweroff)$")
    confirmation_text: str = Field(max_length=40)
    code: str = Field(max_length=20)


class FirewallBody(BaseModel):
    verb: str = Field(pattern=r"^(add|remove)$")
    zone: str = Field(pattern=r"^[A-Za-z0-9_-]{1,32}$")
    kind: str = Field(pattern=r"^(port|service)$")
    value: str = Field(max_length=50)
    confirmation_text: str = Field(max_length=70)
    code: str = Field(max_length=20)


class UpdateBody(BaseModel):
    running_image_id: str = Field(pattern=DIGEST)
    backup: bool
    confirmation_text: str = Field(max_length=150)


def make_router(current_user, csrf_user, relay, store):
    router = APIRouter(prefix="/api/ops", tags=["operations"])

    async def call(method, path, timeout=30, body=None):
        try:
            if body is None:
                return await relay(method, path, timeout=timeout)
            return await relay(method, path, timeout=timeout, body=body)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            try:
                code = exc.response.json().get("error")
            except (ValueError, AttributeError):
                code = None
            if status == 404 and code == "not_found":
                raise HTTPException(503, "El agente es de una versión anterior: ejecuta bash scripts/install.sh")
            raise HTTPException(status if status in (403, 404, 409, 422) else 502,
                                MESSAGES.get(code, "El agente no pudo completar la operación"))
        except (httpx.HTTPError, RuntimeError, ValueError):
            raise HTTPException(503, "Agente Fedora no disponible")

    async def act(user, action, target, path, body, timeout=45):
        try:
            result = await call("POST", path, timeout, body)
        except HTTPException as exc:
            store.log(user["username"], action, target, "denied" if exc.status_code == 403 else "failed")
            raise
        store.log(user["username"], action, target, "ok" if result.get("ok", True) else "failed")
        return result

    def valid_name(name):
        if not NAME.fullmatch(name):
            raise HTTPException(422, "Nombre no válido")
        return quote(name, safe="")

    def read(route, path, timeout=30):
        async def endpoint(user=Depends(current_user)):
            return await call("GET", path, timeout)
        router.add_api_route(route, endpoint, methods=["GET"])

    read("/services", "/v1/services", 45)
    read("/cleanup", "/v1/cleanup", 90)
    read("/cleanup/scans", "/v1/cleanup/scans")
    read("/timers", "/v1/timers")
    read("/power", "/v1/power")
    read("/firewall", "/v1/firewall")
    read("/media", "/v1/media")
    read("/updates/jobs", "/v1/updates/jobs")

    @router.get("/remote")
    async def remote(refresh: bool = False, user=Depends(current_user)):
        return await call("GET", "/v1/remote" + ("?refresh=true" if refresh else ""))

    @router.get("/disks")
    async def disks(user=Depends(current_user)):
        result = await call("GET", "/v1/disks")
        result["forecast"] = store.disk_forecast()
        return result

    @router.get("/journal")
    async def journal(unit: str = Query("", max_length=210), scope: str = Query("system", pattern="^(system|user)$"),
                      since: str = Query("24h", pattern="^(1h|6h|24h|7d|30d)$"),
                      priority: str = Query("all", pattern="^(all|warning|err|crit)$"),
                      text: str = Query("", max_length=100), user=Depends(current_user)):
        query = urlencode({"unit": unit, "scope": scope, "since": since, "priority": priority, "text": text})
        return await call("GET", "/v1/journal?" + query)

    @router.get("/updates/{name}/preview")
    async def update_preview(name: str, user=Depends(current_user)):
        return await call("GET", f"/v1/updates/{valid_name(name)}/preview")

    @router.post("/updates/{name}/apply")
    async def update_apply(name: str, body: UpdateBody, user=Depends(csrf_user)):
        return await act(user, "container_update", name, f"/v1/updates/{valid_name(name)}/apply", body.model_dump())

    @router.post("/services/watch")
    async def watch(body: WatchBody, user=Depends(csrf_user)):
        return await act(user, "monitor_add", f"{body.id}:{body.port}", "/v1/services/watch", body.model_dump())

    @router.post("/services/unwatch")
    async def unwatch(body: UnwatchBody, user=Depends(csrf_user)):
        return await act(user, "monitor_remove", body.url[:120], "/v1/services/unwatch", body.model_dump())

    @router.post("/cleanup/remove")
    async def remove(body: RemoveBody, user=Depends(csrf_user)):
        target = f"{len(body.containers)} contenedores, {len(body.images)} imágenes" + (", caché" if body.cache else "")
        return await act(user, "cleanup", target, "/v1/cleanup/remove", body.model_dump(), 900)

    @router.post("/cleanup/scan")
    async def scan(body: ScanBody, user=Depends(csrf_user)):
        return await act(user, "disk_scan", body.mount[:120], "/v1/cleanup/scan", body.model_dump())

    @router.post("/timers/run")
    async def run_timer(body: TimerBody, user=Depends(csrf_user)):
        return await act(user, "timer_run", body.name, "/v1/timers/run", body.model_dump())

    @router.post("/power")
    async def power(body: PowerBody, user=Depends(csrf_user)):
        require_fresh_code(store, user, body.code)
        return await act(user, body.action, "fedora", "/v1/power", body.model_dump(exclude={"code"}))

    # Going back to safety never asks for anything.
    @router.post("/power/cancel")
    async def power_cancel(user=Depends(csrf_user)):
        return await act(user, "power_cancel", "fedora", "/v1/power", {"action": "cancel", "confirmation_text": ""})

    @router.post("/firewall/try")
    async def firewall_try(body: FirewallBody, user=Depends(csrf_user)):
        require_fresh_code(store, user, body.code)
        return await act(user, "firewall_" + body.verb, f"{body.zone} {body.value}", "/v1/firewall/try",
                         body.model_dump(exclude={"code"}))

    @router.post("/firewall/{decision}")
    async def firewall_decide(decision: str, user=Depends(csrf_user)):
        if decision not in ("confirm", "undo"):
            raise HTTPException(404, "Operación no encontrada")
        return await act(user, "firewall_" + decision, "firewalld", "/v1/firewall/" + decision, {})

    return router
