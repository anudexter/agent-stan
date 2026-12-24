"""Reading replies: match them to what was sent, then stop, record or hand over.

Only message headers are read to find matches. The body is fetched for matches only.
"""
import email
import email.policy
import html
import imaplib
import re
from email.utils import parseaddr

from . import core, guard, mailer, store

HEADERS = "FROM SUBJECT IN-REPLY-TO REFERENCES MESSAGE-ID AUTO-SUBMITTED X-FAILED-RECIPIENTS PRECEDENCE"
AUTO = re.compile(r"^(automatic reply|auto(matic)?[- ]?(reply|response)|out of (the )?office|ooo\b|on leave)", re.I)


def folder():
    p = core.data("replies")
    p.mkdir(parents=True, exist_ok=True)
    return p


def all_replies():
    found = [core.read_json(f) for f in folder().glob("*.json")]
    return sorted((r for r in found if r), key=lambda r: r["at"], reverse=True)


def set_status(reply_id, status):
    path = folder() / f"{core.slug(reply_id)}.json"
    r = core.read_json(path)
    if r:
        r["status"] = status
        core.write_json(path, r)


def needing_draft():
    """Replies from people that have no answer drafted yet."""
    drafted = set()
    for name in ("pending", "scheduled", "sent", "rejected"):
        for f in core.drafts(name).glob("*__REPLY-*.json"):
            drafted.add((core.read_json(f) or {}).get("reply_id"))
    rows = store.load()
    out = []
    for r in all_replies():
        if r["kind"] == "human" and r["status"] == "open" and r["id"] not in drafted:
            company = store.find(r["domain"], rows) or {}
            sent = [core.read_json(f) for f in core.drafts("sent").glob(f"{r['domain']}__*.json")]
            out.append({**r, "company": company.get("company", r["domain"]),
                        "hooks": company.get("hooks", []),
                        "booking_link": core.settings()["booking_link"],
                        "we_sent": [{"step": d["step"], "body": d["body"]} for d in sent
                                    if d and d["channel"] == "email" and d["to"].lower() == r["from"].lower()]})
    return out[:5]


def strip_quoted(text):
    """Keep only what they wrote, not the email they replied to."""
    keep = []
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        if re.match(r"^\s*(>|-{2,}\s*original message|_{10,}|from:\s.+@)", line, re.I):
            break
        if re.match(r"^\s*on .{5,200}(wrote:)?\s*$", line, re.I) and ("wrote:" in line or "@" in line or
                                                                     re.search(r"\b20\d\d\b", line)):
            break
        keep.append(line)
    return "\n".join(keep).strip()


def body_text(message):
    part = message.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, UnicodeDecodeError):
        text = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    if part.get_content_type() == "text/html":
        text = re.sub(r"(?is)<(blockquote|style|script)\b.*?</\1>|<div class=\"gmail_quote.*", "", text)
        text = html.unescape(re.sub(r"(?s)<[^>]+>", "", re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", text)))
    return text


def match(headers, s):
    """Which company a message belongs to: by thread first, then by sender."""
    ids = " ".join(str(headers.get(k) or "") for k in ("In-Reply-To", "References"))
    for entry in s["log"]:
        if entry["id"] in ids:
            return entry["domain"]
    for key, thread in s["threads"].items():
        if any(ref in ids for ref in thread.get("refs", [])):
            return key.split("|")[0]
    sender = parseaddr(str(headers.get("From") or ""))[1].lower()
    host = sender.rpartition("@")[2]
    for key in s["threads"]:
        domain, to = key.split("|", 1)
        if sender == to.lower():
            return domain
        if host not in guard.FREE_MAIL and (host == domain or host.endswith("." + domain)):
            return domain
    return ""


def classify(headers, text):
    sender = parseaddr(str(headers.get("From") or ""))[1].lower()
    subject = str(headers.get("Subject") or "")
    if headers.get("X-Failed-Recipients") or re.match(r"(mailer-daemon|postmaster)@", sender):
        return "delay" if re.search(r"\bdelay", subject, re.I) else "bounce"
    # an opt-out counts even inside an automatic message
    if guard.is_opt_out(strip_quoted(text)):
        return "opt_out"
    auto = str(headers.get("Auto-Submitted") or "no").lower()
    if auto != "no" or AUTO.match(subject):
        return "auto"
    return "human"


def handle(headers, text):
    """Act on one matched message. Returns its kind, or an empty string."""
    with core.lock():
        s = mailer.state()
        failed = [a.strip().lower() for a in str(headers.get("X-Failed-Recipients") or "").split(",") if a.strip()]
        domain = match(headers, s)
        if not domain and failed:
            domain = next((k.split("|")[0] for k in s["threads"] if k.split("|", 1)[1].lower() in failed), "")
        if not domain:
            return ""
        kind = classify(headers, text)
        if kind == "delay":
            return kind
        sender = parseaddr(str(headers.get("From") or ""))[1].lower()
        if kind == "bounce":
            known = [k.split("|", 1)[1] for k in s["threads"] if k.startswith(domain + "|")]
            for to in [a for a in known if a.lower() in failed] or (known if len(known) == 1 else []):
                if to.lower() not in s["bounced"]:
                    s["bounced"].append(to.lower())
                guard.suppress(to, "The email bounced")
                stop(domain, to)
            mailer.save_state(s)
            return kind
        reply_id = core.slug(str(headers.get("Message-ID") or f"{sender}-{core.stamp()}"))
        path = folder() / f"{reply_id}.json"
        if path.exists():
            return ""
        core.write_json(path, {
            "id": reply_id, "domain": domain, "from": sender, "kind": kind, "at": core.stamp(),
            "subject": str(headers.get("Subject") or "")[:200], "text": strip_quoted(text)[:4000],
            "message_id": str(headers.get("Message-ID") or ""),
            "status": "open" if kind == "human" else "closed"})
        if kind == "auto":
            return kind                      # out of office doesn't stop the sequence
        if kind == "opt_out":
            guard.suppress(sender, "They asked you to stop")
            # they may answer from another address in the same thread
            ids = f"{headers.get('In-Reply-To') or ''} {headers.get('References') or ''}"
            for key, thread in s["threads"].items():
                if any(ref in ids for ref in thread.get("refs", [])):
                    guard.suppress(key.split("|", 1)[1], "They asked you to stop")
        if domain not in s["replied"]:
            s["replied"].append(domain)
            mailer.save_state(s)
        stop(domain)
        store.reached(domain, "replied")
        if kind == "opt_out":
            store.set_status(domain, "opted out")
        core.log(f"{kind} reply from {domain}: sequence stopped")
        return kind


def stop(domain, to=None):
    for name in ("pending", "scheduled"):
        for f in core.drafts(name).glob("*.json"):
            d = core.read_json(f) or {}
            if d.get("domain") == domain and d.get("step") != "REPLY" and to in (None, d.get("to")):
                f.replace(core.drafts("stopped") / f.name)


def fetch():
    """Check Gmail. Raises if Gmail can't be reached, so follow-ups wait."""
    e = core.env()
    s = mailer.state()
    if not s["threads"]:
        return 0
    since = min(t["first_sent"] for t in s["threads"].values())
    if s.get("replies_checked"):
        since = max(since, s["replies_checked"][:10])
    day = core.dt.date.fromisoformat(since) - core.dt.timedelta(days=2)
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    count, seen = 0, set(s.get("seen", []))
    started = core.stamp()
    with imaplib.IMAP4_SSL("imap.gmail.com", timeout=60) as box:
        box.login(e["GMAIL_ADDRESS"], e["GMAIL_APP_PASSWORD"])
        box.select("INBOX", readonly=True)
        ok, found = box.uid("search", None, f"(SINCE {day.day:02d}-{months[day.month - 1]}-{day.year})")
        if ok != "OK":
            raise ConnectionError("Gmail search failed")
        uids = [u.decode() for u in (found[0] or b"").split() if u.decode() not in seen]
        for i in range(0, len(uids), 200):
            ok, parts = box.uid("fetch", ",".join(uids[i:i + 200]), f"(UID BODY.PEEK[HEADER.FIELDS ({HEADERS})])")
            if ok != "OK":
                raise ConnectionError("Gmail read failed")
            for part in parts:
                if not isinstance(part, tuple):
                    continue
                uid = re.search(rb"UID (\d+)", part[0])
                headers = email.message_from_bytes(part[1], policy=email.policy.default)
                if not uid or not (match(headers, s) or headers.get("X-Failed-Recipients")):
                    continue
                ok, full = box.uid("fetch", uid.group(1).decode(), "(BODY.PEEK[])")
                raw = next((p[1] for p in full or [] if isinstance(p, tuple)), None)
                if ok != "OK" or raw is None:
                    raise ConnectionError("Gmail read failed")
                message = email.message_from_bytes(raw, policy=email.policy.default)
                count += bool(handle(message, body_text(message)))
            seen.update(uids[i:i + 200])
    with core.lock():
        s = mailer.state()
        s["replies_checked"] = started
        s["seen"] = sorted(seen, key=int)[-3000:]
        mailer.save_state(s)
    return count
