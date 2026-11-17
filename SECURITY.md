# Security

Token Ledger is built to be safe to run on sensitive usage data.

* **Local only.** The code makes no network connections and sends no telemetry. It uses the Python standard library only, with no third party dependencies to audit.
* **No code execution.** Input is parsed as CSV or JSON. Nothing from an input file is evaluated or run.
* **Safe output.** The HTML report escapes every value taken from the input, contains no scripts and loads nothing external. CSV output neutralises cells that begin with `=`, `+`, `-` or `@`, which spreadsheets would otherwise treat as formulas.
* **Strict input handling.** Non-finite numbers, negative token counts and inconsistent cache counts are rejected, and rows that cannot be read are counted and reported, not guessed.

To check the first claim yourself, search the package for imports of `socket`, `urllib`, `http`, `requests` and `subprocess`. None appear.

Report a vulnerability privately through the contact on [andmaverick.com](https://www.andmaverick.com).
