"""Stan's check of Ryan's drafts, before you see them.

A verdict belongs to one exact message. Change a word and the verdict no longer counts.
Stan can hold a draft back. He can't approve or send one: that is always you.
"""
from . import core, signals, store

VERDICTS = {"ready", "fix", "drop"}


def path_for(d):
    return core.data("reviews", core.fingerprint(d)[:20] + ".json")


def get(d):
    """Stan's verdict on this exact message, or None."""
    try:
        r = core.read_json(path_for(d))
    except (ValueError, OSError):
        return None
    if not isinstance(r, dict) or r.get("verdict") not in VERDICTS:
        return None
    r["claims"] = [c for c in r.get("claims") or [] if isinstance(c, dict) and c.get("claim")]
    return r


def false_claims(d):
    return [str(c["claim"])[:200] for c in (get(d) or {}).get("claims", []) if c.get("result") == "false"]


def pending():
    """Every readable draft that waits for you: [(file name, draft)]."""
    out = []
    for f in core.drafts("pending").glob("*.json"):
        try:
            d = core.read_json(f)
            if isinstance(d, dict) and d.get("channel") and d.get("domain"):
                out.append((f.name, d))
        except (ValueError, OSError):
            core.log(f"unreadable draft {f.name}")
    return out


def ordered():
    """Answers to people first. Then the best companies, with their messages kept together."""
    rows, cfg = {r["domain"]: r for r in store.load()}, signals.config()
    steps = {"REPLY": 0, "E2": 2, "E3": 3, "E4": 4}      # anything else is a first message
    items = [(n, d, get(d)) for n, d in pending()]
    held = {d["domain"] for _, d, r in items if steps.get(d.get("step"), 1) == 1 and r and r["verdict"] != "ready"}

    def key(item):
        _, d, _ = item
        return (d.get("step") != "REPLY", d["domain"] in held, -signals.priority(rows.get(d["domain"], {}), cfg),
                d["domain"], d.get("contact_name", ""), steps.get(d.get("step"), 1))
    return sorted(items, key=key)


def prepare():
    """List the drafts Stan should check next."""
    todo = [(n, d) for n, d, r in ordered() if r is None and not d.get("hold")][:core.settings()["stan_batch"]]
    keep = ("company", "domain", "contact_name", "contact_title", "channel", "step", "subject", "body", "facts_used")
    core.data("reviews").mkdir(parents=True, exist_ok=True)
    core.write_json(core.data("work", "review_queue.json"),
                    [{"save_as": f"data/reviews/{path_for(d).name}", **{k: d.get(k) for k in keep}} for _, d in todo])
    return len(todo)


def to_rework(limit=6):
    """Drafts Stan sent back. Ryan gets one try at each; after that it's your call."""
    path = core.data("work", "rework.json")
    tried = core.read_json(path, {}) or {}
    out = []
    for name, d, r in ordered():
        if r and r["verdict"] == "fix" and not tried.get(name) and len(out) < limit:
            tried[name] = core.stamp()
            out.append({"file": f"data/drafts/pending/{name}", "draft": d, "problem": str(r.get("note") or "")[:600],
                        "claims": r["claims"]})
    if out:
        core.write_json(path, tried)
    return out
