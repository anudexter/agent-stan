"""Command line. Run `python -m stan` to see every command."""
import argparse
import json
import sys


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="python -m stan", description="Agent Stan, your AI sales team")
    sub = p.add_subparsers(dest="cmd", metavar="command")
    sub.add_parser("demo", help="try the dashboard with invented data; sends nothing")
    sub.add_parser("init", help="create your settings files")
    s = sub.add_parser("start", help="open the dashboard and keep the agents working")
    s.add_argument("--port", type=int)
    d = sub.add_parser("dashboard", help="open the dashboard only, without the agents")
    d.add_argument("--port", type=int)
    sub.add_parser("brief", help="what needs you, and where things stand")
    sub.add_parser("doctor", help="check that everything is ready")
    r = sub.add_parser("run", help="start one agent now")
    r.add_argument("agent", choices=["john", "ryan", "stan"])
    i = sub.add_parser("import", help="add leads from a CSV file")
    i.add_argument("file")
    x = sub.add_parser("export", help="save the prospect list as a CSV file")
    x.add_argument("file")
    c = sub.add_parser("profile", help="read a website for buying signals")
    c.add_argument("domain")
    a = sub.add_parser("ads", help="count a brand's live Meta ads")
    a.add_argument("brand")
    n = sub.add_parser("never-contact", help="block an address or a whole domain")
    n.add_argument("who")
    sub.add_parser("pause", help="stop all sending and all runs")
    sub.add_parser("resume", help="start again")
    a = p.parse_args(argv)

    if a.cmd == "demo":
        from . import demo
        return demo.run()

    from . import core, guard, mailer
    if a.cmd == "init":
        from . import setup
        print("\n".join(f"Created {f}" for f in setup.run()) or "Your settings files are already there")
    elif a.cmd in ("start", "dashboard"):
        from . import dashboard
        return dashboard.serve(a.port, agents=a.cmd == "start")
    elif a.cmd == "brief":
        from . import brief
        print(brief.text())
    elif a.cmd == "doctor":
        from . import health
        rows = health.report()
        for level, title, fix in rows:
            print(f"[{level:4}] {title}" + (f": {fix}" if fix else ""))
        return int(any(level == "bad" for level, _, _ in rows))
    elif a.cmd == "run":
        from . import runner
        print(runner.run(a.agent))
    elif a.cmd == "import":
        from . import importer
        try:
            done = importer.load_file(a.file)
        except (OSError, ValueError) as error:
            print(f"Nothing was imported. {error}")
            return 1
        print(f"{done['added']} companies added, {done['updated']} updated, {len(done['skipped'])} lines skipped")
        print("\n".join(done["skipped"][:20]))
    elif a.cmd == "export":
        from . import store
        store.export(a.file)
        print(f"Saved {a.file}")
    elif a.cmd == "profile":
        from . import sitecheck
        print(json.dumps(sitecheck.check(a.domain), ensure_ascii=False, indent=2))
    elif a.cmd == "ads":
        from . import ads
        print(json.dumps(ads.check(a.brand), ensure_ascii=False, indent=2))
    elif a.cmd == "never-contact":
        path = core.ROOT / "config" / "do_not_contact.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n{a.who.strip()}\n")
        ok = guard.suppressed(a.who) if "@" in a.who else guard.domain_blocked(a.who)
        print(f"Blocked {a.who}" if ok else "That isn't an address or a domain, so nothing is blocked")
        return 0 if ok else 1
    elif a.cmd == "pause":
        mailer.pause()
        print("Paused")
    elif a.cmd == "resume":
        mailer.resume()
        print("Running")
    else:
        p.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
