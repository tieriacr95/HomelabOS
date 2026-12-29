import time

import pytest
from fastapi.testclient import TestClient

from app import main, recovery, second_factor as sf, store

PASSWORD = "very-long-test-password"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "db.sqlite")
    monkeypatch.setattr(main, "SETUP_TOKEN", "t")
    monkeypatch.setattr(main, "AGENT_TOKEN", "a" * 60)
    main.failed_logins.clear()
    sf._failures.clear()
    with TestClient(main.app) as c:
        r = c.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD, "setup_token": "t"})
        c.headers["X-CSRF-Token"] = r.json()["csrf"]
        yield c


def enrol(client):
    r = client.post("/api/auth/2fa/start", json={"password": PASSWORD})
    assert r.json()["qr"].startswith("data:image/svg+xml")
    secret, step = r.json()["secret"], int(time.time() // 30)
    r = client.post("/api/auth/2fa/enable", json={"code": sf.code_at(secret, step)})
    assert r.status_code == 200
    return secret, step, r.json()["backup_codes"]


def login(client, **extra):
    return client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD, **extra})


def test_rfc6238_vectors():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert sf.code_at(secret, 59 // 30) == "287082"
    assert sf.code_at(secret, 1111111109 // 30) == "081804"
    assert sf.matching_step(secret, "287082", now=59) == 1
    assert sf.matching_step(secret, "287082", last_step=1, now=59) is None


def test_enrolment_needs_password_and_valid_code(client):
    assert client.post("/api/auth/2fa/start", json={"password": "no"}).status_code == 403
    assert client.post("/api/auth/2fa/enable", json={"code": "123456"}).status_code == 409
    secret = client.post("/api/auth/2fa/start", json={"password": PASSWORD}).json()["secret"]
    wrong = sf.code_at(secret, int(time.time() // 30) + 50)
    assert client.post("/api/auth/2fa/enable", json={"code": wrong}).status_code == 403
    assert login(client).json().get("csrf")  # An unfinished enrolment never locks the account.


def test_enabling_ends_other_sessions(client):
    with TestClient(main.app) as other:
        assert login(other).status_code == 200
        enrol(client)
        assert other.get("/api/audit").status_code == 401
    assert client.get("/api/audit").status_code == 200


def test_login_requires_code_once(client):
    secret, step, backup = enrol(client)
    client.cookies.clear()
    r = login(client)
    assert r.json() == {"code_required": True} and "set-cookie" not in r.headers
    assert login(client, code=sf.code_at(secret, step)).status_code == 401  # Already used to enrol.
    code = sf.code_at(secret, step + 1)
    assert login(client, code=code).json()["csrf"]
    assert login(client, code=code).status_code == 401
    assert login(client, code=backup[0].upper()).status_code == 200
    assert login(client, code=backup[0]).status_code == 401
    assert login(client, code="１２３４５６").status_code == 401


def test_wrong_codes_are_throttled(client):
    _, _, backup = enrol(client)
    for _ in range(sf.MAX_FAILURES):
        assert login(client, code="000000x").status_code == 401
    assert login(client, code=backup[0]).status_code == 429


def test_console_can_disable(client, monkeypatch, capsys):
    enrol(client)
    monkeypatch.setattr(recovery.sys, "argv", ["recovery", "--disable-2fa"])
    recovery.main()
    assert login(client).json()["csrf"]
    with pytest.raises(SystemExit):
        recovery.main()


def test_power_and_firewall_need_two_steps_every_time(client, monkeypatch):
    calls = []

    async def agent(method, path, timeout=9, body=None):
        calls.append((path, body))
        return {"ok": True}
    monkeypatch.setattr(main, "agent_request", agent)
    power = {"action": "reboot", "confirmation_text": "REINICIAR FEDORA", "code": "123456"}
    rule = {"verb": "add", "zone": "public", "kind": "port", "value": "8443/tcp", "confirmation_text": "ABRIR 8443/tcp"}
    assert client.post("/api/ops/power", json=power).status_code == 403
    assert calls == []
    _, _, backup = enrol(client)
    assert client.post("/api/ops/power", json=power).status_code == 403
    assert calls == []
    assert client.post("/api/ops/power", json={**power, "code": backup[0]}).status_code == 200
    assert calls == [("/v1/power", {"action": "reboot", "confirmation_text": "REINICIAR FEDORA"})]
    assert client.post("/api/ops/firewall/try", json={**rule, "code": backup[0]}).status_code == 403
    assert client.post("/api/ops/firewall/try", json={**rule, "code": backup[1]}).status_code == 200
    # Going back never needs a code.
    assert client.post("/api/ops/firewall/undo").status_code == 200
    assert client.post("/api/ops/power/cancel").status_code == 200
    client.headers.pop("X-CSRF-Token")
    assert client.post("/api/ops/power/cancel").status_code == 403
