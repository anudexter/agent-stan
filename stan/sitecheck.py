"""Read a company's public website for buying signals. No browser, no AI, no cost.

Fetches the homepage and up to five pages it links to, follows robots.txt, and
refuses addresses inside your own network.
"""
import html
import http.client
import ipaddress
import re
import socket
import ssl
import urllib.parse
import urllib.robotparser

from . import core, signals

AGENT = "Mozilla/5.0 (compatible; agent-stan/3.0)"
LIMIT = 2_000_000
PAGES = re.compile(r"contact|about|career|job|faq|help|shipping|cancel|refund|return|book|demo|appointment", re.I)
PLATFORMS = {"Shopify": "cdn.shopify.com", "WooCommerce": "plugins/woocommerce", "Magento": "Magento_",
             "Wix": "wixstatic.com", "Webflow": "website-files.com", "WordPress": "wp-content/"}
TOOLS = {"GoKwik": "gokwik", "Razorpay": "checkout.razorpay.com", "Shopflo": "shopflo", "Snapmint": "snapmint",
         "Interakt": "interakt", "Wati": "wati.io", "Gallabox": "gallabox", "AiSensy": "aisensy",
         "LimeChat": "limechat", "Intercom": "intercom.io", "Zendesk": "zdassets.com", "Tawk.to": "tawk.to",
         "Freshchat": "freshchat", "Haptik": "haptik", "HubSpot": "js.hs-scripts.com", "MoEngage": "moengage",
         "CleverTap": "clevertap", "WebEngage": "webengage", "Calendly": "calendly.com"}
CHAT = {"Interakt", "Wati", "Gallabox", "AiSensy", "LimeChat", "Intercom", "Zendesk", "Tawk.to", "Freshchat", "Haptik"}


class Blocked(Exception):
    pass


def public_ip(host):
    """Look the name up once and return an address only if all of them are public."""
    found = {i[4][0] for i in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)}
    if not found or any(not ipaddress.ip_address(a.split("%")[0]).is_global for a in found):
        raise Blocked(f"{host} is not a public website")
    return sorted(found, key=lambda a: ":" in a)[0]


def get(url, hops=4):
    """Fetch one page, connecting to the exact address that was checked."""
    for _ in range(hops + 1):
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname or u.port not in (None, 80, 443):
            raise Blocked("Only normal web addresses are allowed")
        address = public_ip(u.hostname)
        port = u.port or (443 if u.scheme == "https" else 80)
        sock = socket.create_connection((address, port), timeout=15)
        try:
            if u.scheme == "https":
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=u.hostname)
            conn = http.client.HTTPConnection(u.hostname, port, timeout=15)
            conn.sock = sock
            path = urllib.parse.quote(u.path or "/", safe="/%:@!$&'()*+,;=~-._") + (f"?{u.query}" if u.query else "")
            conn.request("GET", path, headers={"User-Agent": AGENT, "Accept": "text/html,*/*;q=0.5"})
            r = conn.getresponse()
            if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
                url = urllib.parse.urljoin(url, r.getheader("Location"))
                continue
            text = r.read(LIMIT).decode(r.headers.get_content_charset() or "utf-8", "replace")
            return r.status, url, text
        finally:
            sock.close()
    raise Blocked("Too many redirects")


def visible(page):
    page = re.sub(r"(?is)<(script|style|noscript|svg)\b.*?</\1>", " ", page)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", page)))


def read(domain, pages):
    """Turn fetched pages ({url: html}) into signals, contact details and facts."""
    signs, seen = [], core.stamp()

    def add(sid, evidence, url):
        if sid not in {s["id"] for s in signs}:
            signs.append({"id": sid, "present": True, "evidence": evidence[:160], "source": url, "seen": seen})

    emails, phones, hours, platform, tools = {}, {}, [], "", []
    own_tools = signals.config()["incumbent_tools"]
    for url, page in pages.items():
        low, text = page.lower(), visible(page)
        platform = platform or next((n for n, mark in PLATFORMS.items() if mark.lower() in low), "")
        for name, mark in TOOLS.items():
            if mark in low and name not in tools:
                tools.append(name)
                if name in CHAT:
                    add("CHAT_WIDGET", name, url)
                if name == "Calendly":
                    add("ONLINE_BOOKING", "Calendly", url)
        for name in own_tools:
            if name.lower() in low:
                add("INCUMBENT", name, url)
        if "connect.facebook.net" in low and ("fbq(" in low or "fbevents" in low):
            add("META_PIXEL", "pixel code on the page", url)
        if re.search(r"\bAW-\d{6,}", page) or "googleadservices.com" in low:
            add("GOOGLE_ADS_TAG", "Google Ads code on the page", url)
        wa = re.search(r"(?:wa\.me|api\.whatsapp\.com/send)[^\"'\s<>]*", page)
        if wa:
            prefilled = re.search(r"[?&]text=([^&\"']+)", html.unescape(wa.group(0)))
            add("WHATSAPP_BUTTON", f"opens with “{urllib.parse.unquote_plus(prefilled.group(1))}”"
                if prefilled else "link on the page", url)
        for form in re.findall(r"(?is)<form\b.*?</form>", page):
            if re.search(r"type=[\"']?(tel|email)|name=[\"'][^\"']*(phone|mobile)", form, re.I) and \
                    not re.search(r"newsletter|subscribe|password", form, re.I):
                add("LEAD_FORM", "form asks for a phone or email", url)
        if re.search(r"\b(cash on delivery|COD (?:available|charges?|fee|orders?))\b", text, re.I):
            add("CASH_ON_DELIVERY", _around(text, r"cash on delivery|COD (?:available|charges?|fee|orders?)"), url)
        if re.search(r"career|job", url, re.I):
            role = re.search(r"\b(?:tele[- ]?(?:sales|caller)|inside sales|business development (?:executive|associate)|"
                             r"customer (?:support|care) (?:executive|associate)|counsell?or|sales executive)\b", text, re.I)
            if role:
                add("HIRING_SALES", role.group(0), url)
        clock = r"\b\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm)\s*(?:-|–|to|till)\s*\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm)\b"
        if re.search(clock, text, re.I) and len(hours) < 3:
            hours.append({"fact": _around(text, clock), "source": url})
        for m in re.findall(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", html.unescape(low)):
            if core.norm_domain(m) == domain and not re.search(r"\.(png|jpe?g|gif|webp|svg)$", m):
                emails.setdefault(m, url)
        for m in re.findall(r"href=[\"']tel:([+\d\s()-]{8,20})", page, re.I):
            phones.setdefault(re.sub(r"[^\d+]", "", m), url)
    if platform in ("Shopify", "WooCommerce", "Magento"):
        add("ECOMMERCE", platform, next(iter(pages), ""))
    return {"domain": domain, "platform": platform, "tools_detected": ", ".join(tools), "signals": signs,
            "published_emails": [{"email": k, "source": v} for k, v in emails.items()][:10],
            "published_phones": [{"phone": k, "source": v} for k, v in phones.items()][:5],
            "opening_hours": hours, "pages_read": list(pages)}


def _around(text, pattern):
    m = re.search(pattern, text, re.I)
    return text[max(0, m.start() - 50):m.end() + 60].strip() if m else ""


def check(domain):
    domain = core.norm_domain(domain)
    pages, notes = {}, []
    try:
        robots = urllib.robotparser.RobotFileParser()
        status, _, text = get(f"https://{domain}/robots.txt")
        robots.parse(text.splitlines() if status == 200 else [])
        if not robots.can_fetch(AGENT, f"https://{domain}/"):
            return {"domain": domain, "error": "robots.txt asks not to be read", "signals": []}
        status, home, text = get(f"https://{domain}/")
        if status != 200:
            return {"domain": domain, "error": f"the site answered {status}", "signals": []}
        if len(text) < 5000 and re.search(r"just a moment|captcha|checking your browser", text, re.I):
            return {"domain": domain, "error": "the site is behind a bot check", "signals": []}
    except (OSError, Blocked, ValueError, http.client.HTTPException) as error:
        return {"domain": domain, "error": f"could not read the site: {error}", "signals": []}
    pages[home] = text
    host = core.norm_domain(home)
    links = []
    for href in re.findall(r"<a\b[^>]*href=[\"']([^\"'#]+)", text, re.I):
        url = urllib.parse.urljoin(home, html.unescape(href)).split("#")[0]
        if core.norm_domain(url) == host and url.startswith("http") and PAGES.search(urllib.parse.urlsplit(url).path) \
                and url not in links and robots.can_fetch(AGENT, url):
            links.append(url)
    for url in links[:5]:
        try:
            status, final, text = get(url)
            if status == 200 and core.norm_domain(final) == host:
                pages[final] = text
        except (OSError, Blocked, ValueError, http.client.HTTPException) as error:
            notes.append(f"{url}: {type(error).__name__}")
    return {**read(domain, pages), "notes": notes}
