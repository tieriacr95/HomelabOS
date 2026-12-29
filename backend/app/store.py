"""Local state and authentication storage. Every connection is short-lived."""
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path

DB_PATH = Path(os.getenv("HOMELAB_DB_PATH", "/data/homelabos.db"))


def connect():
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=10000")
    return db


def initialize():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
          id INTEGER PRIMARY KEY,
          username TEXT NOT NULL UNIQUE,
          password_hash TEXT NOT NULL,
          created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
          token_hash TEXT PRIMARY KEY,
          user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          csrf TEXT NOT NULL,
          expires_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS recovery_codes (
          user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          code_hash TEXT NOT NULL UNIQUE,
          expires_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS metrics (
          id INTEGER PRIMARY KEY,
          timestamp INTEGER NOT NULL,
          cpu REAL NOT NULL,
          memory REAL NOT NULL,
          disk REAL NOT NULL,
          running_containers INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_metrics_time ON metrics(timestamp);
        CREATE TABLE IF NOT EXISTS audit (
          id INTEGER PRIMARY KEY,
          timestamp INTEGER NOT NULL,
          actor TEXT NOT NULL,
          action TEXT NOT NULL,
          target TEXT NOT NULL,
          result TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS security_scans (
          id INTEGER PRIMARY KEY,
          timestamp INTEGER NOT NULL,
          critical INTEGER NOT NULL,
          high INTEGER NOT NULL,
          medium INTEGER NOT NULL,
          info INTEGER NOT NULL,
          non_loopback INTEGER,
          checks_available INTEGER NOT NULL,
          ssh_failed INTEGER,
          selinux TEXT NOT NULL,
          firewall TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_security_scans_time ON security_scans(timestamp);
        CREATE TABLE IF NOT EXISTS container_metrics (
          id INTEGER PRIMARY KEY,
          timestamp INTEGER NOT NULL,
          container TEXT NOT NULL,
          cpu_percent REAL NOT NULL,
          mem_percent REAL NOT NULL,
          pids INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_container_metrics_time_name
          ON container_metrics(timestamp, container);
        CREATE TABLE IF NOT EXISTS disk_metrics (
          timestamp INTEGER NOT NULL,
          mount TEXT NOT NULL,
          used INTEGER NOT NULL,
          free INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_disk_metrics ON disk_metrics(mount, timestamp);
        CREATE TABLE IF NOT EXISTS second_factor (
          user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          secret TEXT NOT NULL,
          enabled INTEGER NOT NULL DEFAULT 0,
          last_step INTEGER NOT NULL DEFAULT 0,
          backup_codes TEXT NOT NULL DEFAULT '[]'
        );
        """)


def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def user_count():
    with connect() as db:
        return db.execute("SELECT count(*) FROM users").fetchone()[0]


def find_user(username):
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        return dict(row) if row else None


def create_first_user(username, password_hash):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT count(*) FROM users").fetchone()[0]:
            raise ValueError("Already configured")
        db.execute("INSERT INTO users(username,password_hash,created_at) VALUES(?,?,?)",
                   (username, password_hash, int(time.time())))


def issue_recovery_code(code):
    with connect() as db:
        issued = db.execute("""
          INSERT OR REPLACE INTO recovery_codes(user_id, code_hash, expires_at)
          SELECT id, ?, ? FROM users ORDER BY id LIMIT 1
        """, (hash_token(code), int(time.time()) + 15 * 60))
        return issued.rowcount == 1


def recovery_user(code_hash):
    with connect() as db:
        return db.execute("""
          SELECT users.id, users.username FROM users JOIN recovery_codes
          ON users.id=recovery_codes.user_id WHERE code_hash=? AND expires_at>?
        """, (code_hash, int(time.time()))).fetchone()


def reset_password(user, code_hash, password_hash):
    with connect() as db:
        used = db.execute("""
          DELETE FROM recovery_codes WHERE user_id=? AND code_hash=? AND expires_at>?
        """, (user["id"], code_hash, int(time.time())))
        if not used.rowcount:
            return False
        db.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash, user["id"]))
        db.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
        db.execute("INSERT INTO audit(timestamp,actor,action,target,result) VALUES(?,?,?,?,?)",
                   (int(time.time()), user["username"], "password_reset", "admin", "ok"))
        return True


def create_session(username, password_hash, token, csrf, expires):
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE expires_at<?", (int(time.time()),))
        # A reset may have changed the password since login verified it.
        created = db.execute("""
          INSERT INTO sessions(token_hash,user_id,csrf,expires_at)
          SELECT ?, id, ?, ? FROM users WHERE username=? AND password_hash=?
        """, (hash_token(token), csrf, expires, username, password_hash))
        return created.rowcount == 1


def session_user(token):
    if not token:
        return None
    with connect() as db:
        row = db.execute("""
          SELECT users.id, users.username, sessions.csrf
          FROM sessions JOIN users ON users.id=sessions.user_id
          WHERE sessions.token_hash=? AND sessions.expires_at>?
        """, (hash_token(token), int(time.time()))).fetchone()
        return dict(row) if row else None


def remove_session(token):
    if token:
        with connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (hash_token(token),))


def second_factor(user_id):
    with connect() as db:
        row = db.execute("SELECT * FROM second_factor WHERE user_id=?", (user_id,)).fetchone()
        return dict(row) if row else None


def save_factor(user_id, secret):
    """Start (or restart) an enrolment. Never touches one that is already active."""
    with connect() as db:
        db.execute("""
          INSERT INTO second_factor(user_id,secret) VALUES(?,?)
          ON CONFLICT(user_id) DO UPDATE SET secret=excluded.secret WHERE enabled=0
        """, (user_id, secret))


def enable_factor(user_id, step, code_hashes, session_token):
    with connect() as db:
        db.execute("UPDATE second_factor SET enabled=1,last_step=?,backup_codes=? WHERE user_id=?",
                   (step, json.dumps(code_hashes), user_id))
        # Sessions opened with only a password must sign in again.
        db.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?",
                   (user_id, hash_token(session_token or "")))


def use_step(user_id, step):
    with connect() as db:
        return db.execute("UPDATE second_factor SET last_step=? WHERE user_id=? AND last_step<?",
                          (step, user_id, step)).rowcount == 1


def use_backup_code(user_id, code_hash):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT backup_codes FROM second_factor WHERE user_id=?", (user_id,)).fetchone()
        codes = json.loads(row[0]) if row else []
        if code_hash not in codes:
            return False
        codes.remove(code_hash)
        db.execute("UPDATE second_factor SET backup_codes=? WHERE user_id=?", (json.dumps(codes), user_id))
        return True


def remove_factor(user_id=None):
    """Without a user it clears the only account, from the server console."""
    with connect() as db:
        if user_id is None:
            return db.execute("DELETE FROM second_factor").rowcount > 0
        return db.execute("DELETE FROM second_factor WHERE user_id=?", (user_id,)).rowcount > 0


def record_disks(snapshot):
    now, disks = int(time.time()), (snapshot or {}).get("disks") or []
    with connect() as db:
        last = db.execute("SELECT max(timestamp) FROM disk_metrics").fetchone()[0]
        if not disks or (last is not None and now - last < 3600):
            return
        db.executemany("INSERT INTO disk_metrics VALUES(?,?,?,?)",
                       [(now, d["mount"], d["used"], d["free"]) for d in disks])
        db.execute("DELETE FROM disk_metrics WHERE timestamp<?", (now - 90 * 86400,))


def disk_forecast():
    """Days until each filesystem fills up at the pace of the last 30 days."""
    since = int(time.time()) - 30 * 86400
    series = {}
    with connect() as db:
        for row in db.execute("SELECT * FROM disk_metrics WHERE timestamp>=? ORDER BY timestamp", (since,)):
            series.setdefault(row["mount"], []).append(row)
    result = {}
    for mount, rows in series.items():
        span = (rows[-1]["timestamp"] - rows[0]["timestamp"]) / 86400
        if span < 3 or len(rows) < 12:
            result[mount] = {"ready": False}
            continue
        # Least squares: one big copy or deletion does not decide the slope alone.
        days = [(r["timestamp"] - rows[0]["timestamp"]) / 86400 for r in rows]
        mid, mean = sum(days) / len(days), sum(r["used"] for r in rows) / len(rows)
        slope = sum((d - mid) * (r["used"] - mean) for d, r in zip(days, rows)) / sum((d - mid) ** 2 for d in days)
        left = rows[-1]["free"] / slope if slope > 0 else None
        result[mount] = {"ready": True, "per_day": round(slope), "sample_days": round(span),
                         "days_left": round(left) if left is not None and left < 3650 else None}
    return result


def add_metric(snapshot):
    if not snapshot:
        return
    cpu = float(snapshot.get("cpu", {}).get("percent", 0))
    memory = float(snapshot.get("memory", {}).get("percent", 0))
    disks = snapshot.get("disks") or []
    root = next((d for d in disks if d.get("mount") == "/"), None)
    disk = float((root or (disks[0] if disks else {})).get("percent", 0))
    running = sum(1 for c in snapshot.get("containers", []) if c.get("state") == "running")
    now = int(time.time())
    with connect() as db:
        last = db.execute("SELECT timestamp FROM metrics ORDER BY id DESC LIMIT 1").fetchone()
        if last is None or now - last[0] >= 60:
            db.execute("INSERT INTO metrics(timestamp,cpu,memory,disk,running_containers) VALUES(?,?,?,?,?)",
                       (now, cpu, memory, disk, running))
            db.execute("DELETE FROM metrics WHERE timestamp<?", (now - 30 * 86400,))


def history(hours=24):
    since = int(time.time()) - hours * 3600
    with connect() as db:
        return [dict(r) for r in db.execute(
            "SELECT timestamp,cpu,memory,disk,running_containers FROM metrics "
            "WHERE timestamp>=? ORDER BY timestamp", (since,)).fetchall()]


def log(actor, action, target, result):
    with connect() as db:
        db.execute("INSERT INTO audit(timestamp,actor,action,target,result) VALUES(?,?,?,?,?)",
                   (int(time.time()), actor, action, target, result))


def recent_audit():
    with connect() as db:
        return [dict(r) for r in db.execute(
            "SELECT timestamp,actor,action,target,result FROM audit ORDER BY id DESC LIMIT 50").fetchall()]


def record_security_scan(report):
    """Store aggregated findings only; never persist port/process/user or journal details."""
    now = int(time.time())
    summary = report.get("summary", {})
    with connect() as db:
        last = db.execute("SELECT timestamp FROM security_scans ORDER BY id DESC LIMIT 1").fetchone()
        if last is not None and now - last[0] < 600:
            return False
        db.execute("""
            INSERT INTO security_scans(
              timestamp,critical,high,medium,info,non_loopback,
              checks_available,ssh_failed,selinux,firewall
            ) VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (now, int(summary.get("critical", 0)), int(summary.get("high", 0)),
              int(summary.get("medium", 0)), int(summary.get("info", 0)),
              summary.get("visible_ports"), int(summary.get("checks_available", 0)),
              report.get("authentication", {}).get("ssh_failed"),
              str(report.get("selinux", {}).get("mode", "unknown"))[:40],
              str(report.get("firewall", {}).get("state", "unknown"))[:40]))
        db.execute("DELETE FROM security_scans WHERE timestamp<?", (now - 30 * 86400,))
    return True


def security_history(days=7):
    since = int(time.time()) - days * 86400
    with connect() as db:
        return [dict(row) for row in db.execute("""
            SELECT timestamp,critical,high,medium,info,non_loopback,
                   checks_available,ssh_failed,selinux,firewall
            FROM security_scans WHERE timestamp>=? ORDER BY timestamp DESC LIMIT 150
        """, (since,)).fetchall()]


def _percent(text):
    try:
        value = float(str(text).strip().rstrip("%"))
        if not (0 <= value <= 100000):
            raise ValueError("Out of bounds")
        return round(value, 3)
    except (TypeError, ValueError):
        return None


def record_container_stats(snapshot):
    """Persist metric samples at most once per minute, independent of dashboard."""
    import re
    now = int(time.time())
    if not isinstance(snapshot, dict) or snapshot.get("error"):
        return 0
    items = snapshot.get("items", [])
    if not isinstance(items, list):
        return 0
    rows = []
    for item in items[:400]:
        if not isinstance(item, dict):
            continue
        name = item.get("name", "")
        if not isinstance(name, str) or not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", name):
            continue
        cpu = _percent(item.get("cpu"))
        memory = _percent(item.get("memory_percent"))
        if cpu is None or memory is None:
            continue
        try:
            pids = max(0, int(item.get("pids", 0)))
        except (ValueError, TypeError):
            pids = 0
        rows.append((now, name, cpu, memory, pids))
    if not rows:
        return 0
    with connect() as db:
        recent = db.execute("SELECT max(timestamp) FROM container_metrics").fetchone()[0]
        if recent is not None and now - recent < 60:
            return 0
        db.executemany("""INSERT INTO container_metrics
            (timestamp,container,cpu_percent,mem_percent,pids)
            VALUES (?,?,?,?,?)""", rows)
        db.execute("DELETE FROM container_metrics WHERE timestamp<?",
                   (now - 30 * 86400,))
    return len(rows)


def _bucket_seconds(hours):
    return {1:60,6:300,24:900,168:3600,720:21600}[hours]


def host_history(hours=24):
    """Time buckets avoid truncating 30 days to a misleading first 1000 rows."""
    if hours not in (1,6,24,168,720):
        raise ValueError("Invalid range")
    since=int(time.time())-hours*3600
    bucket=_bucket_seconds(hours)
    with connect() as db:
        return [dict(row) for row in db.execute("""
            SELECT (timestamp / ?)*? AS timestamp,
                ROUND(AVG(cpu),2) AS cpu, ROUND(AVG(memory),2) AS memory,
                ROUND(AVG(disk),2) AS disk, ROUND(AVG(running_containers),2) AS running_containers,
                count(*) AS samples
            FROM metrics WHERE timestamp>=?
            GROUP BY (timestamp / ?) ORDER BY timestamp LIMIT 1000
        """,(bucket,bucket,since,bucket))]


def host_forecast(hours=168):
    """Conservative straight-line *projection*, not a predictive alert."""
    if hours not in (1,6,24,168,720):
        raise ValueError("Invalid range")
    rows=host_history(hours)
    if len(rows)<12 or rows[-1]["timestamp"]-rows[0]["timestamp"]<12*3600:
        return {"available":False,"reason":"Se necesitan al menos 12 horas de muestras para proyectar"}
    days=(rows[-1]["timestamp"]-rows[0]["timestamp"])/86400
    if days<=0:
        return {"available":False}
    result={"available":True,"method":"linear_indicative","horizon_hours":24,"metrics":{}}
    n=len(rows)
    for key in ("cpu","memory","disk"):
        # Use first/last 20% average to reduce individual sensor spikes.
        count=max(3,n//5)
        first=sum(float(row[key]) for row in rows[:count])/count
        last=sum(float(row[key]) for row in rows[-count:])/count
        per_day=(last-first)/days
        if key=="disk":
            projection=max(0,min(100,round(last+per_day,1)))
            result["metrics"][key]={"latest":round(last,1),
                                   "change_per_day":round(per_day,2),
                                   "projected_24h":projection}
        else:
            result["metrics"][key]={"latest":round(last,1),
                                   "change_per_day":round(per_day,2),
                                   "projected_24h":max(0,min(100,round(last+per_day,1)))}
    result["note"]="Extrapolación lineal indicativa de promedios, sin garantías. No activa reparaciones automáticas."
    return result


def container_history(name, hours=24):
    import re
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}",name):
        raise ValueError("Invalid container name")
    if hours not in (1,6,24,168,720):
        raise ValueError("Invalid range")
    since=int(time.time())-hours*3600
    bucket=_bucket_seconds(hours)
    with connect() as db:
        return [dict(row) for row in db.execute("""
            SELECT (timestamp / ?)*? AS timestamp,
                   ROUND(AVG(cpu_percent),3) AS cpu_percent,
                   ROUND(AVG(mem_percent),3) AS mem_percent,
                   ROUND(AVG(pids),1) AS pids, count(*) AS samples
            FROM container_metrics WHERE container=? AND timestamp>=?
            GROUP BY (timestamp / ?) ORDER BY timestamp LIMIT 1000
        """,(bucket,bucket,name,since,bucket))]
