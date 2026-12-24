"""Work out how a company writes its email addresses, from ones it has published.

If asha.rao@brand.com is on their site and Asha Rao is a known person, Vikram Shah is
probably vikram.shah@brand.com. It stays a guess: nothing is sent until you confirm it.
"""
import re

SHAPES = {
    "first.last": lambda f, l: f"{f}.{l}",
    "firstlast": lambda f, l: f"{f}{l}",
    "first_last": lambda f, l: f"{f}_{l}",
    "flast": lambda f, l: f"{f[0]}{l}",
    "f.last": lambda f, l: f"{f[0]}.{l}",
    "firstl": lambda f, l: f"{f}{l[0]}",
    "first": lambda f, l: f,
}
TRUSTED = {"published", "verified", "confirmed"}


def split(name):
    words = re.sub(r"\(.*?\)", " ", (name or "").lower())
    words = [w for w in re.findall(r"[a-z]+", words) if w not in ("dr", "mr", "mrs", "ms", "prof", "adv", "ca")]
    return (words[0], words[-1]) if len(words) > 1 and len(words[0]) > 1 and len(words[-1]) > 1 else None


def shape(row):
    """Return (pattern, the published address that shows it), or None."""
    found = {}
    published = {e["email"].lower() for e in row.get("published_emails") or [] if e.get("email")}
    published |= {c["email"].lower() for c in row.get("contacts") or []
                  if c.get("email") and c.get("email_status") in TRUSTED}
    for address in published:
        box, _, host = address.partition("@")
        if host != row["domain"]:
            continue
        for c in row.get("contacts") or []:
            name = split(c.get("name"))
            for label, make in SHAPES.items():
                if name and make(*name) == box:
                    found[label] = address
    return next(iter(found.items())) if len(found) == 1 else None    # two patterns: don't guess


def fill(row):
    """Add guesses for people without an address. Never replaces a real one."""
    pattern = shape(row)
    if not pattern:
        return 0
    label, proof = pattern
    added = 0
    for c in row.get("contacts") or []:
        name = split(c.get("name"))
        if name and not c.get("email") and "left" not in (c.get("note") or "").lower():
            c.update(email=f"{SHAPES[label](*name)}@{row['domain']}", email_status="pattern-guess",
                     email_note=f"Same pattern as {proof}")
            added += 1
    return added
