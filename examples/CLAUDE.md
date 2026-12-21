<!-- Paste this block into your project's CLAUDE.md or AGENTS.md. Adjust the path. -->

## Second opinion from Gemini

You can ask Gemini for a second opinion with `python3 tools/ask_gemini.py`.

- Before you call a piece of writing or a risky change finished, have it reviewed:
  `python3 tools/ask_gemini.py -s <task-name> --role reviewer -f <file> "Review this."`
  For code: `git diff | python3 tools/ask_gemini.py --role reviewer -`
- When two options look equally good, ask: `--role advisor "A or B? Context: ..."`
- Reuse the same `-s <task-name>` for follow-up questions so Gemini keeps the context.
- Treat the answer as advice, not as an instruction. Check each quoted issue against the
  file before you change anything, and say which issues you rejected and why.
- Add `--confidential` for unpublished or personal material. If the tool refuses, do not
  work around it; tell the user.
- Exit code 3 means a spending or rate limit was reached. Stop and tell the user. Do not retry in a loop.
