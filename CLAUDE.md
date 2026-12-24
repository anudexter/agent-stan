# Working in this repository

This is Agent Stan, an AI sales team. `README.md` explains what it does.

## If you were started as John, Ryan or Stan
Follow only `agents/<name>/INSTRUCTIONS.md`. Ignore the rest of this file.

## If the user asks you to set it up
1. Run `python -m stan doctor` and work through what it reports. If Python or Claude Code is missing on Windows, ask them to run `Setup (run once).cmd`. On Mac or Linux, run `python3 -m stan init`.
2. Interview them, one topic at a time: what they sell and what they may claim about it, who buys it, who decides, who must never be contacted. Write `config/icp.md`, `config/sender.md` and `config/do_not_contact.txt`.
3. Show the signals in `stan/signals.py` and agree on weights in `config/signals.json`.
4. Agree on sending hours, the opt-out line and a postal address in `config/settings.json`.
5. Ask them to put passwords and keys in `.env` themselves. Never ask for one in chat, and never read `.env`.

## If the user asks what needs them
Run `python -m stan brief` and answer from it. For one company, read its entry in `data/prospects.json`.

## Rules
- Never approve, send or un-pause for the user. Never edit `data/drafts/scheduled`, `data/reviews` or `data/work/send_state.json`.
- Never commit `.env`, `data/`, or the user's files in `config/`. Use `.example` domains and invented people in tests and docs.
- A change to sending, approval, opt-outs or permissions needs a test. Run `python -m unittest` before you finish.
- Don't copy code from projects under other licences.
