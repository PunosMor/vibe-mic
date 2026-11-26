---
description: Show the Claude subscription quota (5-hour and weekly limits) on the Vibe Mic board by adding the status line
---

Set up the Vibe Mic status line for the user. It forwards the Claude subscription quota (Pro/Max plans; it does nothing for API keys or relays) to the Vibe Mic board, and shows a short line like `Opus | 5h 23% | week 41%` in the terminal.

1. Check that `~/.claude/vibe-mic/statusline.py` exists (the plugin's hook copies it there when a session starts). If it is missing, tell the user to start a new Claude Code session once and run this command again, and stop.
2. Read the user's `~/.claude/settings.json` (create it with `{}` if it does not exist).
3. If it already has a `statusLine` entry that is not the Vibe Mic one, show it to the user and ask before replacing it. Do not replace it without a yes.
4. Set this entry, keeping every other setting as it is:

```json
"statusLine": {
  "type": "command",
  "command": "py -3 ~/.claude/vibe-mic/statusline.py 2>/dev/null || python3 ~/.claude/vibe-mic/statusline.py",
  "refreshInterval": 60
}
```

5. Tell the user, in the language they use with you:
   - the status line starts with their next Claude Code session;
   - it only has quota numbers for Claude Pro/Max subscribers signed in with their Claude account, and it runs in the terminal version of Claude Code (the desktop app shows its own usage ring instead);
   - the board's quota card then shows the 5-hour and weekly percentages.
