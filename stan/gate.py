"""Checks every message must pass before it can go out. No AI involved.

errors   block sending, even after you approve
warnings are shown beside the draft for you to judge
"""
import re

from . import core, guard, review

MAX_WORDS = {"E1": 150, "E2": 100, "E3": 80, "E4": 90, "REPLY": 220}
GOOD_EMAIL = {"published", "verified", "confirmed", "imported"}
STEPS = {"E1", "E2", "E3", "E4", "REPLY"}

ADDRESS = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[a-zA-Z]{2,}")
BANNED = ["hope you're doing well", "hope you are doing well", "hope this finds you", "hope this email finds",
          "quick question", "touching base", "circle back", "game-changer", "game changer", "revolutionary",
          "cutting-edge", "synergy", "act now", "100% guaranteed", "risk-free", "as an ai"]
PLACEHOLDER = re.compile(r"\{\{?[^{}\n]{1,60}\}\}?|\[(?:your |first |last |company|name|brand|title|insert)[^\]\n]{0,40}\]"
                         r"|<(?:name|company|first ?name|title)>|\b(?:lorem ipsum|TODO|TBD|XXX)\b", re.I)
URL = re.compile(r"(?:https?://|www\.)[^\s<>()\"']+", re.I)
BARE = re.compile(r"(?<![@\w.-])((?:[a-z0-9-]+\.)+(?:com|in|co|io|ai|org|net|app|dev|me|ly|shop|store|biz|info|xyz|link))\b(?:/\S*)?", re.I)
MONEY = re.compile(r"\b(?:wire transfer|gift cards?|bank account (?:number|details)|routing number|iban|ifsc|"
                   r"crypto(?:currency)? wallet|bitcoin|upi id)\b", re.I)
NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
SMALL_TALK = re.compile(r"\b\d+(?:\s*(?:-|–|to)\s*\d+)?[\s-]*(?:minutes?|mins?)\b", re.I)


def _digits(text):
    return {n.replace(",", "").rstrip(".") for n in NUMBER.findall(text or "")}


def _allowed(host, d, cfg, sender):
    own = {core.norm_domain(d.get("domain")), core.norm_domain(sender)}
    own |= {core.norm_domain(x) for x in cfg["allowed_link_domains"]}
    own = {x for x in own if x and x not in guard.FREE_MAIL}
    return any(host == o or host.endswith("." + o) for o in own)


def _known_text():
    """Numbers in your own product description don't need a source."""
    out = ""
    for name in ("icp.md", "sender.md"):
        path = core.ROOT / "config" / name
        if path.exists():
            out += path.read_text(encoding="utf-8-sig") + "\n"
    return out


def check(d, prospect=None):
    errors, warnings = [], []
    cfg = core.settings()
    channel, step = d.get("channel"), d.get("step", "")
    body, subject = (d.get("body") or "").strip(), (d.get("subject") or "").strip()
    text = f"{subject}\n{body}"
    facts = [str(x) for x in d.get("facts_used") or []]

    if channel not in ("email", "linkedin", "whatsapp"):
        return [f"Unknown channel: {channel}"], []
    if not body:
        errors.append("The message is empty")
    if PLACEHOLDER.search(text):
        errors.append(f"Unfilled placeholder: {PLACEHOLDER.search(text).group(0)}")
    if MONEY.search(text):
        errors.append(f"Mentions payment details: {MONEY.search(text).group(0)}")
    for phrase in BANNED:
        if phrase in text.lower().replace("’", "'"):
            errors.append(f"Banned phrase: “{phrase}”")
    sender = core.env().get("GMAIL_ADDRESS", "")
    hosts = {core.norm_domain(u) for u in URL.findall(text)} | {core.norm_domain(m) for m in BARE.findall(text)}
    if step == "REPLY" and cfg["booking_link"]:
        hosts.discard(core.norm_domain(cfg["booking_link"]))
    for host in sorted(h for h in hosts if h and not _allowed(h, d, cfg, sender)):
        errors.append(f"Link to a site that isn't yours or theirs: {host}")
    if guard.domain_blocked(d.get("domain")):
        errors.append("This company is on your do-not-contact list")

    words = len(re.findall(r"\S+", body))
    if channel == "email":
        to = (d.get("to") or "").strip()
        if step not in STEPS:
            errors.append(f"Unknown step: {step}")
        if not ADDRESS.fullmatch(to):
            errors.append("The email address isn't valid")
        elif guard.suppressed(to):
            errors.append(f"Never contact: {guard.suppressed(to)}")
        if step != "REPLY":
            if d.get("email_status") not in GOOD_EMAIL:
                errors.append("The email address is a guess. Confirm it first")
            known = {(c.get("email") or "").lower() for c in (prospect or {}).get("contacts") or []}
            if d.get("email_status") == "imported":
                warnings.append("This address came from your file and hasn't been verified")
            if to and to.lower() not in known:
                warnings.append("This address isn't in John's contact list")
        if step == "E1" and not subject:
            errors.append("The first email needs a subject")
        if re.match(r"\s*(re|fwd?)\s*:", subject, re.I) and step == "E1":
            errors.append("A first email can't pretend to be a reply")
        if "\n" in (d.get("subject") or "") or "\r" in (d.get("subject") or "") + to:
            errors.append("Line break in the subject or address")
        if words > MAX_WORDS.get(step, 150):
            errors.append(f"Too long: {words} words, the limit for {step} is {MAX_WORDS.get(step, 150)}")
        if step == "E1" and not facts:
            errors.append("No fact is listed for this first email")
        if len(subject.split()) > 9:
            warnings.append("Long subject line")
    elif channel == "linkedin":
        if len(body) > 300:
            errors.append(f"Too long for a LinkedIn note: {len(body)} characters, the limit is 300")
    elif channel == "whatsapp":
        digits = re.sub(r"\D", "", d.get("to") or "")
        if not 10 <= len(digits) <= 15:
            errors.append("The phone number isn't valid")
        if words > 80:
            errors.append(f"Too long for WhatsApp: {words} words, the limit is 80")

    for claim in review.false_claims(d):
        errors.append(f"Stan checked this and it's wrong: {claim}")
    if channel == "email" and step == "E1" and 100 < words <= MAX_WORDS["E1"]:
        warnings.append(f"{words} words. Shorter first emails tend to get more answers")
    about_us = len(re.findall(r"\b(?:i|we|our|my|us|me)\b", body, re.I))
    about_them = len(re.findall(r"\b(?:you|your|yours)\b", body, re.I))
    if step in ("E1", "E2") and about_us > 3 and about_us > about_them:
        warnings.append("Talks more about you than about them")
    if facts and not any(URL.search(f) for f in facts):
        warnings.append("None of the facts has a source link")
    if step != "REPLY":
        known = _digits(" ".join(facts) + " " + _known_text())
        unknown = sorted(_digits(SMALL_TALK.sub(" ", text)) - known)
        if unknown:
            warnings.append("Check these numbers, no listed fact has them: " + ", ".join(unknown[:6]))
    if "!" in text:
        warnings.append("Has an exclamation mark")
    return errors, warnings


def similar(d, others):
    """Another company was sent almost the same words: it isn't personal, and it looks like spam."""
    def pieces(x):
        words = re.findall(r"\w+", (x.get("body") or "").lower())
        return {tuple(words[i:i + 4]) for i in range(len(words) - 3)}
    mine = pieces(d)
    for o in others:
        if o.get("domain") != d.get("domain") and o.get("step") == d.get("step") and o.get("channel") == d.get("channel"):
            theirs = pieces(o)
            if mine and theirs and len(mine & theirs) / min(len(mine), len(theirs)) > 0.6:
                return o.get("company") or o["domain"]
    return ""
