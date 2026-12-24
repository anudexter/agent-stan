"""Is everything ready to send? Checks settings and your sending domain's DNS."""
import json
import re
import shutil
import urllib.parse
import urllib.request

from . import core, guard, mailer


def dns(name, kind):
    """Look up public DNS over HTTPS. Returns a list, or None if it can't be checked."""
    url = "https://dns.google/resolve?" + urllib.parse.urlencode({"name": name, "type": kind})
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            answer = json.load(r)
    except Exception:
        return None
    if answer.get("Status") not in (0, 3):   # 0 found, 3 no such name; anything else is a failed lookup
        return None
    return [a["data"].replace('" "', "").strip('"') for a in answer.get("Answer", [])]


def can_receive(address):
    """Does this domain accept email? True, False, or None if it can't be checked."""
    domain = core.norm_domain(address)
    path = core.data("work", "mail_domains.json")
    known = core.read_json(path, {}) or {}
    today = core.now().date()
    if domain in known and (today - core.dt.date.fromisoformat(known[domain]["at"])).days < 30:
        return known[domain]["ok"]
    mx = dns(domain, "MX")
    if mx is None:
        return None
    hosts = [m.split()[-1].strip(".") for m in mx if m.split()]
    if mx:
        ok = any(hosts)                      # a lone "." means the domain refuses email
    else:
        found = dns(domain, "A")
        if found is None:
            return None
        ok = bool(found)
    with core.lock():
        known = core.read_json(path, {}) or {}
        known[domain] = {"ok": ok, "at": today.isoformat()}
        core.write_json(path, known)
    return ok


def report(online=True):
    """List of (status, title, what to do). Status is ok, warn, bad or info."""
    out, e, cfg, s = [], core.env(), core.settings(), mailer.state()
    user = e.get("GMAIL_ADDRESS", "")
    out.append(("ok", "Gmail is set up", user) if user and e.get("GMAIL_APP_PASSWORD") else
               ("bad", "Gmail isn't set up", "Add GMAIL_ADDRESS and GMAIL_APP_PASSWORD to .env"))
    for name, title in (("icp.md", "Customer profile"), ("sender.md", "Signature")):
        path = core.ROOT / "config" / name
        text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
        ready = bool(text) and not re.search(r"\{[^}\n]+\}", text)
        out.append(("ok", f"{title} is filled in", "") if ready else
                   ("bad", f"{title} isn't finished", f"Fill in the {{blanks}} in config/{name}"))
    if not cfg["opt_out_line"].strip():
        out.append(("bad", "No opt-out line", "Set opt_out_line in config/settings.json"))
    if not cfg["postal_address"].strip():
        out.append(("warn", "No postal address under your emails",
                    "Some countries require one. Set postal_address in config/settings.json"))
    domain = user.split("@")[-1].lower() if user else ""
    if domain in guard.FREE_MAIL:
        out.append(("warn", "You send from a personal mailbox",
                    "Use a separate business domain for cold email, to protect your own address"))
    elif domain and online:
        spf, dmarc = dns(domain, "TXT"), dns(f"_dmarc.{domain}", "TXT")
        for found, mark, label in ((spf, "v=spf1", "SPF"), (dmarc, "v=dmarc1", "DMARC")):
            if found is None:
                out.append(("info", f"{label} could not be checked", "Try again when you're online"))
            elif any(mark in x.lower() for x in found):
                out.append(("ok", f"{label} is set for {domain}", ""))
            else:
                out.append(("bad", f"{label} is missing for {domain}", "Add it in your domain's DNS settings"))
    rate, total = mailer.bounce_rate(s)
    if total:
        out.append(("ok" if rate <= cfg["max_bounce_rate"] else "bad", f"Bounces: {rate:.0%} of the last {total}", ""))
    if s["paused"]:
        out.append(("warn", "Sending is paused", s["paused"]))
    out.append(("info", f"Today's email limit is {mailer.cap_today(s)}", f"{mailer.sent_today(s)} sent today"))
    if not shutil.which("claude"):
        out.append(("bad", "Claude Code wasn't found", "Run setup.ps1"))
    return out
