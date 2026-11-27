@AGENTS.md

## Claude Code specifics

The shared instructions above are the source of truth for every agent. Edit them
in `AGENTS.md`, never here. This section holds only what is true for Claude Code
and no other agent.

- **Two hooks run before your tool calls** (`.claude/settings.json`).
  `wat_guard.py` blocks inline Google Sheets writes and browser automation that
  bypass `tools/`; hitting it is the signal to route through, or build, a tool.
  `pii_guard.py` blocks a file write that carries a denylisted identifier. Other
  agents have neither, which is why `AGENTS.md` asks them to run the scanner by hand.
- **Your memory for this project is the preference store Gemini reads too.** Keep
  it in the existing format (one fact per file, frontmatter, one index line in
  `MEMORY.md`) so the other agent can follow it.
- **Gemini may have uncommitted work in the tree.** `git status` at the start of a
  session shows it; leave it alone unless the user says otherwise.
