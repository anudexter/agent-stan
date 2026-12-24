"""Starts the agents: one at a time, with a time limit, on Windows, Mac and Linux.

Each run is a separate Claude Code process that can only do what agents/<name>/permissions.json allows.
"""
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import core, runs

PROGRAM = Path(__file__).resolve().parent.parent
RUNNING = {}
_one = threading.Lock()


def claude():
    home = Path.home() / ".local" / "bin"
    return shutil.which("claude") or shutil.which("claude", path=str(home))


def _stop(process):
    """Stop the agent and everything it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=30)


def _environment():
    """Make sure `python` in the agent's commands is this Python, and keep secrets out of reach."""
    e = {k: v for k, v in os.environ.items() if not k.startswith(("GMAIL_", "WA_", "GSHEET_"))}
    e["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), e.get("PATH", ""), str(Path.home() / ".local" / "bin")])
    e.update(PYTHONIOENCODING="utf-8", STAN_HOME=str(core.ROOT))
    return e


def command(agent):
    prompt = (f"You are {agent.title()}. Read agents/{agent}/INSTRUCTIONS.md in the current folder and carry out one full run now. "
              f"Today is {core.now():%A %d %B %Y, %H:%M}. If the python command is missing, use python3.")
    return [claude(), "-p", prompt, "--permission-mode", "dontAsk",
            "--settings", str(PROGRAM / "agents" / agent / "permissions.json")]


def lock_file(agent):
    return core.data("work", f"{agent}.lock")


def _locked(agent, minutes):
    """Another process may be running this agent."""
    path = lock_file(agent)
    with contextlib.suppress(OSError):
        if time.time() - path.stat().st_mtime < (minutes + 10) * 60:
            return True
        path.unlink()
    return False


def run(agent, program=None):
    """Carry out one run. Returns a short sentence saying what happened."""
    if agent not in runs.AGENTS:
        raise ValueError(agent)
    minutes = core.settings()["run_timeout_minutes"]
    if not _one.acquire(blocking=False):
        return "Another agent is working. Try again when it's done"
    try:
        if _locked(agent, minutes):
            return f"{agent.title()} is already working"
        if not (program or claude()):
            return "Claude Code wasn't found. Run setup again"
        start, why = runs.before(agent)
        if not start:
            return why
        lock_file(agent).write_text(str(os.getpid()))
        RUNNING[agent] = core.stamp()
        try:
            return _work(agent, program or command(agent), minutes)
        finally:
            RUNNING.pop(agent, None)
            lock_file(agent).unlink(missing_ok=True)
    finally:
        _one.release()


def _work(agent, program, minutes):
    runs.record(agent)
    core.log(f"{agent} started")
    path = core.ROOT / "logs" / f"{agent}-last-run.txt"
    how = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    with open(path, "wb") as out:
        process = subprocess.Popen(program, cwd=PROGRAM, env=_environment(), stdin=subprocess.DEVNULL,
                                   stdout=out, stderr=subprocess.STDOUT, **how)
        try:
            code = process.wait(timeout=minutes * 60)
            result = f"{agent.title()} finished" if code == 0 else f"{agent.title()} stopped with an error. See logs/{agent}-last-run.txt"
        except subprocess.TimeoutExpired:
            _stop(process)
            result = f"{agent.title()} was stopped after {minutes} minutes"
    runs.after(agent)
    core.log(result)
    return result


def due():
    """The agent that should work next, if any. Checking and writing come before searching."""
    cfg, last = core.settings(), runs.today().get("last", {})
    for agent in ("ryan", "stan", "john"):
        since = core.stamp(core.now() - core.dt.timedelta(hours=float(cfg[f"{agent}_every_hours"])))
        if last.get(agent, "") <= since and runs.may_run(agent)[0]:
            yield agent


def start_in_background(agent):
    if RUNNING:
        return f"{next(iter(RUNNING)).title()} is working. Try again when that's done"
    threading.Thread(target=_quietly, args=(agent,), daemon=True).start()
    return f"{agent.title()} is starting. This can take a while"


def _quietly(agent):
    try:
        core.write_json(core.data("work", f"{agent}_said.json"), {"at": core.stamp(), "text": run(agent)})
    except Exception as error:
        core.log(f"{agent} could not run: {type(error).__name__}: {error}")


def schedule():
    """The always-on loop used by `python -m stan start`."""
    while True:
        try:
            for agent in due():
                _quietly(agent)
        except Exception as error:
            core.log(f"the schedule failed: {type(error).__name__}: {error}")
        time.sleep(120)
