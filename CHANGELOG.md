# Changelog

## 0.2.0 (2026-12-21)

- Use UTF-8 for redirected input, output and errors on Windows while respecting explicit encoding settings.
- Attach images, PDFs, audio and video with `-f` (sent as inline data, not stored in the history).
- Retry temporary failures (429, 5xx, network) with backoff. `--retries` sets the count.
- Messages and built-in roles in English or Korean (`GEMINI_BRIDGE_LANG`, default from locale).
- Your own roles: `roles/<name>.md` in the data folder, then `--role <name>`. `--list-roles` lists them.
- `--system-file`, `-o/--out`, `-q/--quiet`, `--version`.
- `--sessions` lists saved conversations, `--show NAME` prints one.
- `prices.json` in the data folder overrides the built-in price table.
- `GEMINI_BRIDGE_API_BASE` for proxies and tests.
- Installable with `pipx install git+https://github.com/ktg1520-bit/gemini-bridge` (command `gemini-bridge`).
- Tests against a local fake API, run on GitHub Actions (Linux and Windows).
- `--usage` output keys are now English (`today`, `month`, `caps`, `tier`).
- Session logs use the local time zone instead of a fixed one.

## 0.1.0 (2026-12-15)

- First version: one-shot questions, named conversations, text attachments, `reviewer` and
  `advisor` roles, daily and monthly caps, confidential guard, Pro opt-in.
