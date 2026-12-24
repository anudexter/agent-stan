"""The agents ask you something once, you answer once, and they remember it."""
from . import core


def folder():
    p = core.data("questions")
    (p / "answered").mkdir(parents=True, exist_ok=True)
    return p


def waiting():
    out = []
    for f in sorted(folder().glob("*.json")):
        try:
            q = core.read_json(f)
        except ValueError:
            continue
        if isinstance(q, dict) and str(q.get("question") or "").strip():
            out.append({"id": f.stem, "question": str(q["question"])[:400], "why": str(q.get("why") or "")[:400],
                        "from": str(q.get("from") or "An agent")[:20]})
    return out[:10]


def answer(question_id, text):
    """An empty answer dismisses the question."""
    with core.lock():
        q = next((x for x in waiting() if x["id"] == question_id), None)
        if not q:
            return False
        if text.strip():
            path = core.data("work", "answers.md")
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"- {core.now():%Y-%m-%d}. Q: {' '.join(q['question'].split())} A: {' '.join(text.split())[:600]}\n")
        (folder() / f"{question_id}.json").replace(folder() / "answered" / f"{question_id}.json")
    return True
