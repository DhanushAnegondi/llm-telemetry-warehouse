#!/bin/sh
# Rebuild docs/figures: stack.png (stack-diagram) and five internal figures (SVG -> PNG).
# Needs: uv, network for Playwright's Chromium. SKILL = the stack-diagram skill folder.
set -eu
cd "$(dirname "$0")"
SKILL=${SKILL:-/home/user/Downloads/Vertical/.claude/skills/stack-diagram}
python3 src/stack.py "$SKILL" src/stack.draft.html
python3 "$SKILL/scripts/build.py" src/stack.draft.html src/icons src/stack.html \
  --fonts "$SKILL/assets/fonts"
python3 src/internal.py .
uv run --no-project --with playwright==1.65.2 python render.py "$SKILL/assets/fonts"
rm -f src/stack.html
