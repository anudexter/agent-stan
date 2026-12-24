"""Count a brand's live ads in Meta Ad Library with a real browser (needs Playwright).

Meta often blocks automated visits. After two failures in a row the check rests for six
hours, so an agent doesn't spend its whole run waiting. A failed check never means "no ads".
"""
import re
import urllib.parse

from . import core

NOTE = "Keyword search: may include other advertisers with a similar name"


def read(text):
    """Pull the numbers out of the page text."""
    m = re.search(r"~?\s*([\d.,]+)\s*([KM])?\s+results?\b", text or "", re.I)
    count = None
    if m:
        number = m.group(1).strip(".,")
        scale = {"K": 1000, "M": 1_000_000}.get((m.group(2) or "").upper())
        count = int(float(number.replace(",", "")) * scale) if scale else int(re.sub(r"\D", "", number) or 0)
    elif re.search(r"no ads match|no results found", text or "", re.I):
        count = 0
    started = re.search(r"Started running on (\d{1,2} \w{3,9} \d{4}|\w{3,9} \d{1,2}, \d{4})", text or "")
    return count, started.group(1) if started else None


def _page_text(url):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(locale="en-IN")
            page.goto(url, timeout=45000, wait_until="domcontentloaded")
            page.wait_for_timeout(6000)
            return page.inner_text("body")
        finally:
            browser.close()


def check(brand, fetch=_page_text):
    country = core.settings()["ads_country"]
    url = "https://www.facebook.com/ads/library/?" + urllib.parse.urlencode(
        {"active_status": "active", "ad_type": "all", "country": country, "q": brand, "search_type": "keyword_exact_phrase", "media_type": "all"})
    path = core.data("work", "ads_check.json")
    past = core.read_json(path, {}) or {}
    rest = core.stamp(core.now() - core.dt.timedelta(hours=6))
    if past.get("failures", 0) >= 2 and past.get("at", "") > rest:
        return {"meta_ads_live": None, "ad_library": url, "error": "Meta blocked the last checks. Skip ad counts for this run"}
    try:
        count, newest = read(fetch(url))
        error = "" if count is not None else "Meta didn't show a number"
    except ImportError:
        count, newest, error = None, None, "Playwright isn't installed, so ads can't be counted"
    except Exception as e:
        count, newest, error = None, None, f"The check failed: {type(e).__name__}"
    core.write_json(path, {"failures": 0 if count is not None else past.get("failures", 0) + 1, "at": core.stamp()})
    out = {"meta_ads_live": count, "newest_ad_started": newest, "ad_library": url, "note": NOTE}
    return {**out, "error": error} if error else out
