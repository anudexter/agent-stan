"""Run with: python -m unittest"""
import csv
import datetime as dt
import email
import email.policy
import http.client
import json
import smtplib
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from stan import (ads, brief, contacts, core, dashboard, demo, gate, guard, health, importer, learn, mailer, questions,
                  replies, review, runner, runs, setup, signals, sitecheck, store, watch)

MONDAY = dt.datetime(2026, 3, 2, 11, 0)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = MONDAY
        for target, value in ((core, {"ROOT": Path(self.tmp.name)}),):
            for k, v in value.items():
                p = mock.patch.object(target, k, v)
                p.start()
                self.addCleanup(p.stop)
        p = mock.patch.object(core, "now", lambda: self.now)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(health, "dns", return_value=None)      # tests never go online
        p.start()
        self.addCleanup(p.stop)
        (core.ROOT / ".env").write_text("GMAIL_ADDRESS=sam@acme.example\nGMAIL_APP_PASSWORD=x\n")
        self.out = []
        store.save([{"domain": "brand.example", "company": "Brand", "status": "drafted", "fit_score": 8,
                     "contacts": [{"name": "Asha Rao", "email": "asha@brand.example"}]}])

    def draft(self, step="E1", **more):
        d = {"domain": "brand.example", "company": "Brand", "contact_name": "Asha Rao", "channel": "email", "step": step,
             "to": "asha@brand.example", "email_status": "published", "subject": "Orders after six" if step == "E1" else "",
             "body": "Hi Asha,\n\nYour support line closes at 6 PM. What happens to orders after that?\n\nSam",
             "facts_used": ["Support closes at 6 PM (https://brand.example/contact)"], "angle": "after hours",
             "send_after_days": {"E2": 4}.get(step, 0), **more}
        name = f"{d['domain']}__asha__{d['channel']}__{step}.json"
        core.write_json(core.drafts("pending") / name, d)
        return name

    def send(self, **k):
        return mailer.send_due(self.out.append, **k)

    def files(self, folder):
        return sorted(p.name for p in core.drafts(folder).glob("*.json"))

    def receive(self, text, sender="asha@brand.example", **headers):
        m = email.message.EmailMessage(policy=email.policy.default)
        m["From"], m["Subject"] = sender, headers.pop("Subject", "Re: Orders after six")
        m["Message-ID"] = headers.pop("Message_ID", "<reply@brand.example>")
        for k, v in headers.items():
            m[k.replace("_", "-")] = v
        m.set_content(text)
        return replies.handle(m, replies.body_text(m))


class Sending(Base):
    def test_nothing_goes_without_approval(self):
        name = self.draft()
        self.send()
        self.assertEqual(self.out, [])
        d = core.read_json(core.drafts("pending") / name)
        core.write_json(core.drafts("scheduled") / name, {**d, "approved": True})   # forged or version 1
        (core.drafts("pending") / name).unlink()
        self.send()
        self.assertEqual(self.out, [])
        self.assertIn("approv", core.read_json(core.drafts("pending") / name)["hold"])

    def test_changed_text_loses_approval(self):
        name = self.draft()
        mailer.approve(name)
        path = core.drafts("scheduled") / name
        core.write_json(path, {**core.read_json(path), "to": "ceo@brand.example"})
        self.send()
        self.assertEqual(self.out, [])
        self.assertEqual(self.files("pending"), [name])

    def test_approved_email_goes_once_with_opt_out(self):
        mailer.approve(self.draft())
        self.send()
        self.now += dt.timedelta(hours=1)
        self.send()
        self.assertEqual(len(self.out), 1)
        self.assertIn("I won't write again", self.out[0].get_content())
        self.assertEqual(store.find("brand.example")["status"], "contacted")

    def test_crash_while_sending_never_sends_twice(self):
        name = self.draft()
        mailer.approve(name)
        path = core.drafts("scheduled") / name
        core.write_json(path, {**core.read_json(path), "sending": "x"})
        self.send()
        self.assertEqual(self.out, [])
        self.assertIn("Sent folder", core.read_json(core.drafts("pending") / name)["hold"])

    def test_broken_connection_is_held_but_bad_login_is_retried(self):
        name = self.draft()
        mailer.approve(name)
        mailer.send_due(mock.Mock(side_effect=smtplib.SMTPAuthenticationError(535, b"no")))
        self.assertEqual(self.files("scheduled"), [name])
        mailer.send_due(mock.Mock(side_effect=ConnectionResetError()))
        self.assertEqual(self.files("pending"), [name])

    def test_refused_address_is_blocked(self):
        mailer.approve(self.draft())
        mailer.send_due(mock.Mock(side_effect=smtplib.SMTPRecipientsRefused({"asha@brand.example": (550, b"no")})))
        self.assertTrue(guard.suppressed("asha@brand.example"))

    def test_follow_up_waits_for_first_email_date_and_reply_check(self):
        two = self.draft("E2")
        mailer.approve(two)
        self.send()
        self.assertEqual(self.out, [])
        mailer.approve(self.draft())
        self.send()
        self.now += dt.timedelta(days=2)
        self.send()
        self.assertEqual(len(self.out), 1)
        self.now += dt.timedelta(days=2)
        self.send(replies_checked=False)
        self.assertEqual(len(self.out), 1)
        self.send()
        self.assertEqual(self.out[1]["Subject"], "Re: Orders after six")
        self.assertEqual(self.out[1]["In-Reply-To"], self.out[0]["Message-ID"])

    def test_hours_weekends_gap_and_ramp(self):
        self.assertEqual(mailer.why_waiting(), "")
        self.assertFalse(mailer.window_open(MONDAY.replace(hour=20)))
        self.assertFalse(mailer.window_open(MONDAY + dt.timedelta(days=5)))
        self.assertEqual(mailer.cap_today(), 5)
        s = mailer.state()
        s["log"] = [{"at": "2026-03-02 10:59:00", "to": "a@b.example", "domain": "b.example", "step": "E1", "id": "x"}]
        self.assertIn("gap", mailer.why_waiting(s))
        self.assertEqual(mailer.cap_today(s, dt.date(2026, 3, 5)), 14)
        self.assertEqual(mailer.cap_today(s, dt.date(2026, 6, 1)), 30)
        s["log"] *= 5
        self.assertIn("limit", mailer.why_waiting(s, MONDAY.replace(hour=15)))

    def test_bounces_and_pause_stop_sending(self):
        s = mailer.state()
        s["log"] = [{"at": "2026-02-02 10:00:00", "to": f"a{i}@b.example", "domain": "b.example", "step": "E1", "id": "x"} for i in range(20)]
        s["bounced"] = ["a1@b.example", "a2@b.example"]
        self.assertIn("bounces", mailer.why_waiting(s))
        mailer.approve(self.draft())
        mailer.pause()
        self.send()
        self.assertEqual(self.out, [])
        self.assertFalse(runs.may_run("john")[0])

    def test_reads_version_1_state(self):
        core.write_json(core.data("work", "send_state.json"),
                        {"sent_today": {"2026-03-02": 4}, "replied": [], "threads": {"brand.example|asha@brand.example": {
                            "subject": "Hello", "last_id": "<1@x>", "refs": ["<1@x>"], "first_sent": "2026-02-20"}}})
        self.assertEqual(mailer.sent_today(mailer.state()), 4)
        mailer.approve(self.draft("E2"))
        self.send()
        self.assertEqual(self.out[0]["Subject"], "Re: Hello")


class Replies(Base):
    def setUp(self):
        super().setUp()
        mailer.approve(self.draft())
        self.send()
        self.draft("E2")

    def test_human_reply_stops_company_and_gets_an_answer(self):
        self.assertEqual(self.receive("Sounds useful. Price?\n\nOn Mon, 2 Mar 2026 Sam <sam@acme.example> wrote:\n> unsubscribe"), "human")
        self.assertEqual(self.files("pending"), [])
        r = replies.needing_draft()[0]
        self.assertEqual(r["text"], "Sounds useful. Price?")
        self.assertIn("support line", r["we_sent"][0]["body"])
        name = self.draft("REPLY", reply_id=r["id"], in_reply_to=r["message_id"], subject=r["subject"])
        self.now = MONDAY.replace(hour=22)                       # answers don't wait for office hours
        mailer.approve(name)
        self.send()
        self.assertEqual(self.out[-1]["In-Reply-To"], "<reply@brand.example>")
        self.assertNotIn("won't write again", self.out[-1].get_content())
        self.assertEqual(replies.all_replies()[0]["status"], "answered")

    def test_opt_out_is_permanent(self):
        self.assertEqual(self.receive("Please remove me from your list"), "opt_out")
        self.assertTrue(guard.suppressed("Asha <ASHA+x@brand.example>"))
        with self.assertRaises(mailer.Refused):
            mailer.approve(self.draft("E3"))
        with self.assertRaises(mailer.Refused):
            mailer.approve(self.draft("REPLY"))

    def test_opt_out_from_another_address_blocks_the_original(self):
        self.receive("Stop emailing me", sender="asha@gmail.com", In_Reply_To=self.out[0]["Message-ID"])
        self.assertTrue(guard.suppressed("asha@brand.example"))
        self.assertTrue(guard.suppressed("asha@gmail.com"))

    def test_out_of_office_keeps_the_sequence(self):
        self.assertEqual(self.receive("Back on Monday", Auto_Submitted="auto-replied"), "auto")
        self.assertEqual(len(self.files("pending")), 1)

    def test_bounce_blocks_the_address_and_delay_does_not(self):
        bounce = dict(sender="mailer-daemon@googlemail.com", X_Failed_Recipients="asha@brand.example")
        self.assertEqual(self.receive("later", Subject="Delivery Status Notification (Delay)", **bounce), "delay")
        self.assertFalse(guard.suppressed("asha@brand.example"))
        self.assertEqual(self.receive("no such user", Subject="Delivery Status Notification (Failure)", **bounce), "bounce")
        self.assertTrue(guard.suppressed("asha@brand.example"))
        self.assertEqual(self.files("pending"), [])

    def test_strangers_are_ignored(self):
        self.assertEqual(self.receive("unsubscribe", sender="someone@gmail.com"), "")
        self.assertEqual(replies.all_replies(), [])

    def test_html_reply(self):
        m = email.message.EmailMessage(policy=email.policy.default)
        m.set_content("<div>Yes please</div><div class=\"gmail_quote\">unsubscribe</div>", subtype="html")
        self.assertEqual(replies.body_text(m).strip(), "Yes please")

    def test_results_need_enough_data(self):
        self.receive("Yes")
        self.assertEqual(learn.results(), [("after hours", 1, 1)])


class Gate(Base):
    def errors(self, **k):
        d = core.read_json(core.drafts("pending") / self.draft(**k))
        return gate.check(d, store.find("brand.example"))

    def test_good_draft_passes(self):
        self.assertEqual(self.errors(), ([], []))

    def test_blocks(self):
        for change, word in (({"body": "Hi {First}, hello"}, "placeholder"), ({"body": "See evil.com/x now"}, "evil.com"),
                             ({"body": "Look at https://evil.example"}, "evil.example"), ({"body": "Pay by wire transfer"}, "payment"),
                             ({"body": "I hope this finds you well"}, "Banned"), ({"email_status": "pattern-guess"}, "guess"),
                             ({"facts_used": []}, "fact"), ({"subject": "Re: our call"}, "pretend"), ({"subject": ""}, "subject"),
                             ({"to": "a@b.example, c@d.example"}, "valid"), ({"body": "word " * 151}, "long")):
            with self.subTest(change):
                self.assertIn(word.lower(), " ".join(self.errors(**change)[0]).lower())

    def test_flags_numbers_without_a_source(self):
        self.assertIn("350", self.errors(body="You have 350 ads. Worth 15 minutes?")[1][0])
        self.assertNotIn("15", self.errors(body="You have 350 ads. Worth 15 minutes?")[1][0])

    def test_do_not_contact(self):
        (core.ROOT / "config").mkdir()
        (core.ROOT / "config" / "do_not_contact.txt").write_text("brand.example # customer\n")
        self.assertTrue(self.errors()[0])
        self.assertTrue(guard.domain_blocked("https://www.shop.brand.example/x"))
        self.assertFalse(guard.domain_blocked("notbrand.example"))


class OptOut(unittest.TestCase):
    def test_clear_requests(self):
        for t in ("STOP", "Unsubscribe", "Hi Sam,\nNo thanks.", "please take me off your list", "Don’t email me again", "remove me",
                  "Not interested", "Stop contacting us", "email mat karo", "कृपया मेल मत भेजिए", "no more emails please"):
            self.assertTrue(guard.is_opt_out(t), t)

    def test_ordinary_replies(self):
        for t in ("No thanks needed, happy to help. Call me", "Can we stop by your office?", "How do customers unsubscribe rate wise?",
                  "Don't email me before Monday", "Not interested in the annual plan, but monthly works", "Yes, send details",
                  "We don't have a stop button on orders"):
            self.assertFalse(guard.is_opt_out(t), t)


class Prospects(Base):
    def test_ingest_merges_and_sets_bad_files_aside(self):
        inbox = core.data("inbox")
        core.write_json(inbox / "a.json", {"company": "Brand", "domain": "https://www.brand.example/x", "vertical": "Clinics",
                                           "contacts": [{"name": "asha rao", "linkedin": "L"}, {"name": "New Person"}],
                                           "signals": [{"id": "LEAD_FORM", "present": True, "evidence": "form"}, {"id": "MADE_UP"}]})
        (inbox / "b.json").write_text("{broken")
        store.ingest()
        r = store.find("brand.example")
        self.assertEqual([c["name"] for c in r["contacts"]], ["asha rao", "New Person"])
        self.assertEqual((r["contacts"][0]["email"], r["status"], len(r["signals"])), ("asha@brand.example", "drafted", 1))
        self.assertTrue((inbox / "invalid" / "b.json").exists())

    def test_score_is_explained_and_rules_apply(self):
        cfg = {"weights": {"META_ADS_LIVE": 3, "LEAD_FORM": 1}, "must_have": [], "exclude": [], "incumbent_tools": []}
        r = {"fit_score": 8, "meta_ads_live": 40, "signals": []}
        self.assertEqual(signals.score(r, cfg)["score"], 7.5)
        self.assertIn("40", signals.score(r, cfg)["reasons"][0])
        self.assertEqual(signals.priority(r, {**cfg, "must_have": ["LEAD_FORM"]}), -1)
        self.assertEqual(signals.priority(r, {**cfg, "exclude": ["META_ADS_LIVE"]}), -1)

    def test_queue_picks_the_best(self):
        store.save([{"domain": f"c{i}.example", "company": str(i), "status": "new", "fit_score": i} for i in range(6)])
        store.prep_ryan()
        self.assertEqual([r["company"] for r in core.read_json(core.data("work", "ryan_queue.json"))], ["5", "4", "3"])
        store.mark_drafted()
        self.assertEqual(store.counts()["new"], 6)

    def test_export_neutralises_formulas(self):
        store.export(core.ROOT / "x.csv", [{"domain": "a.example", "company": "=HYPERLINK(1)", "contacts": []}])
        with open(core.ROOT / "x.csv", encoding="utf-8-sig") as f:
            self.assertEqual(next(csv.DictReader(f))["company"], "'=HYPERLINK(1)")

    def test_run_limits(self):
        for _ in range(6):
            self.assertTrue(runs.may_run("ryan")[0])
            runs.record("ryan")
        self.assertFalse(runs.may_run("ryan")[0])
        self.now += dt.timedelta(days=1)
        self.assertTrue(runs.may_run("ryan")[0])


class Site(Base):
    def test_reads_signals(self):
        page = """<script src="https://cdn.shopify.com/x.js"></script><script>fbq('init')</script><script src="https://connect.facebook.net/en/fbevents.js"></script>
        <a href="https://wa.me/910000000000?text=Hello%20there">chat</a><form><input type="tel" name="phone"></form>
        Open 9 AM to 6 PM. hello@brand.example <a href="tel:+91 00000 00000">call</a>"""
        r = sitecheck.read("brand.example", {"https://brand.example/": page})
        self.assertEqual({s["id"] for s in r["signals"]}, {"META_PIXEL", "WHATSAPP_BUTTON", "LEAD_FORM", "ECOMMERCE"})
        self.assertIn("Hello there", str(r["signals"]))
        self.assertEqual(r["published_emails"][0]["email"], "hello@brand.example")
        self.assertIn("9 AM to 6 PM", r["opening_hours"][0]["fact"])

    def test_newsletter_is_not_a_lead_form(self):
        r = sitecheck.read("b.example", {"https://b.example/": '<form class="newsletter"><input type="email"></form>'})
        self.assertEqual(r["signals"], [])

    def test_refuses_private_addresses(self):
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "::1"):
            with mock.patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", (ip, 0))]), self.assertRaises(sitecheck.Blocked):
                sitecheck.get("http://inside.example/")
        with self.assertRaises(sitecheck.Blocked):
            sitecheck.get("file:///etc/passwd")


class Web(Base):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers.setdefault("Host", f"localhost:{self.port}")
        c.request(method, path, urllib.parse.urlencode(body) if body else None, headers)
        r = c.getresponse()
        text = r.read().decode()
        c.close()
        return r.status, text, urllib.parse.unquote_plus(r.getheader("Location") or "")

    def act(self, name, do, **more):
        d = core.read_json(core.drafts("pending") / name)
        return self.ask("POST", "/draft/" + urllib.parse.quote(name),
                        {"key": dashboard.KEY, "seen": mailer.fingerprint(d), "do": do, "body": d["body"], **more})

    def test_every_page_loads_and_escapes(self):
        self.draft(body="<script>alert(1)</script>", facts_used=['x" onmouseover="a https://a.example/"><b>'])
        for path, _ in dashboard.TABS:
            with mock.patch.object(health, "dns", return_value=[]):
                status, text, _ = self.ask("GET", path)
            self.assertEqual(status, 200, path)
            self.assertNotIn("<script>alert", text)
            self.assertNotIn(".join(", text)
            self.assertNotIn('onmouseover="a', text)

    def test_other_websites_are_refused(self):
        name = self.draft()
        self.assertEqual(self.ask("GET", "/", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/pause", {"key": dashboard.KEY}, Origin="http://evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/pause", {"key": "wrong"})[0], 403)
        self.assertEqual(mailer.state()["paused"], "")
        self.ask("POST", "/draft/..%2F..%2Fx", {"key": dashboard.KEY, "do": "approve"})
        self.assertEqual(self.files("pending"), [name])

    def test_approve_edit_and_learn(self):
        name = self.draft()
        self.assertIn("Approved", self.act(name, "approve", body="Hi Asha, who answers after 6 PM?")[2])
        self.assertIn("who answers", core.read_json(core.drafts("scheduled") / name)["body"])
        learn.write_feedback()
        self.assertIn("who answers", core.data("work", "feedback.md").read_text(encoding="utf-8"))

    def test_stale_page_cannot_approve(self):
        name = self.draft()
        r = self.ask("POST", "/draft/" + name, {"key": dashboard.KEY, "seen": "old", "do": "approve", "body": "x"})
        self.assertIn("changed", r[2])
        self.assertEqual(self.files("scheduled"), [])

    def test_guess_needs_confirmation(self):
        name = self.draft(email_status="pattern-guess")
        self.assertIn("guess", self.act(name, "approve")[2])
        self.assertIn("Approved", self.act(name, "approve", confirm="1")[2])

    def test_rejecting_first_email_takes_follow_ups_with_it(self):
        self.draft("E2")
        self.assertIn("1 follow-up", self.act(self.draft(), "reject", reason="wrong person")[2])
        self.assertEqual(self.files("pending"), [])

    def test_company_page_and_forms(self):
        post = lambda path, **f: self.ask("POST", path, {"key": dashboard.KEY, **f})
        store.edit_contact("brand.example", '"><script>alert(1)</script>', title="CEO")
        self.assertNotIn("<script>alert", self.ask("GET", "/company?d=brand.example")[1])
        self.assertIn("isn’t on your list", self.ask("GET", "/company?d=nope.example")[1])
        self.assertIn("valid", post("/company/brand.example", person="1", name="A B", email="nope")[2])
        self.assertIn("valid", post("/company/brand.example", person="1", name="A B", linkedin="https://evil.example/linkedin.com")[2])
        post("/company/brand.example", person="1", name="A B", email="a@brand.example")
        self.assertEqual(store.find("brand.example")["contacts"][-1]["email_status"], "confirmed")
        self.draft()
        post("/company/brand.example", block="1")
        self.assertTrue(guard.domain_blocked("brand.example"))
        self.assertEqual(self.files("pending"), [])

    def test_answer_a_question(self):
        core.write_json(core.data("questions", "ryan-title.json"), {"from": "Ryan", "question": "What's your title?"})
        self.assertIn("What&#x27;s your title?", self.ask("GET", "/")[1])
        self.assertIn("Write an answer", self.ask("POST", "/question/ryan-title", {"key": dashboard.KEY, "answer": ""})[2])
        self.ask("POST", "/question/ryan-title", {"key": dashboard.KEY, "answer": "Account manager"})
        self.assertIn("Account manager", core.data("work", "answers.md").read_text(encoding="utf-8"))

    def test_linkedin_note_without_a_profile(self):
        name = self.draft("L1", channel="linkedin", to="", subject="")
        self.assertIn("find them on LinkedIn", self.ask("GET", "/review")[1])
        self.assertIn("Marked as sent", self.act(name, "approve", linkedin="https://www.linkedin.com/in/asha")[2])
        self.assertEqual(store.find("brand.example")["contacts"][0]["linkedin"], "https://www.linkedin.com/in/asha")

    def test_take_back(self):
        name = self.draft()
        self.act(name, "approve")
        self.ask("POST", "/unapprove/" + name, {"key": dashboard.KEY})
        self.send()
        self.assertEqual((self.out, self.files("pending")), ([], [name]))


class Files(Base):
    def test_demo_seeds(self):
        demo.seed()
        self.assertEqual(len(dashboard.pending()), 4)
        for path, view in (("today", dashboard.today_page), ("replies", dashboard.replies_page), ("numbers", dashboard.numbers_page)):
            self.assertIn("<h1>", view(), path)

    def test_examples_are_valid(self):
        root = Path(__file__).resolve().parent.parent
        self.assertEqual(json.loads((root / "config/settings.example.json").read_text()), core.DEFAULTS)
        self.assertTrue(set(json.loads((root / "config/signals.example.json").read_text())["weights"]) <= set(signals.CATALOG))
        for agent in runs.AGENTS:
            rules = json.loads((root / f"agents/{agent}/permissions.json").read_text())["permissions"]
            self.assertIn("Read(.env)", rules["deny"])
            self.assertFalse([r for r in rules["allow"] if "scheduled" in r or r in ("Bash", "Edit", "Write", "Bash(python:*)")])
            self.assertEqual(any("data/reviews" in r for r in rules["allow"]), agent == "stan")
            self.assertEqual(any("drafts" in r for r in rules["allow"]), agent == "ryan")

    def test_setup_never_overwrites(self):
        (core.ROOT / "config").mkdir()
        (core.ROOT / "config" / "icp.example.md").write_text("example")
        self.assertEqual(setup.run(), [str(Path("config/icp.md"))])
        (core.ROOT / "config" / "icp.md").write_text("mine")
        self.assertEqual(setup.run(), [])
        self.assertEqual((core.ROOT / "config" / "icp.md").read_text(), "mine")


class Stan(Base):
    """The check between Ryan's draft and you."""

    def judge(self, name, verdict, **more):
        d = core.read_json(core.drafts("pending") / name)
        core.write_json(review.path_for(d), {"verdict": verdict, "note": "Because", "claims": [], **more})
        return d

    def test_queue_names_the_file_to_write(self):
        name = self.draft()
        self.assertEqual(review.prepare(), 1)
        item = core.read_json(core.data("work", "review_queue.json"))[0]
        d = core.read_json(core.drafts("pending") / name)
        self.assertEqual(core.ROOT / item["save_as"], review.path_for(d))
        self.judge(name, "ready")
        self.assertEqual(review.prepare(), 0)

    def test_false_claim_blocks_until_the_text_changes(self):
        name = self.draft()
        d = self.judge(name, "fix", claims=[{"claim": "Closes at 6 PM", "result": "false"}])
        with self.assertRaisesRegex(mailer.Refused, "wrong"):
            mailer.approve(name)
        core.write_json(core.drafts("pending") / name, {**d, "body": d["body"].replace("6 PM", "7 PM")})
        self.assertIsNone(review.get(core.read_json(core.drafts("pending") / name)))
        self.assertIn("Approved", mailer.approve(name))

    def test_a_good_verdict_is_not_an_approval(self):
        self.judge(self.draft(), "ready")
        self.send()
        self.assertEqual(self.out, [])

    def test_broken_verdicts_are_ignored(self):
        name = self.draft()
        for bad in ({"verdict": "approved"}, ["x"], {"verdict": "ready", "claims": "none"}):
            d = core.read_json(core.drafts("pending") / name)
            core.write_json(review.path_for(d), bad)
            self.assertFalse(review.false_claims(d))
        self.assertIn("Brand", dashboard.review_page(name))
        review.path_for(d).write_text("{half")
        self.assertIsNone(review.get(d))

    def test_ryan_gets_one_try(self):
        self.judge(self.draft(), "fix")
        self.assertEqual(store.prep_ryan(0), 1)
        self.assertEqual(core.read_json(core.data("work", "rework_queue.json"))[0]["problem"], "Because")
        self.assertEqual(store.prep_ryan(0), 0)

    def test_order_replies_then_best_then_held(self):
        store.save([{"domain": f"{n}.example", "company": n, "status": "drafted", "fit_score": f} for n, f in (("low", 5), ("top", 9), ("held", 10))])
        names = {n: self.draft(domain=f"{n}.example", to=f"a@{n}.example") for n in ("low", "top", "held")}
        self.judge(names["held"], "drop")
        answer = self.draft("REPLY", domain="low.example", reply_id="x")
        self.assertEqual([n for n, _, _ in review.ordered()], [answer, names["top"], names["low"], names["held"]])


class Team(Base):
    def program(self, code):
        return [sys.executable, "-c", code]

    def test_run_prepares_works_and_files_the_result(self):
        code = ("import json, os, pathlib; r = pathlib.Path(os.environ['STAN_HOME']); assert 'GMAIL_APP_PASSWORD' not in os.environ; "
                "(r / 'data/inbox/new.json').write_text(json.dumps({'company': 'New', 'domain': 'new.example'}))")
        with mock.patch.dict("os.environ", GMAIL_APP_PASSWORD="secret"):
            store.prep_john()
            (core.data("inbox")).mkdir(parents=True, exist_ok=True)
            self.assertEqual(runner.run("john", self.program(code)), "John finished")
        self.assertEqual(store.find("new.example")["status"], "new")
        self.assertEqual(runs.today()["john"], 1)
        self.assertFalse(runner.lock_file("john").exists())

    def test_nothing_to_do_costs_nothing(self):
        self.assertIn("Nothing for Ryan", runner.run("ryan", self.program("raise SystemExit(9)")))
        self.assertIn("No draft", runner.run("stan", self.program("raise SystemExit(9)")))
        self.assertNotIn("ryan", runs.today())

    def test_errors_and_time_limit(self):
        self.assertIn("error", runner.run("john", self.program("raise SystemExit(9)")))
        core.write_json(core.ROOT / "config" / "settings.json", {"run_timeout_minutes": 0.02})
        self.assertIn("stopped after", runner.run("john", self.program("import time; time.sleep(60)")))
        runner.lock_file("john").write_text("1")
        self.assertIn("already", runner.run("john", self.program("")))

    def test_command_uses_the_agents_own_rules(self):
        with mock.patch.object(runner, "claude", return_value="claude"):
            c = runner.command("stan")
        self.assertEqual(c[c.index("--permission-mode") + 1], "dontAsk")
        self.assertTrue(Path(c[c.index("--settings") + 1]).exists())

    def test_schedule_waits_between_runs(self):
        self.assertEqual(list(runner.due()), ["ryan", "stan", "john"])
        runs.record("ryan")
        self.assertEqual(list(runner.due()), ["stan", "john"])
        self.now += dt.timedelta(hours=3, minutes=1)
        self.assertIn("ryan", list(runner.due()))
        mailer.pause()
        self.assertEqual(list(runner.due()), [])

    def test_full_review_page_still_lets_ryan_answer_people(self):
        core.write_json(core.ROOT / "config" / "settings.json", {"pause_john_when_waiting": 1})
        self.draft()
        store.save(store.load() + [{"domain": "c.example", "company": "C", "status": "new", "fit_score": 9}])
        self.assertFalse(runs.before("john")[0])
        self.assertIn("no new company", runs.before("ryan")[1])
        core.write_json(core.data("replies", "r.json"), {"id": "r", "domain": "brand.example", "from": "asha@brand.example",
                                                         "kind": "human", "status": "open", "at": "2026-03-01 10:00", "text": "Price?", "subject": "", "message_id": ""})
        self.assertTrue(runs.before("ryan")[0])
        self.assertEqual(store.find("c.example")["status"], "new")

    def test_long_logs_are_archived_at_an_entry(self):
        path = core.data("work", "john_log.md")
        path.parent.mkdir(parents=True, exist_ok=True)
        whole = "".join(f"## 2026-01-{i:02d}\n{'x' * 900}\n\n" for i in range(1, 29))
        path.write_text(whole)
        runs.shorten("john")
        kept = path.read_text()
        self.assertTrue(kept.startswith("## 2026-01-") and len(kept) <= 12_000)
        self.assertEqual((path.parent / "john_log_archive.md").read_text() + kept, whole)

    def test_questions_are_answered_once_and_remembered(self):
        core.write_json(core.data("questions", "john-size.json"), {"from": "John", "question": "Include small ones?", "why": ""})
        self.assertIn("Include small ones?", brief.text())
        self.assertTrue(questions.answer("john-size", "Yes, from\nthree clinics"))
        self.assertIn("A: Yes, from three clinics", core.data("work", "answers.md").read_text(encoding="utf-8"))
        self.assertEqual(questions.waiting(), [])
        self.assertFalse(questions.answer("../x", "y"))


class Leads(Base):
    def row(self, *people, **more):
        return {"domain": "brand.example", "contacts": [dict(name=n, email=e, email_status=s) for n, e, s in people], **more}

    def test_addresses_follow_the_published_pattern(self):
        r = self.row(("Asha Rao", "asha.rao@brand.example", "published"), ("Dr. Vikram K. Shah", "", ""), ("Madonna", "", ""))
        self.assertEqual(contacts.fill(r), 1)
        self.assertEqual((r["contacts"][1]["email"], r["contacts"][1]["email_status"]), ("vikram.shah@brand.example", "pattern-guess"))
        self.assertEqual(contacts.fill(self.row(("Asha Rao", "", ""), published_emails=[{"email": "info@brand.example"}])), 0)

    def test_two_patterns_or_a_guess_prove_nothing(self):
        self.assertIsNone(contacts.shape(self.row(("Asha Rao", "arao@brand.example", "published"), ("Dev Malik", "dev@brand.example", "published"))))
        self.assertIsNone(contacts.shape(self.row(("Asha Rao", "arao@brand.example", "pattern-guess"))))

    def test_a_guess_never_replaces_a_known_address(self):
        r = self.row(("Asha Rao", "asha@brand.example", "confirmed"))
        store.add_person(r, {"name": "asha rao", "email": "arao@brand.example", "email_status": "pattern-guess", "title": "CEO"})
        self.assertEqual((r["contacts"][0]["email"], r["contacts"][0]["title"]), ("asha@brand.example", "CEO"))

    def test_import(self):
        guard.suppress("stop@gone.example", "asked")
        path = core.ROOT / "leads.csv"
        path.write_text("Company Name;Website;First Name;Last Name;Email Address;Job Title\n"
                        "Acorn;https://www.acorn.example/;Dev;Malik;dev@acorn.example;CEO\n"
                        "Acorn;acorn.example;Meera;Nair;;CMO\nGone;gone.example;A;B;stop@gone.example;\nNone;;;;x@gmail.com;\n", encoding="utf-8")
        done = importer.load_file(path)
        self.assertEqual((done["added"], done["updated"], len(done["skipped"])), (1, 0, 2))
        r = store.find("acorn.example")
        self.assertEqual([c["name"] for c in r["contacts"]], ["Dev Malik", "Meera Nair"])
        self.assertEqual(r["contacts"][0]["email_status"], "imported")
        path.write_text("Colour\nred\n")
        with self.assertRaises(ValueError):
            importer.load_file(path)

    def test_new_address_sends_the_company_back_to_ryan(self):
        store.edit_contact("brand.example", "Vikram Shah", email="v@brand.example")
        self.assertEqual(store.find("brand.example")["only"], ["Email drafts for Vikram Shah"])
        store.prep_ryan()
        store.mark_drafted()                                     # Ryan failed: it stays on the list
        self.assertEqual(store.find("brand.example")["status"], "new")
        store.prep_ryan()
        self.draft(contact_name="Vikram Shah", to="v@brand.example")
        store.mark_drafted()
        self.assertEqual((store.find("brand.example")["status"], store.find("brand.example")["only"]), ("drafted", []))

    def test_only_real_news_is_reported(self):
        def site(ids, pages=("https://brand.example/",), **more):
            return lambda d: {"signals": [{"id": i, "present": True, "evidence": e, "source": s} for i, e, s in ids], "pages_read": list(pages), **more}
        home, jobs = "https://brand.example/", "https://brand.example/careers"
        self.assertEqual(watch.look("brand.example", site([("LEAD_FORM", "form", home)])), [])      # first look
        self.assertEqual(watch.look("brand.example", site([], error="down")), [])
        self.assertEqual(watch.look("brand.example", site([("LEAD_FORM", "form", home), ("HIRING_SALES", "counsellor", jobs)], (home, jobs))), [])
        news = watch.look("brand.example", site([("WHATSAPP_BUTTON", "link", "https://www.brand.example"), ("LEAD_FORM", "form", home)]))
        self.assertEqual([n["what"] for n in news], ["New: WhatsApp button on the site (link)"])
        self.assertIn("WhatsApp button", brief.text())
        self.assertEqual(watch.due(store.load(), 5), [])
        before = signals.priority(store.find("brand.example"))
        self.now += dt.timedelta(days=31)
        self.assertEqual(signals.priority(store.find("brand.example")), before - 1)
        self.assertEqual(watch.due(store.load(), 5), ["brand.example"])

    def test_outcomes_stop_the_sequence_and_never_go_backwards(self):
        mailer.approve(self.draft())
        self.send()
        self.draft("E2")
        dashboard.act_on_company("brand.example", {"outcome": "meeting"})
        self.assertEqual(self.files("pending"), [])
        store.reached("brand.example", "replied")
        self.assertEqual(store.find("brand.example")["status"], "meeting")
        self.assertIn("1 of 1 company answered", dashboard.numbers_page())

    def test_dead_domains_are_refused(self):
        name = self.draft()
        for answers, ok in (({"MX": []}, False), ({"MX": ["0 ."]}, False), ({"MX": ["10 mx.x."]}, True), ({"A": ["1.2.3.4"]}, True), ({"MX": None}, None)):
            core.data("work", "mail_domains.json").unlink(missing_ok=True)
            with mock.patch.object(health, "dns", side_effect=lambda n, k: answers.get(k, [])):
                self.assertIs(health.can_receive("asha@brand.example"), ok, answers)
                if ok is False:
                    with self.assertRaisesRegex(mailer.Refused, "bounce"):
                        mailer.approve(name)

    def test_ad_count_reads_and_rests(self):
        self.assertEqual(ads.read("~1,20,300 results\nStarted running on 3 Mar 2026"), (120300, "3 Mar 2026"))
        self.assertEqual([ads.read(t)[0] for t in ("~1.2K results", "50 results", "No ads match your search", "Log in")], [1200, 50, 0, None])
        blocked = mock.Mock(return_value="Log in")
        for _ in range(4):
            self.assertIsNone(ads.check("Brand", blocked)["meta_ads_live"])
        self.assertEqual(blocked.call_count, 2)

    def test_likely_range(self):
        low, high = learn.likely(2, 20)
        self.assertTrue(0.02 < low < 0.04 and 0.28 < high < 0.32)
        self.assertEqual(learn.likely(0, 0), (0.0, 1.0))


class Quality(Gate):
    def test_same_words_to_another_company(self):
        one = core.read_json(core.drafts("pending") / self.draft())
        self.assertEqual(gate.similar({**one, "domain": "x.example"}, [one]), "Brand")
        self.assertEqual(gate.similar(one, [one]), "")
        self.assertEqual(gate.similar({**one, "domain": "x.example", "body": "Your two new clinics opened in Pune this week, and the booking page still lists one."}, [one]), "")

    def test_booking_link_only_in_answers(self):
        core.write_json(core.ROOT / "config" / "settings.json", {"booking_link": "https://cal.example/sam"})
        text = {"body": "Pick a time: https://cal.example/sam"}
        self.assertIn("cal.example", self.errors(**text)[0][0])
        self.assertEqual(self.errors(step="REPLY", **text)[0], [])

    def test_warns_when_it_is_all_about_us(self):
        self.assertIn("about you", " ".join(self.errors(body="We built our tool and we love our team. I think we can help you.")[1]))


if __name__ == "__main__":
    unittest.main()
