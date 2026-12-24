"""One plain-text page: what needs you and what happened. Also for asking Claude "what needs me?"."""
from . import core, mailer, questions, replies, review, runs, signals, store


def changes(limit=8):
    out = [(c["at"], r.get("company") or r["domain"], r["domain"], c["what"])
           for r in store.load() if r.get("status") in ("new", "drafted", "contacted") for c in signals.recent_changes(r)]
    return sorted(out, reverse=True)[:limit]


def text():
    s, counts = mailer.state(), store.counts()
    people = [r for r in replies.all_replies() if r["kind"] == "human" and r["status"] == "open"]
    drafts = review.ordered()
    ready = sum(1 for _, _, r in drafts if r and r["verdict"] == "ready")
    lines = ["NEEDS YOU"]
    lines += [f"- Reply from {r['from']}: {' '.join(r['text'].split())[:140]}" for r in people]
    lines += [f"- {q['from']} asks: {q['question']}" for q in questions.waiting()]
    if drafts:
        lines.append(f"- {len(drafts)} drafts to review, {ready} already checked by Stan")
    if len(lines) == 1:
        lines.append("- Nothing")
    lines += ["", "WHERE THINGS STAND", f"- Companies: {', '.join(f'{n} {k}' for k, n in counts.most_common()) or 'none yet'}",
              f"- Email: {mailer.sent_today(s)} of {mailer.cap_today(s)} sent today. {mailer.why_waiting(s) or 'Sending is open'}"]
    used = runs.today()
    lines.append("- Runs today: " + ", ".join(f"{a.title()} {used.get(a, 0)} of {core.settings()[f'{a}_runs_per_day']}" for a in runs.AGENTS))
    news = changes()
    if news:
        lines += ["", "NEW ON THEIR SITES", *[f"- {company}: {what}" for _, company, _, what in news]]
    return "\n".join(lines)
