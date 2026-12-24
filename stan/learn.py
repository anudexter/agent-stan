"""Ryan learns from you: your edits and rejections become notes he reads next time."""
import json
from collections import Counter

from . import core, replies, store


def remember(kind, d, before="", reason=""):
    path = core.data("work", "feedback.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    note = {"at": core.stamp(), "kind": kind, "channel": d.get("channel"), "step": d.get("step"),
            "angle": d.get("angle", ""), "reason": reason[:300], "before": before, "after": d.get("body", "")}
    with core.lock(), open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(note, ensure_ascii=False) + "\n")


def notes(limit=12):
    path = core.data("work", "feedback.jsonl")
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()[-limit:]
    return [json.loads(x) for x in lines if x.strip()]


def contacted():
    """Companies that received something, on any channel: {domain: {angles}}."""
    out = {}
    for f in core.drafts("sent").glob("*.json"):
        try:
            d = core.read_json(f)
        except ValueError:
            continue
        if d and d.get("step") != "REPLY" and d.get("domain"):
            out.setdefault(d["domain"], set()).add((d.get("angle") or "no angle").split("|")[0].strip().lower())
    return out


def answered():
    """Companies where a person answered, by email or marked by you."""
    return ({r["domain"] for r in replies.all_replies() if r["kind"] == "human"}
            | {r["domain"] for r in store.load() if "replied" in (r.get("reached") or {})})


def results():
    """Companies contacted and companies that answered, by angle."""
    sent, back, people = Counter(), Counter(), answered()
    for domain, angles in contacted().items():
        for angle in angles:
            sent[angle] += 1
            back[angle] += domain in people
    return [(a, n, back[a]) for a, n in sent.most_common()]


def likely(hits, total):
    """The range the true rate is probably in (95% Wilson interval). Small numbers give a wide range."""
    if not total:
        return 0.0, 1.0
    z, share = 1.96, hits / total
    middle = share + z * z / (2 * total)
    spread = z * ((share * (1 - share) + z * z / (4 * total)) / total) ** 0.5
    return max(0.0, (middle - spread) / (1 + z * z / total)), min(1.0, (middle + spread) / (1 + z * z / total))


def write_feedback():
    out = ["# What the rep changed or rejected (newest last)", ""]
    for n in notes():
        if n["kind"] == "rejected":
            out.append(f"- Rejected a {n['channel']} {n['step']}. Reason: {n['reason'] or 'none given'}")
        else:
            out += [f"- Edited a {n['channel']} {n['step']}. Prefer the second version:", "", "  Before:",
                    *["  > " + x for x in n["before"].splitlines()], "", "  After:",
                    *["  > " + x for x in n["after"].splitlines()], ""]
    table = results()
    if table:
        out += ["", "# Companies that answered, by angle", ""]
        out += [f"- {a}: {r} of {n}" + ("" if n >= 20 else " (too few to judge)") for a, n, r in table]
    path = core.data("work", "feedback.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
