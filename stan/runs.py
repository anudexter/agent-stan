"""Should an agent run now, and is its work laid out? Saves your Claude allowance for real work."""
from . import core, guard, mailer, review, signals, store

AGENTS = ("john", "ryan", "stan")


def waiting():
    return len(list(core.drafts("pending").glob("*.json")))


def today():
    runs = core.read_json(core.data("work", "runs.json"), {}) or {}
    day = core.now().date().isoformat()
    return runs if runs.get("day") == day else {"day": day, "last": runs.get("last", {})}


def record(agent):
    with core.lock():
        runs = today()
        runs[agent] = runs.get(agent, 0) + 1
        runs.setdefault("last", {})[agent] = core.stamp()
        core.write_json(core.data("work", "runs.json"), runs)


def may_run(agent):
    """Return (yes or no, reason)."""
    cfg = core.settings()
    used, limit = today().get(agent, 0), cfg[f"{agent}_runs_per_day"]
    if mailer.state()["paused"]:
        return False, "Everything is paused"
    if used >= limit:
        return False, f"{agent.title()} has used today's {limit} runs"
    if agent == "john":
        full = cfg["pause_john_when_waiting"]
        if waiting() >= full:
            return False, f"{waiting()} drafts are waiting for you, so no new search was started"
        rules = signals.config()
        unread = sum(1 for r in store.load() if r.get("status") == "new" and not guard.domain_blocked(r["domain"])
                     and signals.priority(r, rules) >= 0)
        if unread >= full:
            return False, f"{unread} prospects are still waiting for Ryan"
    return True, f"run {used + 1} of {limit} today"


def shorten(name, keep=12_000):
    """Agents read their own log every run. Old entries move to an archive, so it stays cheap."""
    path = core.data("work", f"{name}_log.md")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
        return
    text = path.read_text(encoding="utf-8-sig")
    if len(text) <= keep:
        return
    cut = text.find("\n", len(text) - keep) + 1
    for mark in ("\n## ", "\n- 20"):         # start the kept part at a whole entry
        at = text.find(mark, len(text) - keep)
        if at >= 0:
            cut = at + 1
            break
    with open(path.with_name(f"{name}_log_archive.md"), "a", encoding="utf-8") as f:
        f.write(text[:cut])
    path.write_text(text[cut:], encoding="utf-8")


def before(agent):
    """Free work before the paid run. Returns (start or not, reason)."""
    store.ingest()
    ok, why = may_run(agent)
    if not ok:
        return False, why
    core.data("questions").mkdir(parents=True, exist_ok=True)
    shorten(agent)
    if agent == "john":
        store.prep_john()
    elif agent == "ryan":
        # with a full Review page he still answers people and fixes drafts, but starts no new company
        full = waiting() >= core.settings()["pause_john_when_waiting"]
        if not store.prep_ryan(0 if full else None):
            return False, f"{waiting()} drafts are waiting for you, so no new company was started" if full else "Nothing for Ryan to do"
    elif not review.prepare():
        return False, "No draft needs checking"
    return True, why


def after(agent):
    store.ingest()
    if agent == "ryan":
        store.mark_drafted()
    store.sync_sheet()
