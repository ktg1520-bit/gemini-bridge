#!/bin/sh
# Review staged changes with Gemini before a commit.
# Use by hand, or call it from .git/hooks/pre-commit. It never blocks the commit.
set -u
BRIDGE="${GEMINI_BRIDGE:-python3 ask_gemini.py}"
DIFF=$(git diff --cached)
[ -z "$DIFF" ] && { echo "Nothing staged."; exit 0; }
printf '%s\n' "$DIFF" | $BRIDGE --role reviewer - || echo "gemini-bridge: review skipped (exit $?)" >&2
exit 0
