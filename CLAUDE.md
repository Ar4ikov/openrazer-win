@AGENTS.md

## Notes for Claude Code

- The skills in `.claude/skills/` load on their own when a task matches; the table at the end of
  `AGENTS.md` says which one covers what. Invoke the matching one before starting.
- Inside a heredoc, the Bash tool turns `\\` into `\`. Write scripts and patches with the Write
  tool, not with `cat <<EOF`.
- Shell commands that build paths with Cyrillic or other non-ASCII text break under Windows
  PowerShell 5.1; prefer Bash or Python for those.
- Long cargo builds (Studio release, clippy on a cold target) take several minutes: run them in
  the background instead of waiting on a foreground timeout.
