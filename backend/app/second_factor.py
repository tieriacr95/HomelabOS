"""Time-based codes (RFC 6238) with single-use backup codes.

Also the gate for actions that can cut access to the server: those need a
fresh code every time, so a stolen session is not enough.
"""
import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
from urllib.parse import quote

import segno
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

PERIOD = 30
MAX_FAILURES = 6
WINDOW = 600
_failures = {}


def code_at(secret, step):
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def matching_step(secret, code, last_step=0, now=None):
    """The 30-second step a code belongs to, or None. A used step never matches again."""
    current = int((time.time() if now is None else now) // PERIOD)
    for step in (current, current - 1, current + 1):
        if step > last_step and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def verify(store, user_id, code):
    """Check an app code or a backup code, consuming it. Raises 401 or 429."""
    now = time.time()
    recent = [t for t in _failures.get(user_id, []) if now - t < WINDOW]
    if len(recent) >= MAX_FAILURES:
        raise HTTPException(429, "Demasiados códigos incorrectos. Espera 10 minutos.")
    code = "".join(code.split()).lower().replace("-", "")
    factor = store.second_factor(user_id)
    accepted = False
    if factor and factor["enabled"] and code.isascii():
        if len(code) == 6 and code.isdigit():
            step = matching_step(factor["secret"], code, factor["last_step"])
            accepted = step is not None and store.use_step(user_id, step)
        elif code:
            accepted = store.use_backup_code(user_id, store.hash_token(code))
    if not accepted:
        _failures[user_id] = recent + [now]
        raise HTTPException(401, "Código incorrecto o ya usado. Espera al siguiente.")
    _failures.pop(user_id, None)


def require_fresh_code(store, user, code):
    factor = store.second_factor(user["id"])
    if not factor or not factor["enabled"]:
        raise HTTPException(403, "Activa primero la verificación en dos pasos en Configuración.")
    try:
        verify(store, user["id"], code)
    except HTTPException as exc:
        # 401 would tell the panel that the session has ended.
        raise HTTPException(403 if exc.status_code == 401 else exc.status_code, exc.detail)


class PasswordBody(BaseModel):
    password: str = Field(max_length=256)


class CodeBody(BaseModel):
    code: str = Field(min_length=6, max_length=20)


def make_router(current_user, csrf_user, store, cookie):
    router = APIRouter(prefix="/api/auth/2fa", tags=["2fa"])

    @router.get("")
    def status(user=Depends(current_user)):
        factor = store.second_factor(user["id"])
        enabled = bool(factor and factor["enabled"])
        return {"enabled": enabled, "backup_codes": len(json.loads(factor["backup_codes"])) if enabled else 0}

    @router.post("/start")
    def start(body: PasswordBody, user=Depends(csrf_user)):
        factor = store.second_factor(user["id"])
        if factor and factor["enabled"]:
            raise HTTPException(409, "La verificación en dos pasos ya está activa")
        try:
            PasswordHasher().verify(store.find_user(user["username"])["password_hash"], body.password)
        except VerificationError:
            raise HTTPException(403, "Contraseña incorrecta")
        secret = base64.b32encode(secrets.token_bytes(20)).decode()
        store.save_factor(user["id"], secret)
        uri = (f"otpauth://totp/{quote('HomeLab OS:' + user['username'])}?secret={secret}"
               f"&issuer={quote('HomeLab OS')}")
        return {"secret": secret, "qr": segno.make(uri, error="m").svg_data_uri(scale=5, border=3, light="#fff")}

    @router.post("/enable")
    def enable(body: CodeBody, request: Request, user=Depends(csrf_user)):
        factor = store.second_factor(user["id"])
        if not factor or factor["enabled"]:
            raise HTTPException(409, "Vuelve a empezar la activación")
        step = matching_step(factor["secret"], body.code.strip()) if body.code.strip().isascii() else None
        if step is None:
            raise HTTPException(403, "El código no coincide. Comprueba la hora del teléfono.")
        codes = [secrets.token_hex(5) for _ in range(8)]
        store.enable_factor(user["id"], step, [store.hash_token(c) for c in codes],
                            request.cookies.get(cookie))
        store.log(user["username"], "2fa_enable", "admin", "ok")
        return {"backup_codes": [c[:5] + "-" + c[5:] for c in codes]}

    @router.post("/disable")
    def disable(body: CodeBody, user=Depends(csrf_user)):
        require_fresh_code(store, user, body.code)
        store.remove_factor(user["id"])
        store.log(user["username"], "2fa_disable", "admin", "ok")
        return {"enabled": False}

    return router
