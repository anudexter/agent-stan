"""Shared basics: folders, settings, safe file writes and a cross-process lock."""
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

ROOT = Path(os.environ.get("STAN_HOME") or Path(__file__).resolve().parent.parent).resolve()

DEFAULTS = {
    "timezone": "Asia/Kolkata",
    "send_days": [0, 1, 2, 3, 4],            # Monday is 0
    "send_start": "09:00",
    "send_end": "18:00",
    "daily_email_cap": 30,
    "first_day_cap": 5,                      # sending ramps up from here
    "ramp_per_day": 3,
    "minutes_between_emails": 4,
    "max_bounce_rate": 0.05,
    "bounce_minimum_sent": 20,
    "opt_out_line": "Not relevant? Just reply and tell me, and I won't write again.",
    "postal_address": "",
    "allowed_link_domains": [],
    "ryan_queue_size": 3,
    "booking_link": "",                      # Ryan may use it in answers, never in cold email
    "john_every_hours": 2,
    "ryan_every_hours": 3,
    "stan_every_hours": 1,
    "john_runs_per_day": 6,
    "ryan_runs_per_day": 6,
    "stan_runs_per_day": 8,
    "stan_batch": 6,                         # drafts Stan checks in one run
    "run_timeout_minutes": 60,
    "pause_john_when_waiting": 30,
    "watch_per_day": 40,                     # listed companies whose sites are read again
    "watch_every_days": 14,
    "ads_country": "IN",
}


def data(*parts):
    return ROOT.joinpath("data", *parts)


def drafts(folder):
    p = data("drafts", folder)
    p.mkdir(parents=True, exist_ok=True)
    return p


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, value):
    """Write to a temporary file first, so a crash can't leave half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    for attempt in range(6):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:              # Windows: another program has it open
            if attempt == 5:
                raise
            time.sleep(0.1 * (attempt + 1))


def env():
    values = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"')
    return values


def settings():
    merged = dict(DEFAULTS)
    merged.update(read_json(ROOT / "config" / "settings.json", {}) or {})
    cap = env().get("DAILY_EMAIL_CAP")       # kept for version 1 users
    if cap and cap.isdigit():
        merged["daily_email_cap"] = min(int(cap), int(merged["daily_email_cap"]))
    return merged


def now():
    """Local time where the sender works, without a time zone attached."""
    name = settings()["timezone"]
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo(name)).replace(tzinfo=None)
    except Exception:
        return dt.datetime.now()             # no time zone data: use the PC's clock


def stamp(value=None):
    return (value or now()).strftime("%Y-%m-%d %H:%M")


def log(message):
    path = ROOT / "logs" / "stan.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{now():%Y-%m-%d %H:%M:%S} {message}\n")


def norm_domain(value):
    value = re.sub(r"^[a-z]+://", "", (value or "").strip().lower())
    value = re.split(r"[/?#]", value)[0].split("@")[-1].split(":")[0].strip(".")
    return value[4:] if value.startswith("www.") else value


def fingerprint(d):
    """Identifies one exact message to one exact person."""
    parts = [d.get(k) or "" for k in ("channel", "step", "domain", "to", "subject", "body")]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def slug(value):
    return re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")[:60] or "x"


_thread_lock = threading.RLock()
_depth = 0


@contextlib.contextmanager
def lock(timeout=30):
    """One writer at a time, across threads and processes. Safe to nest."""
    global _depth
    with _thread_lock:
        path = data("work", "store.lock")
        if _depth == 0:
            path.parent.mkdir(parents=True, exist_ok=True)
            deadline = time.time() + timeout
            while True:
                try:
                    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    os.write(fd, str(os.getpid()).encode())
                    os.close(fd)
                    break
                except (FileExistsError, PermissionError):
                    with contextlib.suppress(OSError):
                        if time.time() - path.stat().st_mtime > 300:
                            path.unlink()    # left behind by a crash
                            continue
                    if time.time() > deadline:
                        raise TimeoutError("Another part of Agent Stan is busy. Try again.")
                    time.sleep(0.05)
        _depth += 1
        try:
            yield
        finally:
            _depth -= 1
            if _depth == 0:
                with contextlib.suppress(OSError):
                    path.unlink()
