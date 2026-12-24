"""Who must never be contacted, and how opt-outs are recognised."""
import re

from . import core

FREE_MAIL = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com",
             "live.com", "icloud.com", "proton.me", "protonmail.com", "rediffmail.com", "aol.com"}


def _address(value):
    m = re.search(r"[^\s<>\"',;:]+@[^\s<>\"',;:]+", value or "")
    if not m:
        return ""
    name, _, host = m.group(0).lower().rpartition("@")
    return f"{name.split('+')[0]}@{host.strip('.')}"


def _list():
    """config/do_not_contact.txt: one address or domain per line."""
    path = core.ROOT / "config" / "do_not_contact.txt"
    emails, domains = set(), set()
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.split("#")[0].strip()
            if not line:
                continue
            if _address(line):
                emails.add(_address(line))
            elif "." in core.norm_domain(line):
                domains.add(core.norm_domain(line))
    return emails, domains


def blocked_domains():
    return sorted(_list()[1])


def domain_blocked(domain):
    domain = core.norm_domain(domain)
    return any(domain == d or domain.endswith("." + d) for d in _list()[1])


def _opted_out():
    return core.read_json(core.data("work", "opted_out.json"), {}) or {}


def suppress(email, reason):
    """Permanent: nothing in the app ever removes an entry from this list."""
    with core.lock():
        people = _opted_out()
        people.setdefault(_address(email), {"reason": reason, "at": core.stamp()})
        core.write_json(core.data("work", "opted_out.json"), people)


def suppressed(email):
    """Return the reason this address must not be contacted, or an empty string."""
    address = _address(email)
    if not address:
        return ""
    if address in _opted_out():
        return _opted_out()[address]["reason"]
    if address in _list()[0] or domain_blocked(address.split("@")[1]):
        return "On your do-not-contact list"
    return ""


# Whole-message answers that mean stop, once greetings and punctuation are gone.
_BARE = re.compile(r"^(please )?(stop|unsubscribe|remove me|opt out|no thanks?|no thank you|not interested|"
                   r"not relevant|band karo|mat bhejo|nahi chahiye)( please| thanks?| thank you)?$")
_CLEAR = [re.compile(p) for p in (
    r"\bunsubscribe( me)?\b(?! link| button| rate)",
    r"\b(take|remove|delete) (me|us|my (email|address|name)|this (email|address))( off| from)?\b",
    r"\b(stop|quit) (emailing|e-mailing|mailing|contacting|messaging|writing( to)?|spamming) (me|us)\b",
    r"\b(do not|don'?t|dont|never) (email|e-mail|mail|contact|message|write( to)?) (me|us)\b(?! (before|until|till))",
    r"\bno (more|further) (emails?|mails?|messages?|follow[- ]?ups?)\b",
    r"\b(not relevant|not interested)\b.{0,60}\b(stop|remove|don'?t|do not|no further)\b",
    r"\b(email|mail|message) mat (karo|bhejo|kijiye|bhejiye)\b",
)]
_HINDI = re.compile(r"(मेल|ईमेल|संदेश|मैसेज) (मत|न|ना) (भेज|कर)|संपर्क (मत|न|ना) कर|(मेल|ईमेल) (भेजना )?बंद कर")


def is_opt_out(text):
    """True only for a clear request to stop. Anything unclear goes to a person."""
    clean = re.sub(r"[’`]", "'", (text or "").lower())
    if _HINDI.search(clean):
        return True
    flat = re.sub(r"\s+", " ", clean)
    if any(p.search(flat) for p in _CLEAR):
        return True
    first = [re.sub(r"[^a-z' ]", "", line).strip() for line in clean.splitlines()]
    first = [x for x in first if x and not re.match(r"^(hi|hello|dear|hey)\b.{0,25}$", x)]
    return bool(first and _BARE.match(first[0]))
