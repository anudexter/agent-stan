# Contributing

Bug reports, ideas and pull requests are welcome.

- **Found a bug?** Open an issue with what you did, what happened and your operating system. Remove names, email addresses and anything from `.env` first.
- **Good first changes:** a new buying signal in `stan/signals.py`, a tool or platform the site reader should recognise in `stan/sitecheck.py`, or opt-out phrases in your language in `stan/guard.py`.
- **Before a pull request:** run `python -m unittest`. Changes to sending, approval, opt-outs or agent permissions need a test.
- **Use invented people and `.example` domains** in tests and docs.
- **Two rules won't change:** nothing is sent without a person's approval, and an opt-out is permanent.
