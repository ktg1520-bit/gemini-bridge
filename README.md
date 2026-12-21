# gemini-bridge

[![test](https://github.com/ktg1520-bit/gemini-bridge/actions/workflows/test.yml/badge.svg)](https://github.com/ktg1520-bit/gemini-bridge/actions/workflows/test.yml)
![python](https://img.shields.io/badge/python-3.9%2B-blue)
![dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
[한국어](README.ko.md)

**Give your coding agent a second opinion.** `gemini-bridge` is one Python file that lets
Claude Code, Codex, or you ask the Gemini API a question from the shell. No packages to
install, no SDK, no server.

```bash
git diff | python3 ask_gemini.py --role reviewer -
```

Example output:

```text
"if user.id == None:" compares with ==. Use "is None".
"except Exception: pass" hides the failure. Log it or re-raise.

[gemini-bridge] gemini-3.5-flash · in 1,204 / out 310 tokens · $0.0046 at paid prices · 3.1s
```

## Why

An agent that reviews its own work tends to agree with itself. Asking a model from a
different vendor catches different mistakes. Agents are also careless with other people's
money and data, so this tool has guard rails built in:

- **Spending caps.** A daily request cap and a monthly estimated-cost cap, checked before
  every call. An agent stuck in a loop stops at the cap, not at your credit limit.
- **Confidential guard.** Input marked `--confidential` is never sent with a free-tier key,
  whose input Google may use to improve its products.
- **Pro models are opt-in.** Expensive models need `--allow-pro`.
- **Evidence-first reviewer.** The built-in `reviewer` role must quote the original text
  for every issue, which cuts down on invented complaints.
- **Clear exit codes.** An agent can tell "limit reached" (3) from "API error" (4).

## Install

Copy one file. That is the whole install.

```bash
curl -O https://raw.githubusercontent.com/ktg1520-bit/gemini-bridge/main/ask_gemini.py
export GEMINI_API_KEY=...   # free key from https://aistudio.google.com/apikey
python3 ask_gemini.py "Say hello"
```

Or install it as a command:

```bash
pipx install git+https://github.com/ktg1520-bit/gemini-bridge
gemini-bridge "Say hello"
```

Python 3.9 or newer. Works on Linux, macOS and Windows.

## Use

```bash
# One question
python3 ask_gemini.py "Which title is better? A: ... B: ..."

# A named conversation that remembers earlier turns
python3 ask_gemini.py -s pricing --role advisor "Should the app be free with ads, or $3?"
python3 ask_gemini.py -s pricing "And if most users are students?"

# Attach files: text, images, PDF, audio, video
python3 ask_gemini.py -f draft.md --role reviewer "Review this draft"
python3 ask_gemini.py -f screenshot.png "What looks broken in this layout?"

# Pipe anything in
git diff | python3 ask_gemini.py --role reviewer -

# JSON out, answer saved to a file, no status line
python3 ask_gemini.py --json -q -o result.json "List three risks as a JSON array"

# Housekeeping
python3 ask_gemini.py --usage        # today's and this month's usage against the caps
python3 ask_gemini.py --sessions     # saved conversations
python3 ask_gemini.py --show pricing # readable log of one conversation
python3 ask_gemini.py --list-models  # models your key can use
```

### Roles

| Role | What it does |
|---|---|
| `reviewer` | Finds problems. Must quote the original for each one. Says "No issues" if there are none. |
| `advisor` | Conclusion first, two or three reasons, one counter-argument you may have missed. |
| your own | Put `roles/<name>.md` in the data folder and use `--role <name>`. |

`--system "..."` and `--system-file path` set the instruction directly. A named
conversation keeps its instruction for later turns.

### Use it from an agent

Tell your agent the tool exists. Ready-made snippets are in [`examples/`](examples):

- [`examples/CLAUDE.md`](examples/CLAUDE.md): a block to paste into `CLAUDE.md` or `AGENTS.md`
- [`examples/claude-skill/SKILL.md`](examples/claude-skill/SKILL.md): a Claude Code skill
- [`examples/review-diff.sh`](examples/review-diff.sh): review staged changes before a commit

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | none | AI Studio key. If unset, read from `GEMINI_KEY_FILE` (default `.key` in the data folder) |
| `GEMINI_BRIDGE_TIER` | `free` | `free` refuses `--confidential` input. Set `paid` for a billed key |
| `GEMINI_BRIDGE_MODEL` | `gemini-3.5-flash` | Default model |
| `GEMINI_BRIDGE_HOME` | script folder, or `~/.gemini-bridge` when installed | Data folder: `usage.json`, `sessions/`, `roles/`, `prices.json` |
| `GEMINI_BRIDGE_DAILY_REQ` | `200` | Requests allowed per day |
| `GEMINI_BRIDGE_MONTHLY_USD` | `5` | Estimated spend allowed per month, in USD |
| `GEMINI_BRIDGE_LANG` | from locale | `en` or `ko`: language of messages and built-in roles |
| `GEMINI_BRIDGE_API_BASE` | Google's API | Base URL, for proxies and tests |

Exit codes: `0` ok, `2` usage or configuration error, `3` limit reached (our cap or
Google's 429), `4` API error. Temporary failures (429, 5xx, network) are retried twice;
change that with `--retries`.

### About the cost numbers

Cost is an estimate from token counts and the price table in the script, checked on
2026-12-14. Prices change. To correct or add a model, put a `prices.json` in the data folder:

```json
{"gemini-3.5-flash": [1.5, 9.0]}
```

Values are USD per million tokens, input then output. Unknown models are counted at a
high price on purpose. On a free key nothing is billed; the number shows what the same
calls would cost on a paid key.

## Privacy

- Your key stays in an environment variable or a local `.key` file. `.gitignore` covers it.
- Conversations are saved only on your disk, in `sessions/`. Attached images and documents
  are sent but not stored in the history, only their file names.
- Nothing is sent anywhere except the Gemini API.

## Develop

```bash
python3 -m unittest discover -s tests -v
```

The tests run against a local fake API, so they need no key and no network.
Issues and pull requests are welcome. See [CHANGELOG.md](CHANGELOG.md).

## License

MIT
