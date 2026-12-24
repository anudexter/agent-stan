"""Bring in a CSV of leads you already have. Works with the usual CRM column names."""
import csv
import io
import re
from pathlib import Path

from . import contacts, core, guard, store

COLUMNS = {
    "company": ("company", "company name", "account", "account name", "organization", "organisation", "brand"),
    "domain": ("domain", "website", "company website", "url", "company domain", "site"),
    "name": ("name", "full name", "contact", "contact name"),
    "first": ("first name", "firstname", "first"),
    "last": ("last name", "lastname", "last", "surname"),
    "title": ("title", "job title", "designation", "role", "position"),
    "email": ("email", "email address", "work email", "e mail"),
    "email_status": ("email status", "email verification"),
    "phone": ("phone", "mobile", "phone number", "mobile number", "whatsapp"),
    "linkedin": ("linkedin", "linkedin url", "person linkedin url", "linkedin profile"),
    "vertical": ("industry", "vertical", "category"),
    "city": ("city", "location"),
}


def _read(path):
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    first = text.split("\n", 1)[0]
    return csv.DictReader(io.StringIO(text, newline=""), delimiter=max(",;\t", key=first.count))


def load_file(path):
    """Returns {'added': n, 'updated': n, 'skipped': [reasons]}."""
    result = {"added": 0, "updated": 0, "skipped": []}
    reader = _read(path)
    heads = {re.sub(r"[^a-z]+", " ", h.lower()).strip(): h for h in reader.fieldnames or [] if h}
    where = {k: next((heads[n] for n in names if n in heads), None) for k, names in COLUMNS.items()}
    if not where["domain"] and not where["email"]:
        raise ValueError("The file needs a website or an email column")
    touched = set()
    with core.lock():
        rows = store.load()
        for number, line in enumerate(reader, 2):
            v = {k: (line.get(h) or "").strip() if h else "" for k, h in where.items()}
            domain = core.norm_domain(v["domain"])
            if not domain and "@" in v["email"] and v["email"].split("@")[1].lower() not in guard.FREE_MAIL:
                domain = core.norm_domain(v["email"])
            if "." not in domain:
                result["skipped"].append(f"line {number}: no company website")
                continue
            if guard.domain_blocked(domain) or (v["email"] and guard.suppressed(v["email"])):
                result["skipped"].append(f"line {number}: on your do-not-contact list or opted out")
                continue
            row = store.find(domain, rows)
            if row is None:
                row = {"company": v["company"] or domain, "domain": domain, "website": f"https://{domain}", "status": "new",
                       "fit_score": "", "why_fit": "", "hooks": [], "signals": [], "contacts": [], "sources": ["your import"],
                       "found_at": core.stamp()}
                rows.append(row)
                touched.add(domain)
                result["added"] += 1
            elif domain not in touched:
                touched.add(domain)
                result["updated"] += 1
            name = v["name"] or f"{v['first']} {v['last']}".strip()
            if name:
                good = v["email_status"].lower() in ("verified", "valid", "published", "confirmed")
                store.add_person(row, {"name": name, "title": v["title"], "email": v["email"].lower(), "phone": v["phone"],
                                       "email_status": "verified" if good else "imported" if v["email"] else "",
                                       "linkedin": v["linkedin"], "source": "your import"})
            for k in ("vertical", "city"):
                row[k] = row.get(k) or v[k]
            contacts.fill(row)
            row["updated_at"] = core.stamp()
        store.save(rows)
    return result
