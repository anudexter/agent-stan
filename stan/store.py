"""The prospect list: merging John's finds, queueing work for Ryan, exports."""
import csv
import json
import shutil
import urllib.request
from collections import Counter

from . import contacts, core, guard, signals

FIELDS = ("company", "website", "vertical", "city", "scale_signals", "meta_ads_live", "platform",
          "tools_detected", "fit_score", "why_fit")


def load():
    return core.read_json(core.data("prospects.json"), []) or []


def save(rows):
    core.write_json(core.data("prospects.json"), rows)
    export(core.data("prospects.csv"), rows)
    core.write_json(core.data("work", "sheet_waiting.json"), core.stamp())


def sync_sheet():
    """Update the Google Sheet if anything changed. Never called while holding the lock."""
    waiting = core.data("work", "sheet_waiting.json")
    if waiting.exists():
        waiting.unlink()
        if not push_sheet(load()):
            core.write_json(waiting, core.stamp())


def find(domain, rows=None):
    return next((r for r in (rows if rows is not None else load()) if r["domain"] == domain), None)


def set_status(domain, status, only_from=None):
    with core.lock():
        rows = load()
        row = find(domain, rows)
        if row and row.get("status") != status and (only_from is None or row.get("status") in only_from):
            row["status"], row["updated_at"] = status, core.stamp()
            save(rows)


STAGES = ("replied", "meeting", "won")        # in order; "lost" can happen at any point


def reached(domain, stage):
    """Record how far a company got. A later reply never moves it backwards."""
    with core.lock():
        rows = load()
        row = find(domain, rows)
        if not row:
            return
        before = row.setdefault("reached", {})
        if stage in STAGES:
            for s in STAGES[:STAGES.index(stage) + 1]:
                before.setdefault(s, core.stamp())
        done = max((STAGES.index(s) for s in before if s in STAGES), default=-1)
        row["status"] = "lost" if stage == "lost" else STAGES[done]
        row["updated_at"] = core.stamp()
        save(rows)


def edit_contact(domain, name, title="", email="", linkedin="", phone=""):
    """You added or corrected a person. A new email address sends the company back to Ryan."""
    with core.lock():
        rows = load()
        row = find(domain, rows)
        if not row or not name.strip():
            return False
        people = row.setdefault("contacts", [])
        person = next((c for c in people if (c.get("name") or "").lower() == name.strip().lower()), None)
        if person is None:
            person = {"name": name.strip(), "source": "you"}
            people.append(person)
        fresh = email.strip() and email.strip().lower() != (person.get("email") or "").lower()
        if email.strip():
            person["email_status"] = "confirmed"
        person.update({k: v.strip() for k, v in (("title", title), ("email", email), ("linkedin", linkedin), ("phone", phone)) if v.strip()})
        if fresh and row.get("status") in ("new", "drafted", "contacted"):
            row["only"] = [*(row.get("only") or []), f"Email drafts for {person['name']}"]
            row["status"] = "new"
        contacts.fill(row)
        row["updated_at"] = core.stamp()
        save(rows)
    return True


def add_person(row, new):
    """Add someone, or fill in what's new. A guess never replaces an address that is known."""
    people = row.setdefault("contacts", [])
    old = next((c for c in people if (c.get("name") or "").lower() == (new.get("name") or "").lower()), None)
    if old is None:
        people.append(new)
        return
    better = {k: v for k, v in new.items() if v not in (None, "")}
    if old.get("email") and old.get("email_status") in contacts.TRUSTED and better.get("email_status") not in contacts.TRUSTED:
        better.pop("email", None)
        better.pop("email_status", None)
    old.update(better)


def _merge(old, new):
    for c in new["contacts"]:
        add_person(old, c)
    for k in FIELDS:
        if new.get(k) not in (None, ""):
            old[k] = new[k]
    for k in ("sources", "hooks"):
        old[k] = list(dict.fromkeys((old.get(k) or []) + (new.get(k) or [])))
    old["signals"] = signals.merge(old.get("signals"), new.get("signals"))
    known = {e["email"]: e for e in (old.get("published_emails") or []) + (new.get("published_emails") or [])
             if isinstance(e, dict) and e.get("email")}
    old["published_emails"] = list(known.values())


def ingest():
    """Merge John's files into the list. Bad files are set aside, never dropped."""
    inbox = core.data("inbox")
    done, bad = inbox / "processed", inbox / "invalid"
    for p in (done, bad):
        p.mkdir(parents=True, exist_ok=True)
    added = 0
    with core.lock():
        rows = load()
        files = sorted(inbox.glob("*.json"))
        for f in files:
            try:
                p = json.loads(f.read_text(encoding="utf-8-sig"))
                domain = core.norm_domain(p.get("domain") or p.get("website"))
                if not p.get("company") or "." not in domain:
                    raise ValueError("company or domain is missing")
                p["contacts"] = [c for c in p.get("contacts") or [] if isinstance(c, dict) and c.get("name")]
            except (ValueError, AttributeError) as error:
                core.log(f"set aside {f.name}: {error}")
                shutil.move(str(f), str(bad / f.name))
                continue
            p["domain"] = domain
            old = find(domain, rows)
            if old:
                _merge(old, p)
                contacts.fill(old)
                old["updated_at"] = core.stamp()
            else:
                p.update(status="new", found_at=core.stamp(), updated_at=core.stamp(),
                         hooks=p.get("hooks") or [], signals=signals.merge([], p.get("signals")))
                contacts.fill(p)
                rows.append(p)
                added += 1
            shutil.move(str(f), str(done / f.name))
        if files:
            save(rows)
    return added


def prep_john():
    work = core.data("work")
    work.mkdir(parents=True, exist_ok=True)
    known = sorted({r["domain"] for r in load()} | set(guard.blocked_domains()))
    (work / "known_domains.txt").write_text("\n".join(known) + "\n", encoding="utf-8")
    cfg = signals.config()
    lines = ["# Signals to look for (generated from config/signals.json)", ""]
    for sid, (label, why) in signals.CATALOG.items():
        weight = cfg["weights"].get(sid, 0)
        rule = "REQUIRED" if sid in cfg["must_have"] else "EXCLUDE if found" if sid in cfg["exclude"] \
            else f"weight {weight}" if weight else ""
        if rule:
            lines.append(f"- {sid}: {label}. {why}. ({rule})")
    if cfg["incumbent_tools"]:
        lines.append(f"\nTools that count as INCUMBENT: {', '.join(cfg['incumbent_tools'])}")
    (work / "signals.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if not (work / "john_focus.txt").exists():
        (work / "john_focus.txt").write_text("", encoding="utf-8")


def prep_ryan(size=None):
    """Pick the best new prospects, plus every reply that still needs an answer."""
    from . import learn, replies, review
    size = core.settings()["ryan_queue_size"] if size is None else size
    with core.lock():
        rows = load()
        cfg = signals.config()
        fresh = [r for r in rows if r.get("status") == "new" and not guard.domain_blocked(r["domain"])
                 and signals.priority(r, cfg) >= 0]
        fresh.sort(key=lambda r: -signals.priority(r, cfg))
        queue = fresh[:size]
        for r in queue:
            r["status"], r["updated_at"] = "queued", core.stamp()
        if queue:
            save(rows)
        out = [{**r, "score": signals.score(r, cfg), "changes": signals.recent_changes(r)} for r in queue]
        core.write_json(core.data("work", "ryan_queue.json"), out)
        waiting = replies.needing_draft()
        core.write_json(core.data("work", "reply_queue.json"), waiting)
        redo = review.to_rework()
        core.write_json(core.data("work", "rework_queue.json"), redo)
        learn.write_feedback()
    return len(queue) + len(waiting) + len(redo)


def mark_drafted():
    with core.lock():
        drafted, emailed = set(), set()
        for folder in ("pending", "scheduled", "sent"):
            for f in core.drafts(folder).glob("*.json"):
                try:
                    d = core.read_json(f)
                    drafted.add(d.get("domain"))
                    if d.get("step") == "E1":
                        emailed.add((d.get("domain"), (d.get("contact_name") or "").lower()))
                except (ValueError, AttributeError):
                    core.log(f"unreadable draft {f.name}")
        rows, changed = load(), False
        for r in rows:
            if r.get("status") == "queued":
                # work you asked for by name is only done when that person has a draft
                r["only"] = [o for o in r.get("only") or []
                             if (r["domain"], o.removeprefix("Email drafts for ").lower()) not in emailed]
                r["status"] = "drafted" if r["domain"] in drafted and not r["only"] else "new"
                r["updated_at"], changed = core.stamp(), True
        if changed:
            save(rows)


def _cell(value):
    """Text starting with = + - @ would run as a formula in a spreadsheet."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def export(path, rows=None):
    rows = load() if rows is None else rows
    cfg = signals.config()
    cols = ["status", "priority", "fit_score", "signal_score", "company", "domain", "vertical", "city",
            "meta_ads_live", "platform", "tools_detected", "scale_signals", "why_fit", "contact_name",
            "contact_title", "linkedin", "email", "email_status", "phone", "signals", "hooks",
            "found_at", "updated_at"]
    try:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(cols)
            for r in rows:
                s = signals.score(r, cfg)
                extra = {"priority": signals.priority(r, cfg), "signal_score": s["score"],
                         "signals": " | ".join(s["reasons"]) or s["blocked"],
                         "hooks": " | ".join(r.get("hooks") or [])}
                for c in r.get("contacts") or [{}]:
                    if c.get("email") and guard.suppressed(c["email"]):
                        continue
                    person = {"contact_name": c.get("name"), "contact_title": c.get("title"),
                              "linkedin": c.get("linkedin"), "email": c.get("email"),
                              "email_status": c.get("email_status"), "phone": c.get("phone")}
                    merged = {**r, **extra, **person}
                    w.writerow([_cell(merged.get(k)) for k in cols])
    except PermissionError:
        print("prospects.csv is open in another program, so it was not updated this time")


def push_sheet(rows):
    e = core.env()
    url, token = e.get("GSHEET_WEBHOOK"), e.get("GSHEET_TOKEN")
    if not url or not token:
        return True
    prospects = [dict(domain=r["domain"], company=r.get("company", ""), vertical=r.get("vertical", ""),
                      status=r.get("status", ""), fit=r.get("fit_score", ""),
                      ads="" if r.get("meta_ads_live") is None else r["meta_ads_live"],
                      scale=r.get("scale_signals", ""), why=r.get("why_fit", ""),
                      hooks=" | ".join(r.get("hooks") or []), platform=r.get("platform", ""),
                      tools=r.get("tools_detected", ""), website=r.get("website", ""),
                      found=r.get("found_at", ""), updated=r.get("updated_at", "")) for r in rows]
    contacts = [dict(domain=r["domain"], company=r.get("company", ""),
                     **{k: c.get(k, "") for k in ("name", "title", "linkedin", "email", "email_status",
                                                  "phone", "note", "source")})
                for r in rows for c in r.get("contacts") or []]
    body = json.dumps({"token": token, "prospects": prospects, "contacts": contacts}).encode()
    try:
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            answer = json.loads(r.read() or b"{}")
        if not answer.get("ok"):
            core.log(f"google sheet refused the update: {str(answer.get('error'))[:200]}")
        return bool(answer.get("ok"))
    except Exception as error:
        core.log(f"google sheet update failed: {type(error).__name__}")
        return False


def counts():
    return Counter(r.get("status", "new") for r in load())
