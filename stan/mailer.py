"""Sending. The one rule: nothing leaves without your approval of that exact text.

An approval stores a fingerprint of the message. If the message changes later,
the fingerprint stops matching and it goes back to you.
"""
import datetime as dt
import json
import smtplib
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from . import core, gate, guard, store

COLD = ("E1", "E2", "E3", "E4")
NOT_SENT = (smtplib.SMTPAuthenticationError, smtplib.SMTPConnectError, smtplib.SMTPHeloError,
            smtplib.SMTPSenderRefused, smtplib.SMTPRecipientsRefused, smtplib.SMTPNotSupportedError)


class Refused(Exception):
    """The message wasn't sent, and the reason is safe to show."""


def state():
    s = core.read_json(core.data("work", "send_state.json"), {}) or {}
    s.setdefault("threads", {})
    s.setdefault("replied", [])
    s.setdefault("log", [])
    s.setdefault("bounced", [])
    s.setdefault("paused", "")
    return s


def save_state(s):
    core.write_json(core.data("work", "send_state.json"), s)


fingerprint = core.fingerprint


def footer(step):
    """Opt-out line and postal address, added to every cold email."""
    if step not in COLD:
        return ""
    cfg = core.settings()
    lines = [x.strip() for x in (cfg["opt_out_line"], cfg["postal_address"]) if x and x.strip()]
    return "\n\n--\n" + "\n".join(lines) if lines else ""


# ---- limits ---------------------------------------------------------------

def cap_today(s=None, today=None):
    """Daily limit. It starts low and rises, so a new mailbox isn't marked as spam."""
    s, cfg = s or state(), core.settings()
    today = today or core.now().date()
    days = [e["at"][:10] for e in s["log"]] + [t["first_sent"] for t in s["threads"].values() if t.get("first_sent")]
    age = (today - dt.date.fromisoformat(min(days))).days if days else 0
    return max(0, min(int(cfg["daily_email_cap"]), int(cfg["first_day_cap"]) + age * int(cfg["ramp_per_day"])))


def sent_today(s, today=None):
    day = (today or core.now().date()).isoformat()
    logged = sum(1 for e in s["log"] if e["at"].startswith(day) and e["step"] in COLD)
    return max(logged, (s.get("sent_today") or {}).get(day, 0))


def bounce_rate(s):
    recent = [e for e in s["log"] if e["step"] in COLD][-100:]
    if not recent:
        return 0.0, 0
    bad = set(s["bounced"])
    return sum(1 for e in recent if e["to"].lower() in bad) / len(recent), len(recent)


def window_open(when=None):
    cfg, when = core.settings(), when or core.now()
    return when.weekday() in cfg["send_days"] and cfg["send_start"] <= when.strftime("%H:%M") < cfg["send_end"]


def why_waiting(s=None, when=None):
    """Why cold email can't go out right now, or an empty string."""
    s, when, cfg = s or state(), when or core.now(), core.settings()
    if s["paused"]:
        return f"Sending is paused: {s['paused']}"
    rate, total = bounce_rate(s)
    if total >= cfg["bounce_minimum_sent"] and rate > cfg["max_bounce_rate"]:
        return f"Too many bounces ({rate:.0%}). Check your addresses, then resume"
    if not window_open(when):
        return f"Outside sending hours ({cfg['send_start']} to {cfg['send_end']})"
    if sent_today(s, when.date()) >= cap_today(s, when.date()):
        return f"Today's limit of {cap_today(s, when.date())} emails is reached"
    cold = [e["at"] for e in s["log"] if e["step"] in COLD]
    if cold:
        gap = when - dt.datetime.strptime(cold[-1], "%Y-%m-%d %H:%M:%S")
        if dt.timedelta(0) <= gap < dt.timedelta(minutes=cfg["minutes_between_emails"]):
            return "Leaving a gap between emails"
    return ""


def pause(reason="you paused it"):
    with core.lock():
        s = state()
        s["paused"] = reason
        save_state(s)


def resume():
    with core.lock():
        s = state()
        s["paused"] = ""
        s["bounced"] = []                    # you've dealt with them; they stay suppressed
        save_state(s)


# ---- approval -------------------------------------------------------------

def _move(path, folder, d):
    core.write_json(path, d)
    target = core.drafts(folder) / path.name
    if path != target:
        path.replace(target)
    return target


def approve(name):
    """Record your approval. Email waits for its turn; WhatsApp goes now."""
    d = core.read_json(core.drafts("pending") / name) or {}
    if d.get("channel") == "email" and "@" in (d.get("to") or ""):
        from . import health
        if health.can_receive(d["to"]) is False:
            raise Refused(f"{d['to'].split('@')[1]} can't receive email, so this would bounce")
    with core.lock():
        path = core.drafts("pending") / name
        d = core.read_json(path)
        if not d:
            raise Refused("That draft is gone. Reload the page")
        d["to"] = (d.get("to") or "").strip()
        errors, _ = gate.check(d, store.find(d.get("domain")))
        if errors:
            raise Refused("; ".join(errors))
        s = state()
        if d["step"] != "REPLY" and d["domain"] in s["replied"]:
            _move(path, "stopped", d)
            raise Refused("Someone at this company replied, so the sequence was stopped")
        d.pop("hold", None)
        d.update(approved_at=core.stamp(), approval=fingerprint(d))
        if d["channel"] == "email":
            _move(path, "scheduled", d)
            return "Approved. " + (due_text(d, s) or "It goes out in the next minute")
        if d["channel"] == "whatsapp":
            if s["paused"]:
                raise Refused("Sending is paused")
            d["sending"] = core.stamp()
            core.write_json(path, d)
            try:
                _whatsapp(d)
            except Refused:
                d.pop("sending")
                core.write_json(path, d)
                raise
        return finish(path, d)


def finish(path, d):
    d.pop("sending", None)
    d["sent_at"] = core.stamp()
    _move(path, "sent", d)
    if d["step"] == "REPLY":
        from . import replies
        replies.set_status(d.get("reply_id"), "answered")
    else:
        store.set_status(d["domain"], "contacted", only_from=("new", "queued", "drafted"))
    core.log(f"sent {d['channel']} {d['step']} to {d['domain']}")
    return "Sent" if d["channel"] != "linkedin" else "Marked as sent"


def due_text(d, s):
    """What an approved email is waiting for, or an empty string."""
    if d["step"] in COLD[1:]:
        thread = s["threads"].get(f"{d['domain']}|{d['to']}")
        if not thread:
            return "It waits until the first email has gone"
        when = due_date(d, thread)
        if core.now().date() < when:
            return f"It goes out on {when:%d %b %Y}"
    return "" if d["step"] == "REPLY" else why_waiting(s)


def due_date(d, thread):
    return dt.date.fromisoformat(thread["first_sent"]) + dt.timedelta(days=int(d.get("send_after_days") or 0))


# ---- sending --------------------------------------------------------------

def _smtp(message):
    e = core.env()
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
        server.login(e["GMAIL_ADDRESS"], e["GMAIL_APP_PASSWORD"])
        server.send_message(message)


def build(d, s):
    e = core.env()
    user = e.get("GMAIL_ADDRESS", "")
    thread = s["threads"].get(f"{d['domain']}|{d['to']}")
    m = EmailMessage()
    m["From"] = formataddr((e.get("SENDER_NAME", ""), user))
    m["To"] = d["to"]
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=user.split("@")[-1])
    if d["step"] == "REPLY":
        base = d.get("subject") or "Your message"
        m["Subject"] = base if base.lower().startswith("re:") else f"Re: {base}"
        if d.get("in_reply_to"):
            m["In-Reply-To"] = d["in_reply_to"]
            m["References"] = d["in_reply_to"]
    elif d["step"] == "E1":
        m["Subject"] = d["subject"]
    else:
        m["Subject"] = "Re: " + thread["subject"]
        m["In-Reply-To"] = thread["last_id"]
        m["References"] = " ".join(thread["refs"])
    m.set_content(d["body"].rstrip() + footer(d["step"]) + "\n")
    return m


def send_due(transport=None, replies_checked=True):
    """Send approved email that is due. At most one cold email per call."""
    results = []
    with core.lock():
        for path in sorted(core.drafts("scheduled").glob("*.json"), key=_order):
            try:
                d = core.read_json(path)
            except ValueError:
                core.log(f"unreadable scheduled message {path.name}")
                continue
            s = state()
            if d.get("sending"):
                _hold(path, d, "The app stopped while sending this. Check your Sent folder before approving again")
                continue
            # version 1 approvals have no fingerprint: ask again rather than assume
            if d.get("approval") != fingerprint(d):
                _hold(path, d, "The text changed after approval, or it was approved in version 1")
                continue
            if d["step"] != "REPLY" and d["domain"] in s["replied"]:
                _move(path, "stopped", d)
                continue
            errors, _ = gate.check(d, store.find(d.get("domain")))
            if errors:
                _hold(path, d, "; ".join(errors))
                continue
            if d["step"] == "REPLY":
                if s["paused"]:
                    continue
            elif due_text(d, s) or (d["step"] != "E1" and not replies_checked):
                continue
            if not transport and not (core.env().get("GMAIL_ADDRESS") and core.env().get("GMAIL_APP_PASSWORD")):
                return results + ["Add your Gmail address and app password to .env"]
            message = build(d, s)
            d["sending"] = core.stamp()
            core.write_json(path, d)
            try:
                (transport or _smtp)(message)
            except NOT_SENT as error:
                d.pop("sending")
                codes = [c for c, _ in getattr(error, "recipients", {}).values()]
                if codes and min(codes) >= 500:
                    s["bounced"].append(d["to"].lower())
                    save_state(s)
                    guard.suppress(d["to"], "The address was refused")
                    _hold(path, d, "The mail server refused this address")
                else:
                    core.write_json(path, d)
                    core.log(f"not sent: {type(error).__name__}")
                    return results + ["Gmail refused the connection. Check .env"]
                continue
            except Exception as error:
                core.log(f"unclear result: {type(error).__name__}")
                _hold(path, d, "The connection broke while sending. Check your Sent folder before approving again")
                continue
            record(d, s, message)
            finish(path, d)
            results.append(f"Sent {d['step']} to {d['domain']}")
            if d["step"] in COLD:
                break
    return results


def _order(path):
    """Replies first, then follow-ups, then new companies."""
    step = path.stem.rsplit("__", 1)[-1]
    return (0 if step.startswith("REPLY") else 1 if step in COLD[1:] else 2, path.stat().st_mtime, path.name)


def _hold(path, d, reason):
    d.pop("approval", None)
    d.pop("sending", None)
    d["hold"] = reason
    _move(path, "pending", d)
    core.log(f"held {path.name}: {reason}")


def record(d, s, message):
    mid, when = message["Message-ID"], core.now()
    key = f"{d['domain']}|{d['to']}"
    if d["step"] in COLD:
        thread = s["threads"].get(key) or {"subject": d.get("subject", ""), "refs": [],
                                           "first_sent": when.date().isoformat()}
        thread["last_id"] = mid
        thread["refs"] = (thread["refs"] + [mid])[-20:]
        s["threads"][key] = thread
    s["log"].append({"at": when.strftime("%Y-%m-%d %H:%M:%S"), "to": d["to"], "domain": d["domain"],
                     "step": d["step"], "angle": d.get("angle", ""), "id": mid})
    save_state(s)


def _whatsapp(d):
    e = core.env()
    token, phone, template = e.get("WA_TOKEN"), e.get("WA_PHONE_NUMBER_ID"), e.get("WA_TEMPLATE_NAME")
    if not (token and phone and template):
        raise Refused("WhatsApp API isn't set up in .env. Use “Open in WhatsApp” instead")
    url = e.get("WA_API_URL") or f"https://graph.facebook.com/v21.0/{phone}/messages"
    payload = {"messaging_product": "whatsapp", "to": "".join(c for c in d["to"] if c.isdigit()),
               "type": "template",
               "template": {"name": template, "language": {"code": e.get("WA_TEMPLATE_LANG", "en")},
                            "components": [{"type": "body", "parameters": [
                                {"type": "text", "text": " ".join(d["body"].split())[:1000]}]}]}}
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30):
            pass
    except urllib.error.HTTPError as error:
        raise Refused(f"WhatsApp refused the message (error {error.code})")
