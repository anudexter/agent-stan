# Agent Stan

[![Tests](https://github.com/anudexter/agent-stan/actions/workflows/tests.yml/badge.svg)](https://github.com/anudexter/agent-stan/actions/workflows/tests.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-1d6b4f)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-1d6b4f)

**A free, open-source AI sales team that checks its own facts before you hit send.**

**John** finds companies worth talking to. **Ryan** writes to them. **Stan** opens the sources and checks every claim. You approve, and only then does anything go out.

![Demo: Stan catches a made-up claim, and you approve a checked one](docs/demo.gif)

- **Facts get checked.** Every claim is marked confirmed, wrong or not confirmed, and a wrong one blocks the message.
- **Yours.** It runs on your own computer, and your prospect list, drafts and replies are stored there as plain files. Only what an agent is working on goes to Claude.
- **No extra subscriptions.** It uses the [Claude Code](https://claude.com/claude-code) plan you already have. No sales database or separate AI key needed.
- **Any business.** Describe what you sell and who buys it in one text file. Works for software, agencies, clinics, property, education, shops and more.

## Try it in a minute

You need Python 3.11 or newer. The demo uses invented companies, needs no account and sends nothing.

```bash
git clone https://github.com/anudexter/agent-stan
cd agent-stan
python -m stan demo
```

On Windows you can also [download the ZIP](https://github.com/anudexter/agent-stan/archive/refs/heads/main.zip) and double-click `Try the demo.cmd`.

If you find it useful, a star helps other people find it.

## How it works

```mermaid
flowchart LR
  A[John finds] --> B[Score by signals]
  B --> C[Ryan writes]
  C --> D[Stan checks]
  D -->|Sent back once| C
  D --> E{You approve}
  E --> F[Email, inside your limits]
  E --> G[WhatsApp or LinkedIn]
  F --> H[Replies]
  H -->|A person answers| C
  H -->|Stop| I[Never contacted again]
```

| | What happens |
|---|---|
| **Find** | John searches the web and reads each company's site for buying signals. You can also import a CSV |
| **Score** | You choose the signals and their weights. Every score shows the evidence behind it |
| **Watch** | Sites on your list are read again every two weeks, without using AI. Something new moves the company up, and gives Ryan a reason to write now |
| **Write** | Ryan drafts a four-step email sequence, a LinkedIn note or a WhatsApp message, each from a sourced fact |
| **Check** | Stan opens the sources and marks each claim confirmed, wrong or not confirmed. A wrong claim blocks the message. Plain code also blocks blanks, guessed addresses, outside links and domains that can't receive email |
| **Approve** | You see one draft at a time, best companies first: `A` approves, `R` rejects, `J` and `K` move |
| **Send** | Only in your office hours, with a gap between emails and a daily limit that rises slowly |
| **Reply** | A reply stops the sequence at that company, and Ryan drafts an answer. A request to stop blocks the address for good |
| **Learn** | Ryan reads your edits and rejections before he writes again. If an agent needs to know something, it asks you once and remembers the answer |
| **Measure** | Found, contacted, answered, meeting, won. Rates by angle come with a likely range, so three lucky replies don't look like a winner |

## What keeps it safe

- **Your approval is tied to the exact text.** If the recipient, subject or message changes afterwards, it comes back to you.
- **Stan can hold a draft back, but he can't approve or send one.** His verdict is tied to the exact text too.
- **No email is sent twice.** If the app stops or loses its connection while sending, that email is held for you to check.
- **Follow-ups wait when replies can't be checked**, so nobody who answered gets chased.
- **Too many bounces stop sending.** So does the Pause button.
- **The agents have few permissions.** They can't read your passwords file, approve a draft or run other commands. The rules are in `agents/*/permissions.json`.
- **The dashboard works only on your own computer.** Other websites can't use it.

## Set up

You need a Claude plan that includes Claude Code.

**Windows:** double-click `Setup (run once).cmd`. It installs what's missing and starts Agent Stan whenever you sign in.

**Mac or Linux:** install Python 3.11+ and Claude Code, sign in to Claude Code once, then:

```bash
python3 -m stan init
python3 -m stan start
```

Then:

1. Fill in `config/icp.md` (your product and customers) and `config/sender.md` (your signature).
2. Put your Gmail address and an [app password](https://support.google.com/accounts/answer/185833) in `.env`. WhatsApp is optional.
3. Outside India, set `timezone` and `ads_country` in `config/settings.json`.
4. Run `python -m stan doctor`, then open <http://localhost:8765>.

Or open the folder in Claude Code and say **"Set this up for me"**. Later, ask it **"What needs me today?"**

### Settings
| File | What it controls |
|---|---|
| `config/icp.md` | Your product and ideal customer. Stan checks product claims against it |
| `config/signals.json` | Signal weights, plus which are required or excluded |
| `config/settings.json` | Sending hours, limits, opt-out line, booking link, how often each agent runs |
| `config/do_not_contact.txt` | People and companies never to write to |
| `agents/ryan/PLAYBOOK.md` | How Ryan writes |

### Commands
| Command | What it does |
|---|---|
| `python -m stan start` | Opens the dashboard and keeps the agents working |
| `python -m stan brief` | Shows what needs you |
| `python -m stan run john` | Runs one agent now (`john`, `ryan` or `stan`) |
| `python -m stan import leads.csv` | Adds your own leads |
| `python -m stan export list.csv` | Saves the prospect list |
| `python -m stan profile brand.com` | Reads a site for signals |
| `python -m stan never-contact brand.com` | Blocks an address or a company |
| `python -m stan pause` / `resume` | Stops or restarts everything |
| `python -m stan doctor` | Checks that everything is ready, including your domain's SPF and DMARC |

### Google Sheet sync (optional)
In your sheet, open Extensions > Apps Script and paste in `tools/google_sheet_sync.gs`. Change `TOKEN` to a long random string and deploy it as a web app. Then add the address and token to `.env` as `GSHEET_WEBHOOK` and `GSHEET_TOKEN`. The token is what protects your sheet, so keep it private.

## Upgrading

Back up your folder first. Replace the program files and keep your own `data` and `config` folders and `.env`, then run setup again. It removes the old Windows tasks. Prospects, drafts and email threads carry over. Emails approved in version 1 come back for a second approval, because it didn't record what you approved.

## Good to know

- This is a new project. Start with a few drafts, and [open an issue](https://github.com/anudexter/agent-stan/issues) if something breaks.
- Your computer must be on. Each run uses your Claude plan's allowance, and there are daily limits for each agent.
- John stops searching when 30 drafts are waiting for you.
- Stan is an AI and can be wrong. Open the source before you approve a claim that matters.
- Meta often blocks automated ad counts. When that happens the count is left out, never shown as zero.
- An address worked out from a company's published pattern is a guess. It stays blocked until you confirm it.
- The agents don't log in to LinkedIn. You send those notes yourself.
- Send from a separate business domain, not your main one.
- You are the sender. Follow the privacy, anti-spam and platform rules where you and your contacts are. This isn't legal advice.

## For developers

The app uses only Python's standard library. Playwright is needed for the ad count, and `tzdata` for time zones on Windows. Run the tests with `python -m unittest`.

```
stan/      the app: store, signals, watch, review, gate, mailer, replies, runner, dashboard
agents/    instructions and permissions for John, Ryan and Stan
config/    example settings; your own copies stay out of git
tools/     Google Sheet script
tests/     automated tests
```

Ideas and fixes are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

[MIT](LICENSE). Use it in your business, change it, and share it.
