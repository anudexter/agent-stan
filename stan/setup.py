"""Create the folders and your own copies of the example settings. Never overwrites a file."""
import shutil

from . import core


def run():
    made = []
    for name in ("inbox", "drafts/pending", "research", "replies", "reviews", "questions", "work"):
        core.data(*name.split("/")).mkdir(parents=True, exist_ok=True)
    (core.ROOT / "logs").mkdir(exist_ok=True)
    pairs = [(core.ROOT / ".env.example", core.ROOT / ".env")]
    pairs += [(p, p.with_name(p.name.replace(".example", ""))) for p in sorted((core.ROOT / "config").glob("*.example.*"))]
    for example, mine in pairs:
        if example.exists() and not mine.exists():
            shutil.copy(example, mine)
            made.append(str(mine.relative_to(core.ROOT)))
    return made
