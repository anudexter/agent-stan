"""A working dashboard with invented companies. It uses a temporary folder and sends nothing."""
import datetime as dt
import os
import tempfile


def seed():
    from . import core
    core.write_json(core.ROOT / "config" / "settings.json",
                    {"send_days": list(range(7)), "send_start": "00:00", "send_end": "23:59", "postal_address": "Acme, 1 Sample Road"})
    seen = core.stamp()
    sig = lambda i, e: {"id": i, "present": True, "evidence": e, "source": "https://site.example", "seen": seen}
    firms = [
        ("Lakeview Dental", "lakeview-dental.example", "Dental clinics", 8, 140, "Asha Rao", "Founder",
         [sig("LEAD_FORM", "form asks for a phone or email"), sig("GOOGLE_ADS_TAG", "Google Ads code on the page"), sig("HIRING_SALES", "customer support executive")]),
        ("Northstar Homes", "northstar-homes.example", "Real estate", 9, 260, "Vikram Shah", "Head of Growth",
         [sig("LEAD_FORM", "form asks for a phone or email"), sig("WHATSAPP_BUTTON", "opens with “I am interested”"), sig("FUNDED", "raised a Series A")]),
        ("Brightpath Learning", "brightpath.example", "Online courses", 7, 85, "Meera Nair", "Chief Marketing Officer",
         [sig("META_PIXEL", "pixel code on the page"), sig("CHAT_WIDGET", "Intercom")]),
        ("Copper & Pine", "copperpine.example", "Furniture", 6, 32, "Dev Malik", "Co-founder", [sig("ECOMMERCE", "Shopify")]),
    ]
    status = ["drafted", "drafted", "replied", "new"]
    core.write_json(core.data("prospects.json"), [
        {"company": c, "domain": d, "vertical": v, "fit_score": f, "meta_ads_live": a, "signals": s, "status": st,
         "why_fit": "They pay for traffic, and most visitors leave without filling in the form.", "hooks": [], "found_at": seen, "updated_at": seen,
         "contacts": [{"name": n, "title": t, "email": f"{n.split()[0].lower()}@{d}", "email_status": "published"}]}
        for (c, d, v, f, a, n, t, s), st in zip(firms, status)])

    def draft(i, step, subject, body, facts, days=0, status="published", **more):
        c, d, _, _, _, n, t, _ = firms[i]
        x = {"domain": d, "company": c, "contact_name": n, "contact_title": t, "channel": "email", "step": step, "send_after_days": days,
             "to": f"{n.split()[0].lower()}@{d}", "email_status": status, "subject": subject, "body": body, "facts_used": facts, "angle": "after-hours leads", **more}
        core.write_json(core.drafts("pending") / f"{d}__{core.slug(n)}__email__{step}{'-' + more['reply_id'] if 'reply_id' in more else ''}.json", x)

    draft(0, "E1", "Enquiries after 6 PM",
          "Hi Asha,\n\nLakeview has about 140 ads running, and the contact page says calls are answered 9 AM to 6 PM. Someone who clicks at 9 at night gets a form.\n\n"
          "Most people comparing clinics won't wait until morning.\n\nAcme answers those visitors on WhatsApp straight away and books the slot. Your front desk keeps the calls that need a person.\n\n"
          "What happens today to an enquiry that arrives at night?\n\nSam Lee\nAcme",
          ["About 140 live ads (https://ads.example/lakeview)", "Calls answered 9 AM to 6 PM (https://lakeview-dental.example/contact)"])
    draft(0, "E2", "", "Asha, one detail from your careers page: you're hiring a customer support executive. Would it help if the first answer to every enquiry didn't need one?\n\nSam Lee",
          ["Hiring a customer support executive (https://lakeview-dental.example/careers)"], 4)
    draft(1, "E1", "260 ads, one form", "Hi Vikram,\n\nNorthstar has about 260 ads live, and each lands on the same form. The page says 40% of buyers visit twice.\n\n"
          "What happens to the ones who leave without filling it in?\n\nSam Lee\nAcme", ["About 260 live ads (https://ads.example/northstar)"], status="pattern-guess")
    sent = {"domain": "brightpath.example", "company": "Brightpath Learning", "contact_name": "Meera Nair", "channel": "email", "step": "E1", "to": "meera@brightpath.example",
            "subject": "After “Book a class”", "body": "Hi Meera, what happens after someone taps Book a class at night?", "angle": "after-hours leads", "sent_at": seen}
    core.write_json(core.drafts("sent") / "brightpath.example__meera-nair__email__E1.json", sent)
    day = core.now() - dt.timedelta(days=2)
    core.write_json(core.data("work", "send_state.json"), {
        "threads": {"brightpath.example|meera@brightpath.example": {"subject": sent["subject"], "last_id": "<1@demo>", "refs": ["<1@demo>"], "first_sent": day.date().isoformat()}},
        "replied": ["brightpath.example"], "bounced": [], "paused": "",
        "log": [{"at": day.strftime("%Y-%m-%d %H:%M:%S"), "to": sent["to"], "domain": sent["domain"], "step": "E1", "angle": sent["angle"], "id": "<1@demo>"}]})
    core.write_json(core.data("replies", "demo-reply.json"), {"id": "demo-reply", "domain": "brightpath.example", "from": "meera@brightpath.example", "kind": "human", "at": seen,
                    "subject": "Re: After “Book a class”", "text": "Nothing until the next morning, honestly. Can you show me how this would work for us?", "message_id": "<2@demo>", "status": "open"})
    draft(2, "REPLY", "Re: After “Book a class”", "Hi Meera,\n\nThanks for the straight answer. I can show you on your own booking page. Would Tuesday at 11 AM or Wednesday at 4 PM suit you?\n\nSam Lee",
          [], reply_id="demo-reply", in_reply_to="<2@demo>")
    extras(sig)


def extras(sig):
    """Stan's verdicts, a question and something new on a site."""
    from . import core, review, store
    verdicts = {
        "Lakeview Dental": ("ready", "Both facts are on their pages today, and the question follows from them.",
                            [("About 140 live ads", "true", "https://ads.example/lakeview"), ("Calls answered 9 AM to 6 PM", "true", "https://lakeview-dental.example/contact")]),
        "Northstar Homes": ("fix", "The ad count holds up. The page doesn’t say 40% of buyers visit twice, so that line has to go.",
                            [("About 260 live ads", "true", "https://ads.example/northstar"), ("40% of buyers visit twice", "false", "https://northstar-homes.example")]),
    }
    for _, d in review.pending():
        if d["step"] == "E1" and d["company"] in verdicts:
            verdict, note, claims = verdicts[d["company"]]
            core.write_json(review.path_for(d), {"verdict": verdict, "note": note,
                                                 "claims": [{"claim": c, "result": r, "source": s} for c, r, s in claims]})
    core.write_json(core.data("questions", "john-smaller-clinics.json"), {
        "from": "John", "question": "Should I include dental groups with fewer than five clinics?",
        "why": "I found nine that advertise a lot but are small"})
    rows = store.load()
    rows[3]["signals"].append(sig("WHATSAPP_BUTTON", "link on the page"))
    rows[3]["changes"] = [{"at": core.stamp(), "what": "New: WhatsApp button on the site (link on the page)", "source": "https://copperpine.example"}]
    rows[2]["reached"] = {"replied": core.stamp()}
    store.save(rows)
    for agent, text in (("john", "John finished"), ("ryan", "Ryan finished"), ("stan", "Stan finished")):
        core.write_json(core.data("work", f"{agent}_said.json"), {"at": core.stamp(), "text": text})
    core.write_json(core.data("work", "runs.json"), {"day": core.now().date().isoformat(), "john": 2, "ryan": 1, "stan": 2})


def run(port=8766, open_browser=True):
    import webbrowser
    with tempfile.TemporaryDirectory(prefix="stan-demo-", ignore_cleanup_errors=True) as home:
        os.environ["STAN_HOME"] = home
        from . import core, dashboard
        from pathlib import Path
        core.ROOT = Path(home).resolve()
        seed()
        dashboard.DEMO = True
        opened = (lambda: webbrowser.open(f"http://localhost:{port}")) if open_browser else None
        dashboard.serve(port, transport=lambda message: None, ready=opened)
    return 0
