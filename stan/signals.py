"""Buying signals: what John looks for, and a score you can explain.

You choose the signals and weights in config/signals.json. Scoring is plain
arithmetic, so every number can be traced to the evidence behind it.
"""
from . import core

# id: (what it means, why it matters)
CATALOG = {
    "META_ADS_LIVE": ("Ads live in Meta Ad Library", "They pay for traffic today"),
    "META_PIXEL": ("Meta pixel on the site", "They track visitors for Meta ads"),
    "GOOGLE_ADS_TAG": ("Google Ads tag on the site", "They track Google Ads conversions"),
    "LEAD_FORM": ("Lead form on the site", "Visitors who skip the form are lost"),
    "WHATSAPP_BUTTON": ("WhatsApp button on the site", "They already talk to buyers on WhatsApp"),
    "CHAT_WIDGET": ("Chat tool on the site", "They already pay for conversations"),
    "ONLINE_BOOKING": ("Online booking or demo calendar", "Their funnel ends in an appointment"),
    "CASH_ON_DELIVERY": ("Cash on delivery offered", "Refused parcels cost them money"),
    "HIRING_SALES": ("Hiring for sales or support", "Lead handling isn't keeping up"),
    "ECOMMERCE": ("Online shop platform", "They sell on their own site"),
    "FUNDED": ("Recent funding or strong revenue", "They have budget"),
    "INCUMBENT": ("Uses a competing tool", "Knows the problem; needs a reason to switch"),
}
DEFAULT = {
    "weights": {"META_ADS_LIVE": 3, "FUNDED": 2, "GOOGLE_ADS_TAG": 1, "META_PIXEL": 1,
                "LEAD_FORM": 1, "WHATSAPP_BUTTON": 1, "HIRING_SALES": 2},
    "must_have": [],
    "exclude": [],
    "incumbent_tools": [],
}


def config():
    merged = dict(DEFAULT)
    merged.update(core.read_json(core.ROOT / "config" / "signals.json", {}) or {})
    return merged


def merge(old, new):
    """Newest observation of each signal wins; the time it was first seen is kept."""
    found = {s["id"]: dict(s) for s in old or [] if s.get("id") in CATALOG}
    for s in new or []:
        if s.get("id") not in CATALOG:
            continue
        first = found.get(s["id"], {}).get("first_seen") or s.get("seen") or core.stamp()
        found[s["id"]] = {**s, "seen": s.get("seen") or core.stamp(), "first_seen": first}
    return list(found.values())


def score(prospect, cfg=None):
    """Return {'score': 0-10, 'reasons': [...], 'blocked': reason or ''}."""
    cfg = cfg or config()
    have = {s["id"]: s for s in prospect.get("signals") or [] if s.get("present", True)}
    if (prospect.get("meta_ads_live") or 0) and "META_ADS_LIVE" not in have:
        have["META_ADS_LIVE"] = {"evidence": f"about {prospect['meta_ads_live']} ads"}
    for sid in cfg["exclude"]:
        if sid in have:
            return {"score": 0, "reasons": [], "blocked": f"Excluded: {CATALOG[sid][0]}"}
    missing = [sid for sid in cfg["must_have"] if sid not in have]
    if missing:
        names = ", ".join(CATALOG[s][0] for s in missing if s in CATALOG)
        return {"score": 0, "reasons": [], "blocked": f"Missing: {names}"}
    weights = {k: w for k, w in cfg["weights"].items() if k in CATALOG and w > 0}
    total = sum(weights.values()) or 1
    hit = sorted((k for k in weights if k in have), key=lambda k: -weights[k])
    reasons = [f"{CATALOG[k][0]}" + (f" ({have[k]['evidence']})" if have[k].get("evidence") else "")
               for k in hit]
    return {"score": round(10 * sum(weights[k] for k in hit) / total, 1), "reasons": reasons, "blocked": ""}


def priority(prospect, cfg=None):
    """John's judgement and the signals count equally. A recent change adds a point. Blocked goes last."""
    result = score(prospect, cfg)
    if result["blocked"]:
        return -1
    try:
        fit = float(prospect.get("fit_score") or 0)
    except (TypeError, ValueError):
        fit = 0
    return round((fit + result["score"]) / 2 + (1 if recent_changes(prospect) else 0), 2)


def recent_changes(prospect, days=30):
    """What changed on their site lately: the best reason to write now."""
    start = core.stamp(core.now() - core.dt.timedelta(days=days))
    return [c for c in prospect.get("changes") or [] if c.get("at", "") >= start]
