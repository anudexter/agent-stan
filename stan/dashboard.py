"""The approval dashboard, on this computer only: http://localhost:8765"""
import hmac
import html
import os
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import brief, core, gate, guard, health, learn, mailer, questions, replies, review, runner, runs, signals, store, watch

KEY = secrets.token_urlsafe(24)
DEMO = False
CHECK = {"at": 0.0, "ok": False, "error": ""}
esc = lambda v: html.escape(str("" if v is None else v), quote=True)

CSS = """
:root{--bg:#f4f2ec;--card:#fffefa;--ink:#20241f;--dim:#666b62;--line:#dedbd0;--go:#1d6b4f;--goink:#fff;--soft:#e3ede6;
--bad:#a63a2b;--badsoft:#f8e6e1;--warn:#805400;--warnsoft:#f8edd2}
@media(prefers-color-scheme:dark){:root{--bg:#161917;--card:#1f2320;--ink:#ecebe4;--dim:#a2a89f;--line:#343a35;--go:#6cc79f;
--goink:#10251b;--soft:#24372d;--bad:#f0907f;--badsoft:#3b2420;--warn:#e9bd62;--warnsoft:#38301b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 "Segoe UI",system-ui,sans-serif}
a{color:var(--go)}header{border-bottom:1px solid var(--line);background:var(--card)}
.bar{max-width:1080px;margin:auto;padding:12px 20px;display:flex;gap:6px 22px;align-items:center;flex-wrap:wrap}
.bar b{margin-right:8px}nav{display:flex;flex-wrap:wrap;gap:2px}nav a{padding:6px 11px;border-radius:7px;color:var(--dim);text-decoration:none}
nav a.on{background:var(--soft);color:var(--ink);font-weight:600}main{max-width:1080px;margin:auto;padding:26px 20px 60px}
h1{font-size:27px;line-height:1.25;margin:0 0 6px;font-weight:650;text-wrap:balance}h2{font-size:18px;margin:30px 0 10px}
.dim{color:var(--dim)}.small{font-size:14px}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin:14px 0}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:22px 0}.stats div{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.stats b{display:block;font-size:28px;line-height:1.2;font-variant-numeric:tabular-nums}
.note{border-radius:9px;padding:10px 14px;margin:12px 0}.bad{background:var(--badsoft);color:var(--bad)}.warn{background:var(--warnsoft);color:var(--warn)}.good{background:var(--soft);color:var(--go)}
.note ul{margin:4px 0 0;padding-left:20px}.split{display:grid;grid-template-columns:270px minmax(0,1fr);gap:20px;align-items:start}
.rail{display:flex;flex-direction:column;gap:4px;max-height:75vh;overflow:auto}.rail a{padding:9px 12px;border-radius:9px;text-decoration:none;color:var(--ink);border:1px solid transparent}
.rail a.on{background:var(--card);border-color:var(--line)}.rail span{display:block;color:var(--dim);font-size:13.5px}
input[type=text],textarea{width:100%;background:var(--bg);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:10px 12px;font:inherit}
textarea{min-height:270px;resize:vertical}label{display:block;margin:12px 0 4px;font-weight:600;font-size:14px}label.check{font-weight:400;font-size:15px}
button,.btn{font:inherit;font-weight:600;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink);padding:9px 16px;cursor:pointer;text-decoration:none;display:inline-block}
.go{background:var(--go);border-color:var(--go);color:var(--goink)}button:disabled{opacity:.45;cursor:not-allowed}:focus-visible{outline:3px solid var(--go);outline-offset:2px}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:14px}kbd{font:12px ui-monospace,Consolas,monospace;opacity:.75;margin-left:6px}
.wide{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:15px}th{text-align:left;color:var(--dim);font-weight:600;font-size:13.5px}td,th{padding:9px 12px 9px 0;border-bottom:1px solid var(--line);vertical-align:top}
pre{white-space:pre-wrap;font:inherit;margin:8px 0;overflow-wrap:anywhere}.tag{font-size:13px;border-radius:5px;padding:1px 7px;display:inline-block}.rail .tag{display:inline;padding:0;background:none}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:0 14px}select{font:inherit;padding:8px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
@media(max-width:760px){.split{grid-template-columns:minmax(0,1fr)}.rail{max-height:170px;order:2}h1{font-size:23px}}
"""
JS = """
document.addEventListener('keydown',function(e){if(e.target.matches('input,textarea,select')||e.ctrlKey||e.metaKey||e.altKey)return;
var k={a:'approve',r:'reject',j:'next',k:'prev'}[e.key.toLowerCase()],b=k&&document.getElementById(k);if(b){e.preventDefault();b.click()}});
document.addEventListener('submit',function(e){setTimeout(function(){e.target.querySelectorAll('button').forEach(function(b){b.disabled=true})})});
document.addEventListener('click',function(e){if(e.target.matches('[data-copy]'))copyNote()});
function copyNote(){var t=document.getElementById('body');navigator.clipboard.writeText(t.value)}
"""
TABS = [("/", "Today"), ("/review", "Review"), ("/replies", "Replies"), ("/queue", "Scheduled"),
        ("/people", "Prospects"), ("/numbers", "Numbers"), ("/health", "Health")]


def plural(n, one, many=None):
    return f"{n} {one if n == 1 else many or one + 's'}"


def page(path, body, message=""):
    nav = "".join(f'<a href="{p}"{" class=on aria-current=page" if p == path else ""}>{t}</a>' for p, t in TABS)
    demo = '<span class="note warn small" style="margin:0">Demo: invented data, nothing is sent</span>' if DEMO else ""
    flash = f'<div class="note good" role="status">{esc(message)}</div>' if message else ""
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<title>Agent Stan</title><style>{CSS}</style><header><div class="bar"><b>Agent Stan</b><nav>{nav}</nav>'
            f'{demo}</div></header><main>{flash}{body}</main><script>{JS}</script></html>')


def form(action, inner, cls=""):
    return f'<form method="post" action="{action}" class="{cls}"><input type="hidden" name="key" value="{KEY}">{inner}</form>'


def pending():
    return [(name, d) for name, d, _ in review.ordered()]


def today_page():
    s, waiting, c = mailer.state(), len(pending()), store.counts()
    todo = [r for r in replies.all_replies() if r["kind"] == "human" and r["status"] == "open"]
    asks = questions.waiting()
    if todo:
        head = f"{plural(len(todo), 'person has', 'people have')} replied and need{'s' if len(todo) == 1 else ''} an answer"
    elif waiting:
        head = f"{plural(waiting, 'draft waits', 'drafts wait')} for your approval"
    elif asks:
        head = f"{plural(len(asks), 'question')} from your team"
    else:
        head = "Nothing needs you right now"
    why = mailer.why_waiting(s)
    out = [f"<h1>{head}</h1><p class=dim>{esc(why or 'Sending is open')}</p>"]
    if CHECK["error"]:
        out.append(f'<div class="note bad">Replies can’t be checked, so follow-ups are waiting. {esc(CHECK["error"])}</div>')
    out.append(f'<div class=stats><div><b>{sum(c.values())}</b>companies found</div><div><b>{waiting}</b>drafts to review</div>'
               f'<div><b>{mailer.sent_today(s)} of {mailer.cap_today(s)}</b>emails sent today</div><div><b>{len(todo)}</b>replies to answer</div></div>')
    links = []
    if todo:
        links.append('<a class="btn go" href="/replies">Read replies</a>')
    if waiting:
        links.append(f'<a class="btn {"" if todo else "go"}" href="/review">Review drafts</a>')
    switch = ("/resume", "Resume") if s["paused"] else ("/pause", "Pause everything")
    out.append(f'<div class=row>{"".join(links)}{form(switch[0], f"<button>{switch[1]}</button>")}</div>')
    problems = [r for r in health.report(online=False) if r[0] == "bad"]
    if problems and not DEMO:
        out.append("<h2>Before you can send</h2>" + "".join(
            f'<div class="note bad"><b>{esc(t)}.</b> {esc(f)}</div>' for _, t, f in problems))
    if asks:
        out.append("<h2>Your team asks</h2>")
    for q in asks:
        out.append(f'<div class=card><b>{esc(q["question"])}</b><p class="dim small" style="margin:4px 0 10px">{esc(q["from"])}{". " + esc(q["why"]) if q["why"] else ""}</p>' + form(
            "/question/" + urllib.parse.quote(q["id"]), '<div class=row style="margin:0"><input type=text name=answer aria-label="Your answer" style="flex:1;min-width:200px">'
            '<button class=go>Answer</button><button name=skip value=1>Skip</button></div>') + "</div>")
    out.append(team_table())
    news = brief.changes(6)
    if news:
        out.append("<h2>New on their sites</h2><div class=wide><table>" + "".join(
            f'<tr><td>{esc(at[:10])}<td><a href="{company_link(domain)}">{esc(company)}</a><td>{esc(what)}' for at, company, domain, what in news) + "</table></div>")
    done = [d for d in (core.read_json(f) for f in core.drafts("sent").glob("*.json")) if d and d.get("sent_at")]
    done.sort(key=lambda d: d["sent_at"], reverse=True)
    if done:
        out.append("<h2>Sent recently</h2><div class=wide><table>" + "".join(
            f"<tr><td>{esc(d['sent_at'])}<td>{esc(d.get('company'))}<td>{esc(d.get('contact_name'))}<td>{esc(d['channel'])} {esc(d.get('step'))}"
            for d in done[:8]) + "</table></div>")
    return "".join(out)


JOBS = {"john": "Finds companies", "ryan": "Writes to them", "stan": "Checks every claim"}


def team_table():
    used, cfg, rows = runs.today(), core.settings(), []
    for agent, job in JOBS.items():
        said = core.read_json(core.data("work", f"{agent}_said.json"), {}) or {}
        now = f"Working since {runner.RUNNING[agent][11:]}" if agent in runner.RUNNING else said.get("text") or "Hasn’t run yet"
        go = "" if DEMO else form(f"/run/{agent}", f"<button{' disabled' if runner.RUNNING else ''}>Run now</button>")
        rows.append(f"<tr><td><b>{agent.title()}</b><br><span class='dim small'>{job}</span><td>{esc(now)}<td>{used.get(agent, 0)} of {cfg[f'{agent}_runs_per_day']} runs today<td>{go}")
    return "<h2>Your team</h2><div class=wide><table>" + "".join(rows) + "</table></div>"


def company_link(domain):
    return "/company?d=" + urllib.parse.quote(domain)


def linkedin_search(d):
    return "https://www.linkedin.com/search/results/people/?" + urllib.parse.urlencode(
        {"keywords": f"{d.get('contact_name') or ''} {d.get('company') or ''}".strip()})


def linkedin_url(value):
    u = urllib.parse.urlsplit(value or "")
    host = u.hostname or ""
    return value if u.scheme == "https" and (host == "linkedin.com" or host.endswith(".linkedin.com")) else ""


def review_page(name):
    full = review.ordered()
    items, verdicts = [(n, d) for n, d, _ in full], {n: r for n, _, r in full}
    if not items:
        return "<h1>No drafts to review</h1><p class=dim>Ryan adds new ones on his next run.</p>"
    names = [n for n, _ in items]
    at = names.index(name) if name in names else 0
    name, d = items[at]
    prospect = store.find(d["domain"])
    errors, warnings = gate.check(d, prospect)
    guess = d["channel"] == "email" and d.get("email_status") not in gate.GOOD_EMAIL and d.get("step") != "REPLY"
    # the guess has its own tick box, and wrong claims are listed in Stan's verdict
    hard = [e for e in errors if not (guess and "guess" in e) and not e.startswith("Stan checked this")]
    age = (time.time() - (core.drafts("pending") / name).stat().st_mtime) / 86400
    if age > 14 and d.get("step") != "REPLY":
        warnings.append(f"Written {int(age)} days ago. Check that the facts still hold")
    twin = gate.similar(d, (x for _, x in items))
    if twin:
        warnings.append(f"Almost the same words as the message to {twin}")
    marks = {"ready": " · checked", "fix": " · sent back", "drop": " · Stan says no"}
    mark = lambda r: marks[r["verdict"]] if r else ""
    link = lambda i: "/review?i=" + urllib.parse.quote(names[i % len(names)])
    rail = "".join(f'<a href="{link(i)}"{" class=on" if i == at else ""}>{esc(x.get("company") or x["domain"])}<span>{esc(x.get("contact_name"))} · '
                   f'{esc(x["channel"])} {esc(x.get("step"))}{mark(verdicts[n])}</span></a>' for i, (n, x) in enumerate(items))
    out = [f"<h1><a href='{company_link(d['domain'])}' style='color:inherit'>{esc(d.get('company') or d['domain'])}</a></h1><p class=dim>{esc(d.get('contact_name'))}"
           f"{', ' + esc(d['contact_title']) if d.get('contact_title') else ''} · {esc(d.get('to'))}</p>"]
    if d.get("hold"):
        out.append(f'<div class="note bad"><b>Held.</b> {esc(d["hold"])}</div>')
    if prospect and d.get("step") != "REPLY":
        s = signals.score(prospect)
        now = [f"New: {c['what'].removeprefix('New: ')}" for c in signals.recent_changes(prospect)[-2:]]
        why = "".join(f"<li>{esc(r)}" for r in now + s["reasons"][:4])
        out.append(f'<div class="note good"><b>Why this company.</b> {esc(prospect.get("why_fit"))}{f"<ul>{why}</ul>" if why else ""}</div>')
    if d.get("step") == "REPLY":
        r = next((r for r in replies.all_replies() if r["id"] == d.get("reply_id")), None)
        if r:
            out.append(f'<div class="note good"><b>They wrote</b><pre>{esc(r["text"])}</pre></div>')
    out.append(verdict_card(verdicts[name]))
    if hard:
        out.append('<div class="note bad"><b>Fix before sending</b><ul>' + "".join(f"<li>{esc(e)}" for e in hard) + "</ul></div>")
    if warnings:
        out.append('<div class="note warn"><b>Worth checking</b><ul>' + "".join(f"<li>{esc(w)}" for w in warnings) + "</ul></div>")
    fields = f'<input type="hidden" name="seen" value="{mailer.fingerprint(d)}">'
    if d["channel"] == "email" and d.get("step") in ("E1", "REPLY"):
        fields += f'<label for="subject">Subject</label><input type="text" id="subject" name="subject" value="{esc(d.get("subject"))}">'
    fields += f'<label for="body">Message</label><textarea id="body" name="body">{esc(d.get("body"))}</textarea>'
    if d["channel"] == "email" and mailer.footer(d.get("step")):
        fields += f'<p class="dim small">Added when sent: {esc(mailer.footer(d["step"]).replace("--", "").strip())}</p>'
    if guess:
        fields += '<label class="check"><input type="checkbox" name="confirm" value="1"> This address is a guess. I’ve checked that it’s right</label>'
    extra = ""
    if d["channel"] == "linkedin":
        profile = linkedin_url(d.get("linkedin") or d.get("to"))
        extra = (f'<a class="btn" target="_blank" rel="noopener noreferrer" data-copy href="{esc(profile or linkedin_search(d))}">'
                 f'{"Copy note and open LinkedIn" if profile else "Copy note and find them on LinkedIn"}</a>')
        if not profile:
            fields += '<label for="linkedin">Their profile address, if you find it</label><input type="text" id="linkedin" name="linkedin" placeholder="https://www.linkedin.com/in/…">'
    if d["channel"] == "whatsapp":
        number = "".join(c for c in d.get("to") or "" if c.isdigit())
        extra = f'<a class="btn" target="_blank" rel="noopener noreferrer" href="https://wa.me/{number}?text={urllib.parse.quote(d.get("body") or "")}">Open in WhatsApp</a>'
    label = {"email": "Approve", "whatsapp": "Send by WhatsApp API", "linkedin": "I sent it"}[d["channel"]]
    fields += (f'<div class=row><button class=go id=approve name=do value=approve>{label}<kbd>A</kbd></button>{extra}'
               + ('<button name=do value=mark>I sent it</button>' if d["channel"] == "whatsapp" else "")
               + '<button name=do value=save>Save</button></div>'
               '<div class=row><input type="text" name="reason" aria-label="Why you are rejecting it" placeholder="Why not? Ryan learns from this" style="flex:1;min-width:200px">'
               '<button id=reject name=do value=reject>Reject<kbd>R</kbd></button></div>')
    facts = "".join(f"<li>{linkify(f)}" for f in d.get("facts_used") or [])
    out.append(f'<div class=card>{form("/draft/" + urllib.parse.quote(name), fields)}</div>')
    if facts:
        out.append(f"<h2>Facts behind it</h2><ul>{facts}</ul>")
    out.append(f'<div class=row><a class=btn id=prev href="{link(at - 1)}">Previous<kbd>K</kbd></a><a class=btn id=next href="{link(at + 1)}">Next<kbd>J</kbd></a>'
               f'<span class=dim>{at + 1} of {len(items)}</span></div>')
    return f'<div class=split><nav class=rail aria-label="Drafts">{rail}</nav><div>{"".join(out)}</div></div>'


def verdict_card(r):
    if not r:
        return '<p class="dim small">Stan hasn’t checked this one yet.</p>'
    style, title = {"ready": ("good", "Stan checked it"), "fix": ("warn", "Stan sent it back"), "drop": ("bad", "Stan wouldn’t send this")}[r["verdict"]]
    label = {"true": "Confirmed", "false": "Wrong", "unclear": "Couldn’t confirm"}
    claims = "".join(f"<li><b>{label.get(c.get('result'), 'Couldn’t confirm')}.</b> {esc(c['claim'])} {linkify(c.get('source') or '')}" for c in r["claims"][:8])
    if any(c.get("result") == "false" for c in r["claims"]):
        style, title = "bad", title + ". Change the wrong part before you approve"
    return f'<div class="note {style}"><b>{title}.</b> {esc(r.get("note"))}{f"<ul>{claims}</ul>" if claims else ""}</div>'


OUTCOMES = {"replied": "They answered", "meeting": "Meeting booked", "won": "Won", "lost": "Not going ahead"}


def company_page(domain):
    r = store.find(core.norm_domain(domain))
    if not r:
        return "<h1>That company isn’t on your list</h1>"
    s, address = signals.score(r), "/company/" + urllib.parse.quote(r["domain"])
    out = [f"<h1>{esc(r.get('company'))}</h1><p class=dim>{esc(' · '.join(x for x in (r.get('vertical'), r.get('city'), r.get('status')) if x))} · "
           f'<a target=_blank rel="noopener noreferrer" href="https://{esc(r["domain"])}">{esc(r["domain"])}</a></p>']
    if r.get("why_fit"):
        out.append(f"<p>{esc(r['why_fit'])}</p>")
    out.append(form(address, "<div class=row>" + "".join(f'<button name=outcome value={k}>{v}</button>' for k, v in OUTCOMES.items())
                    + '<button name=block value=1>Never contact</button></div>'))
    people = ""
    for c in r.get("contacts") or []:
        profile = linkedin_url(c.get("linkedin"))
        where = f'<a target=_blank rel="noopener noreferrer" href="{esc(profile or linkedin_search({**c, "contact_name": c.get("name"), "company": r.get("company")}))}">{"Profile" if profile else "Find on LinkedIn"}</a>'
        people += (f"<tr><td>{esc(c.get('name'))}<br><span class='dim small'>{esc(c.get('title'))}</span><td>{esc(c.get('email'))}<br>"
                   f"<span class='dim small'>{esc({'pattern-guess': 'guess'}.get(c.get('email_status'), c.get('email_status')) if c.get('email') else '')}</span><td>{esc(c.get('phone'))}<td>{where}")
    out.append(f"<h2>People</h2><div class=wide><table>{people}</table></div>" if people else "<h2>People</h2><p class=dim>Nobody yet.</p>")
    boxes = "".join(f'<div><label for="c-{k}">{t}</label><input type=text id="c-{k}" name="{k}"{" required" if k == "name" else ""}></div>'
                    for k, t in (("name", "Name"), ("title", "Job title"), ("email", "Email"), ("linkedin", "LinkedIn"), ("phone", "Phone")))
    out.append(f'<details class=card><summary><b>Add or correct a person</b></summary>{form(address, f"<div class=two>{boxes}</div><p class=dim>Ryan writes to a new email address on his next run.</p><button class=go name=person value=1>Save</button>")}</details>')
    news = "".join(f"<li>{esc(c['at'][:10])}: {esc(c['what'])}" for c in reversed(r.get("changes") or []))
    if news:
        out.append(f"<h2>New on their site</h2><ul>{news}</ul>")
    size = f"<li>{linkify(r['scale_signals'])}" if r.get("scale_signals") else ""
    found = "".join(f"<li>{esc(x)}" for x in s["reasons"]) + "".join(f"<li>{linkify(h)}" for h in r.get("hooks") or [])
    if found or r.get("scale_signals"):
        out.append(f"<h2>What was found</h2><ul>{size}{found}</ul>")
    history = [d for folder in ("sent", "scheduled", "pending") for d in (core.read_json(f) for f in core.drafts(folder).glob(f"{r['domain']}__*.json")) if d]
    history = [(d.get("sent_at") or "", f"{d.get('channel')} {d.get('step')} to {d.get('contact_name')}", d.get("body")) for d in history]
    history += [(x["at"], f"From {x['from']}", x["text"]) for x in replies.all_replies() if x["domain"] == r["domain"]]
    if history:
        out.append("<h2>Messages</h2>" + "".join(f"<details class=card><summary>{esc(title)} <span class=dim>{esc(at or 'not sent')}</span></summary><pre>{esc(text)}</pre></details>"
                                                 for at, title, text in sorted(history, key=lambda h: (not h[0], h[0]))))
    return "".join(out)


def linkify(text):
    return gate.URL.sub(lambda m: f'<a target="_blank" rel="noopener noreferrer" href="{m.group(0) if m.group(0).lower().startswith("http") else "https://" + m.group(0)}">source</a>',
                        esc(text))


def replies_page():
    items = replies.all_replies()
    if not items:
        return "<h1>No replies yet</h1><p class=dim>Replies to your emails appear here, and stop the sequence at that company.</p>"
    names = {r["domain"]: r.get("company") for r in store.load()}
    drafted = {d.get("reply_id"): n for n, d in pending() if d.get("step") == "REPLY"}
    kinds = {"human": "Reply", "opt_out": "Asked to stop", "auto": "Automatic reply"}
    out = ["<h1>Replies</h1>"]
    for r in items[:60]:
        inner = ""
        if r["kind"] == "human" and r["status"] == "open":
            draft = (f'<a class="btn go" href="/review?i={urllib.parse.quote(drafted[r["id"]])}">Review Ryan’s answer</a>'
                     if r["id"] in drafted else "<span class=dim>Ryan drafts an answer on his next run</span>")
            inner = f'<div class=row>{draft}{form("/reply/" + r["id"] + "/done", "<button>I answered it myself</button>")}{form("/reply/" + r["id"] + "/stop", "<button>Never contact again</button>")}</div>'
        elif r["kind"] == "human":
            inner = f"<p class=dim>{esc(r['status'].capitalize())}</p>"
        out.append(f'<div class=card><b>{esc(names.get(r["domain"]) or r["domain"])}</b> <span class=dim>{esc(r["from"])} · {esc(r["at"])} · {kinds.get(r["kind"], "")}</span>'
                   f'<pre>{esc(r["text"])}</pre>{inner}</div>')
    return "".join(out)


def queue_page():
    s, rows = mailer.state(), []
    for f in sorted(core.drafts("scheduled").glob("*.json")):
        d = core.read_json(f) or {}
        if d.get("channel"):
            rows.append(f"<tr><td>{esc(d.get('company'))}<td>{esc(d.get('contact_name'))}<td>{esc(d.get('step'))}<td>{esc(mailer.due_text(d, s) or 'Next to go')}"
                        f"<td>{form('/unapprove/' + urllib.parse.quote(f.name), '<button>Take back</button>')}")
    if not rows:
        return "<h1>Nothing is scheduled</h1><p class=dim>Emails you approve wait here for their turn.</p>"
    return f"<h1>{plural(len(rows), 'approved email')} waiting</h1><div class=wide><table><tr><th>Company<th>Person<th>Step<th>When<th>{''.join(rows)}</table></div>"


def people_page():
    cfg, rows = signals.config(), store.load()
    rows.sort(key=lambda r: signals.priority(r, cfg), reverse=True)
    out = []
    for r in rows[:300]:
        s = signals.score(r, cfg)
        domain, label = r["domain"], r.get("company")
        name = f'<a href="{company_link(domain)}">{esc(label)}</a>'
        out.append(f"<tr><td>{name}<br><span class='dim small'>{esc(r.get('vertical'))}</span>"
                   f"<td>{esc(r.get('status'))}<td>{esc(r.get('fit_score'))}<td>{s['score']}<td class=small>{esc('; '.join(s['reasons'][:4]) or s['blocked'])}<td>{len(r.get('contacts') or [])}")
    if not out:
        return "<h1>No prospects yet</h1><p class=dim>John adds them on his first run.</p>"
    more = "<p class=dim>Showing the best 300. The full list is in data/prospects.csv.</p>" if len(rows) > 300 else ""
    return f"<h1>{plural(len(rows), 'company', 'companies')}</h1>{more}<div class=wide><table><tr><th>Company<th>Status<th>Fit<th>Signals<th>What was found<th>People{''.join(out)}</table></div>"


def numbers_page():
    out, back, rows = learn.contacted(), learn.answered(), store.load()
    stage = lambda k: {r["domain"] for r in rows if k in (r.get("reached") or {})}
    told = set(out)
    steps = [("Companies found", len(rows)), ("Contacted", len(told)), ("Answered", len(told & back)), ("Meeting booked", len(stage("meeting"))), ("Won", len(stage("won")))]
    head = f"{len(told & back)} of {plural(len(told), 'company', 'companies')} answered" if told else "Nothing sent yet"
    stop = {r["domain"] for r in replies.all_replies() if r["kind"] == "opt_out"}
    rate, _ = mailer.bounce_rate(mailer.state())
    rows_ = ""
    for angle, n, r in learn.results():
        low, high = learn.likely(r, n)
        rows_ += f"<tr><td>{esc(angle)}<td>{n}<td>{r}<td>{f'{low:.0%} to {high:.0%}' if n >= 20 else 'Too few to judge'}"
    table = (f"<h2>By angle</h2><p class=dim>The range is where the true answer rate probably sits. If two ranges overlap, there’s no clear winner yet.</p>"
             f"<div class=wide><table><tr><th>Angle<th>Companies<th>Answered<th>Likely rate{rows_}</table></div>") if rows_ else ""
    return (f"<h1>{head}</h1><div class=stats>" + "".join(f"<div><b>{n}</b>{t}</div>" for t, n in steps)
            + f"</div><p class=dim>{plural(len(stop), 'company', 'companies')} asked you to stop. Recent bounces: {rate:.0%}.</p>{table}")


def health_page():
    mark = {"ok": "good", "warn": "warn", "bad": "bad", "info": ""}
    rows = health.report(online=not DEMO)
    bad = sum(r[0] == "bad" for r in rows)
    head = f"{plural(bad, 'thing needs', 'things need')} fixing" if bad else "Ready to send"
    return f"<h1>{head}</h1>" + "".join(f'<div class="note {mark[a]}{" card" if a == "info" else ""}"><b>{esc(t)}.</b> {esc(f)}</div>' for a, t, f in rows)


def act_on_company(domain, f):
    if not store.find(domain):
        raise mailer.Refused("That company isn't on your list")
    if f.get("person"):
        if f.get("email") and not gate.ADDRESS.fullmatch(f["email"].strip()):
            raise mailer.Refused("That email address isn't valid")
        if f.get("linkedin") and not linkedin_url(f["linkedin"].strip()):
            raise mailer.Refused("That LinkedIn address isn't valid")
        ok = store.edit_contact(domain, *(f.get(k, "") for k in ("name", "title", "email", "linkedin", "phone")))
        return "Saved" if ok else "Add a name first"
    if f.get("block"):
        path = core.ROOT / "config" / "do_not_contact.txt"
        with core.lock():
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as out:
                out.write(f"\n{domain}\n")
            replies.stop(domain)
            store.set_status(domain, "blocked")
        return "They won’t be contacted again"
    if f.get("outcome") in OUTCOMES:
        with core.lock():
            store.reached(domain, f["outcome"])
            s = mailer.state()
            if domain not in s["replied"]:   # any outcome ends the sequence there
                s["replied"].append(domain)
                mailer.save_state(s)
            replies.stop(domain)
        return f"Saved: {OUTCOMES[f['outcome']].lower()}. Follow-ups to them are stopped"
    raise mailer.Refused("Nothing to do")


def act_on_draft(name, f):
    """Returns (message, where to go next)."""
    if f.get("do") == "approve":             # looks the domain up online, so do it before locking
        d = core.read_json(core.drafts("pending") / name) or {}
        if d.get("channel") == "email" and not DEMO:
            health.can_receive(d.get("to"))
    with core.lock():
        path = core.drafts("pending") / name
        d = core.read_json(path)
        if not d:
            raise mailer.Refused("That draft is gone")
        if f.get("seen") != mailer.fingerprint(d):
            raise mailer.Refused("This draft changed while you had it open. Look at it again")
        names = [n for n, _ in pending()]
        after = names[names.index(name) + 1] if name in names[:-1] else ""
        do, before = f.get("do"), d.get("body") or ""
        if do == "reject":
            learn.remember("rejected", d, before, f.get("reason", ""))
            path.replace(core.drafts("rejected") / name)
            also = 0
            if d.get("step") == "E1":        # follow-ups make no sense without the first email
                for n, x in pending():
                    if (x["domain"], x.get("to"), x["channel"]) == (d["domain"], d.get("to"), "email"):
                        (core.drafts("pending") / n).replace(core.drafts("rejected") / n)
                        also += 1
            left = [n for n, _ in pending()]
            return "Rejected" + (f", with {plural(also, 'follow-up')}" if also else ""), after if after in left else ""
        d["body"] = f.get("body", before).replace("\r\n", "\n")
        if "subject" in f:
            d["subject"] = " ".join(f["subject"].split())
        if f.get("confirm"):
            d["email_status"] = "confirmed"
        if linkedin_url(f.get("linkedin", "").strip()):
            d["linkedin"] = f["linkedin"].strip()
            store.edit_contact(d["domain"], d.get("contact_name", ""), linkedin=d["linkedin"])
        if d["body"].strip() != before.strip():
            learn.remember("edited", d, before)
        core.write_json(path, d)
        if do == "approve":
            return mailer.approve(name), after
        if do == "mark" and d["channel"] == "whatsapp":
            return mailer.finish(path, d), after
        return "Saved", name


class Handler(BaseHTTPRequestHandler):
    server_version = "stan"

    def log_message(self, *a):
        pass

    def local(self):
        """Only this computer, by name. Stops other websites from reaching the dashboard."""
        host = self.headers.get("Host", "").rsplit(":", 1)[0]
        origin = self.headers.get("Origin")
        return host in ("localhost", "127.0.0.1") and origin in (None, f"http://{self.headers.get('Host')}")

    def answer(self, code, body="", place=""):
        raw = body.encode()
        self.send_response(code)
        if place:
            self.send_header("Location", place)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
                         "script-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if not self.local():
            return self.answer(403, "Forbidden")
        u = urllib.parse.urlsplit(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        views = {"/": today_page, "/review": lambda: review_page(q.get("i", "")), "/replies": replies_page,
                 "/company": lambda: company_page(q.get("d", "")), "/queue": queue_page, "/people": people_page, "/numbers": numbers_page, "/health": health_page}
        if u.path not in views:
            return self.answer(404, page("", "<h1>That page doesn’t exist</h1><p><a href='/'>Go to Today</a></p>"))
        try:
            self.answer(200, page(u.path, views[u.path](), q.get("m", "")))
        except Exception as error:
            core.log(f"page {u.path} failed: {type(error).__name__}: {error}")
            self.answer(500, page(u.path, "<h1>This page couldn’t load</h1><p>The reason is in logs/stan.log.</p>"))

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        if not self.local() or size > 200_000:
            return self.answer(403, "Forbidden")
        f = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(size).decode("utf-8", "replace"),
                                                       keep_blank_values=True).items()}
        if not hmac.compare_digest(f.get("key", "").encode(), KEY.encode()):
            return self.answer(403, page("", "<h1>This page is out of date</h1><p><a href='/'>Open it again</a></p>"))
        parts = [urllib.parse.unquote(p) for p in urllib.parse.urlsplit(self.path).path.strip("/").split("/")]
        go, message, extra = "/", "", {}
        try:
            if any(p in ("", ".", "..") or "/" in p or "\\" in p or ":" in p for p in parts):
                raise mailer.Refused("Bad address")
            if parts[0] == "draft" and len(parts) == 2:
                go, extra = "/review", {"i": parts[1]}
                message, nxt = act_on_draft(parts[1], f)
                extra = {"i": nxt} if nxt else {}
            elif parts[0] == "unapprove" and len(parts) == 2:
                go = "/queue"
                with core.lock():
                    path = core.drafts("scheduled") / parts[1]
                    d = core.read_json(path)
                    if not d:
                        raise mailer.Refused("It has already gone")
                    d.pop("approval", None)
                    mailer._move(path, "pending", d)
                message = "Back in Review"
            elif parts[0] == "reply" and len(parts) == 3:
                go = "/replies"
                r = next((r for r in replies.all_replies() if r["id"] == parts[1]), None)
                if not r:
                    raise mailer.Refused("That reply is gone")
                with core.lock():
                    if parts[2] == "stop":
                        guard.suppress(r["from"], "You blocked them")
                        store.set_status(r["domain"], "opted out")
                    replies.set_status(r["id"], "closed")
                    for folder in ("pending", "scheduled"):
                        for x in core.drafts(folder).glob("*.json"):
                            if (core.read_json(x) or {}).get("reply_id") == r["id"]:
                                x.replace(core.drafts("stopped") / x.name)
                message = "They won’t be contacted again" if parts[2] == "stop" else "Marked as answered"
            elif parts[0] == "company" and len(parts) == 2:
                go, extra = "/company", {"d": parts[1]}
                message = act_on_company(parts[1], f)
            elif parts[0] == "question" and len(parts) == 2:
                text = "" if f.get("skip") else f.get("answer", "")
                if not text.strip() and not f.get("skip"):
                    raise mailer.Refused("Write an answer, or skip the question")
                message = ("Skipped" if f.get("skip") else "Your team will remember that") if questions.answer(parts[1], text) else "That question is gone"
            elif parts[0] == "run" and len(parts) == 2 and parts[1] in runs.AGENTS and not DEMO:
                message = runner.start_in_background(parts[1])
            elif parts == ["pause"]:
                mailer.pause()
                message = "Paused. Nothing goes out and no agent runs"
            elif parts == ["resume"]:
                mailer.resume()
                message = "Running again"
        except (mailer.Refused, TimeoutError) as error:
            message = str(error)
        except Exception as error:
            core.log(f"action failed: {type(error).__name__}: {error}")
            message = "That didn’t work. The reason is in logs/stan.log"
        self.answer(303, place=go + "?" + urllib.parse.urlencode({**extra, "m": message}))


def work_once(transport=None):
    """One background step: check replies every 10 minutes, then send what's due."""
    e = core.env()
    if transport is None and e.get("GMAIL_ADDRESS") and e.get("GMAIL_APP_PASSWORD") and time.time() - CHECK["at"] > 600:
        CHECK["at"] = time.time()
        try:
            replies.fetch()
            CHECK.update(ok=True, error="")
        except Exception as error:
            CHECK.update(ok=False, error=f"Gmail said: {type(error).__name__}")
            core.log(f"reply check failed: {type(error).__name__}")
    mailer.send_due(transport, replies_checked=CHECK["ok"] or transport is not None)
    if transport is None:
        watch.step()
        store.sync_sheet()


def worker(transport=None):
    while True:
        try:
            work_once(transport)
        except Exception as error:
            core.log(f"background step failed: {type(error).__name__}: {error}")
        time.sleep(60)


class Server(ThreadingHTTPServer):
    # on Windows this setting would let two copies share the port, and both would send
    allow_reuse_address = os.name != "nt"


def serve(port=None, transport=None, ready=None, agents=False):
    port = port or int(core.env().get("DASHBOARD_PORT") or 8765)
    try:
        server = Server(("127.0.0.1", port), Handler)
    except OSError:
        print(f"Port {port} is in use, so Agent Stan is probably running already: http://localhost:{port}")
        return 1
    threading.Thread(target=worker, args=(transport,), daemon=True).start()
    if agents:
        threading.Thread(target=runner.schedule, daemon=True).start()
    core.log(f"dashboard started on http://localhost:{port}")
    print(f"Dashboard: http://localhost:{port}")
    if ready:
        ready()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
