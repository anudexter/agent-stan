"""Read listed companies' sites again now and then. Something new is a reason to write now.

No AI and no cost. Only additions are reported, and only on pages read last time too:
a page that failed to load is not news.
"""
import urllib.parse

from . import contacts, core, signals, sitecheck, store

WATCHED = ("new", "drafted", "contacted")


def due(rows, limit):
    before = core.stamp(core.now() - core.dt.timedelta(days=core.settings()["watch_every_days"]))
    waiting = [r for r in rows if r.get("status") in WATCHED and (r.get("watched_at") or "") < before]
    cfg = signals.config()
    return [r["domain"] for r in sorted(waiting, key=lambda r: (r.get("watched_at") or "", -signals.priority(r, cfg)))][:limit]


def path_of(url):
    return urllib.parse.urlsplit(url).path.rstrip("/") or "/"


def differences(old, seen):
    """old: what was saved last time. seen: a fresh sitecheck result."""
    out = []
    if not old:
        return out
    for s in seen["signals"]:
        if path_of(s["source"]) not in old["pages"]:
            continue
        name = signals.CATALOG[s["id"]][0]
        if s["id"] not in old["signals"]:
            out.append({"at": core.stamp(), "what": f"New: {name} ({s['evidence']})", "source": s["source"]})
        elif s["id"] == "WHATSAPP_BUTTON" and s["evidence"] != old["signals"][s["id"]]:
            out.append({"at": core.stamp(), "what": f"WhatsApp button now {s['evidence']}", "source": s["source"]})
    return out


def look(domain, read=None):
    seen = (read or sitecheck.check)(domain)     # slow, so not inside the lock
    with core.lock():
        rows = store.load()
        row = store.find(domain, rows)
        if not row:
            return []
        row["watched_at"] = core.stamp()
        news = []
        if not seen.get("error"):
            news = differences(row.get("site"), seen)
            row["changes"] = ((row.get("changes") or []) + news)[-10:]
            row["signals"] = signals.merge(row.get("signals"), seen["signals"])
            if seen.get("published_emails"):
                row["published_emails"] = seen["published_emails"]
            row["site"] = {"pages": [path_of(p) for p in seen["pages_read"]],
                           "signals": {s["id"]: s["evidence"] for s in seen["signals"]}}
            contacts.fill(row)
        store.save(rows)
    if news:
        core.log(f"{domain}: {len(news)} new on their site")
    return news


def step(batch=2):
    """A few at a time, up to the daily limit. Called every minute."""
    path, today = core.data("work", "watch.json"), core.now().date().isoformat()
    done = core.read_json(path, {}) or {}
    used = done.get("used", 0) if done.get("day") == today else 0
    todo = due(store.load(), min(batch, core.settings()["watch_per_day"] - used))
    for domain in todo:
        look(domain)
    if todo:
        core.write_json(path, {"day": today, "used": used + len(todo)})
    return len(todo)
