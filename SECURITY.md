# Security notes

SN Desk is a **single-user, local** application.

* It listens on `127.0.0.1` only and **refuses to start** on any other address unless you set
  `[app] allow_remote = true`. There is **no login**, so never expose it to a network or the internet.
* Requests are checked for a local `Host` header, same-origin `Origin` and `Sec-Fetch-Site`, so other web pages
  open in your browser cannot send commands (such as paper orders) to the terminal. A strict
  Content-Security-Policy stops the UI from loading anything from other sites.
* API keys live in `config.toml` (git-ignored). Keep it private and never commit it. Keys can also be set as
  environment variables, for example `SNDESK__KEYS__FINNHUB=...`.
* **Plugins run arbitrary Python.** Every `.py` file in `plugins/` is executed on start-up. Only install plugins you
  have read and trust.
* `data/` holds your database, cache, logs and reports. It is git-ignored. Do not publish it.

## Reporting a problem

Please open a GitHub issue, or use GitHub's "Report a vulnerability" feature on the repository if it is enabled.
Do not include API keys or personal data in a report.
