"""Claude Code status line: show the Claude subscription quota, and send it to the Vibe Mic board.

Claude Code runs the status line command with the session as JSON on stdin. For Claude
Pro/Max subscribers it includes rate_limits (https://code.claude.com/docs/en/statusline):

    "rate_limits": {"five_hour": {"used_percentage": 23.5, "resets_at": 1738425600},
                    "seven_day": {"used_percentage": 41.2, "resets_at": 1738857600}}

They become 'PLAN five_pct five_reset_min week_pct week_reset_min' for the board's quota
card. Whatever is printed becomes the status line text in the terminal.

Installed by the plugin at ~/.claude/vibe-mic/statusline.py; add it in ~/.claude/settings.json:

    "statusLine": {"type": "command", "refreshInterval": 60,
                   "command": "py -3 ~/.claude/vibe-mic/statusline.py 2>/dev/null || python3 ~/.claude/vibe-mic/statusline.py"}
"""

import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vibe_mic_serial  # noqa: E402

STAMP = os.path.join(tempfile.gettempdir(), "vibe_mic_plan_stamp.txt")
RESEND_S = 120  # resend unchanged numbers now and then (the board may have restarted)


def window(limits, key):
    """(percent used, minutes until reset); -1 for anything unknown."""
    data = limits.get(key) or {}
    pct = data.get("used_percentage")
    resets = data.get("resets_at")
    minutes = int(max(0, resets - time.time()) // 60) if isinstance(resets, (int, float)) else -1
    return (float(pct) if isinstance(pct, (int, float)) else -1.0), minutes


def maybe_send(line):
    """Send when the percentages change, or every RESEND_S seconds."""
    key = " ".join(line.split()[i] for i in (1, 3))  # the two percentages
    try:
        with open(STAMP, encoding="utf-8") as stamp:
            last_key, last_time = stamp.read().split("|")
        if last_key == key and time.time() - float(last_time) < RESEND_S:
            return
    except (OSError, ValueError):
        pass
    if vibe_mic_serial.send([line]):
        try:
            with open(STAMP, "w", encoding="utf-8") as stamp:
                stamp.write(f"{key}|{time.time()}")
        except OSError:
            pass


def main():
    try:
        session = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    except ValueError:
        session = {}
    model = ((session.get("model") or {}).get("display_name")) or "Claude"
    limits = session.get("rate_limits") or {}
    parts = [model]
    if limits.get("five_hour") or limits.get("seven_day"):
        five, five_reset = window(limits, "five_hour")
        week, week_reset = window(limits, "seven_day")
        try:
            maybe_send(f"PLAN {five:.1f} {five_reset} {week:.1f} {week_reset}")
        except Exception:
            pass
        if five >= 0:
            parts.append(f"5h {five:.0f}%")
        if week >= 0:
            parts.append(f"week {week:.0f}%")
    sys.stdout.write(" | ".join(parts) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
