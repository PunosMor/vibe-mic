"""Claude Code hook: push the agent's status to the Vibe Mic board.

Claude Code runs this for each hook event (see ../hooks/hooks.json) and passes the event as
JSON on stdin. It becomes a line or two for the board's USB serial port, e.g.

    STATE working 写代码|voice_ui.cpp
    STATE waiting 执行命令|
    STATE done

The board shows a human-level action (读文件, 写代码, 编译构建...) rather than raw commands.
Standard library only; never prints to stdout (UserPromptSubmit would add it to the
conversation) and always exits 0, so a missing board never blocks Claude Code.

Optional relay quota: ~/.claude/vibe-mic/config.json (or the older ~/.claude/hooks/vibe_mic.json)
with {"quota_url": "https://.../v1/usage", "quota_key": "..."} for a sub2api-style relay.
Claude subscription quota comes from the status line instead (statusline.py).
"""

import datetime
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vibe_mic_serial  # noqa: E402

CLAUDE_DIR = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
# A fixed place for the status line script: the plugin's own folder changes with each version.
STABLE_DIR = os.path.join(CLAUDE_DIR, "vibe-mic")
CONFIG_PATHS = (os.path.join(STABLE_DIR, "config.json"), os.path.join(CLAUDE_DIR, "hooks", "vibe_mic.json"))


# --- What the board can draw --------------------------------------------------
CJK_PUNCTUATION = set("，。！？：；、（）《》“”‘’—…·【】～")


def board_can_draw(ch):
    """True for characters in the board's body font: ASCII plus GB2312 level-1 hanzi."""
    if 32 <= ord(ch) < 127:
        return True
    if ch in CJK_PUNCTUATION:
        return True
    try:
        code = ch.encode("gb2312")
    except UnicodeEncodeError:
        return False
    return len(code) == 2 and 0xB0 <= code[0] <= 0xD7


def clean(text, limit=60):
    """One line the board can draw: no separators, unknown characters dropped."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    text = "".join(ch for ch in text if ch != "|" and board_can_draw(ch))
    return text[:limit]


def short_path(value):
    return os.path.basename(str(value or "").rstrip("/\\"))


# --- Events -> board lines ------------------------------------------------------
# What the agent is doing, at the level a person cares about: (action, what it acts on).
BASH_KINDS = (
    (r"\b(pytest|jest|vitest|mocha|unittest|go test|cargo test|npm (run )?test|pnpm test|yarn test)\b", "运行测试"),
    (r"\b(build|compile|make|cmake|tsc|webpack|vite build|arduino-cli|gradle|mvn)\b", "编译构建"),
    (r"\bgit (commit|push|merge|rebase|tag)\b", "提交代码"),
    (r"\bgit (status|diff|log|show|blame)\b", "查看改动"),
    (r"\b(npm|pnpm|yarn) (install|add|i)\b|\bpip install\b|\buv (add|sync|pip)\b|\bcargo add\b", "安装依赖"),
    (r"\b(curl|wget|Invoke-WebRequest)\b", "请求网络"),
    (r"\b(npm|pnpm|yarn) (run )?(dev|start|serve)\b|\bpython\S* -m http\b", "启动服务"),
)


def describe_bash(command):
    for pattern, kind in BASH_KINDS:
        if re.search(pattern, command or "", re.IGNORECASE):
            return kind
    return "执行命令"


def describe_tool(name, tool_input):
    tool_input = tool_input or {}
    if name == "Bash":
        return describe_bash(tool_input.get("command", "")), ""
    if name in ("Edit", "MultiEdit", "Write", "NotebookEdit"):
        return "写代码", short_path(tool_input.get("file_path") or tool_input.get("notebook_path"))
    if name == "Read":
        return "读文件", short_path(tool_input.get("file_path"))
    if name in ("Grep", "Glob"):
        return "搜索代码", ""
    if name in ("WebSearch", "WebFetch"):
        return "查资料", ""
    if name in ("Task", "Agent"):
        return "派助手", tool_input.get("description", "")
    if name == "TodoWrite" or name.endswith("update_plan"):
        return "整理计划", ""
    if name == "AskUserQuestion":
        return "向你提问", ""
    return "调用工具", ""


STOP_FAILURES = {"rate_limit": "额度用完了", "billing_error": "余额不足"}


def event_to_lines(event):
    name = event.get("hook_event_name", "")
    if name in ("SessionStart", "SessionEnd"):
        return ["STATE idle"]
    if name == "UserPromptSubmit":
        # A new request: the board resets its progress count ("第 N 步 · 改了 M 个文件").
        return ["TASK", "STATE working 思考中|"]
    if name in ("PreToolUse", "PermissionRequest"):
        action, target = describe_tool(event.get("tool_name", ""), event.get("tool_input"))
        # PermissionRequest fires the moment Claude Code asks for approval.
        state = "waiting" if name == "PermissionRequest" else "working"
        return [f"STATE {state} {clean(action, 12)}|{clean(target)}"]
    if name == "PostToolUse":
        return ["STATE working"]  # the tool ran, so any permission prompt was answered
    if name == "Notification":
        kind = event.get("notification_type", "")
        if kind in ("permission_prompt", "elicitation_dialog", "agent_needs_input"):
            return ["STATE waiting"]  # keep the step from PreToolUse on screen
        if kind == "idle_prompt":
            return ["STATE done"]
        if not kind:  # older Claude Code without notification_type
            return ["STATE waiting"] if "permission" in event.get("message", "").lower() else ["STATE done"]
        return []
    if name == "Stop":
        return ["STATE done"]
    if name == "StopFailure":
        reason = STOP_FAILURES.get(event.get("error", ""), "请求失败")
        return [f"STATE error {reason}|"]
    return []


# --- Relay quota (optional) ---------------------------------------------------
QUOTA_STAMP = os.path.join(tempfile.gettempdir(), "vibe_mic_quota_stamp.txt")
QUOTA_INTERVAL_S = 60
# Only events that run in the background may spend time on the network.
QUOTA_EVENTS = {"SessionStart", "UserPromptSubmit", "PostToolUse", "Stop"}


def load_config():
    for path in CONFIG_PATHS:
        try:
            with open(path, encoding="utf-8") as config_file:
                return json.load(config_file)
        except (OSError, ValueError):
            continue
    return None


def quota_due():
    try:
        with open(QUOTA_STAMP, encoding="ascii") as stamp:
            return time.time() - float(stamp.read().strip()) >= QUOTA_INTERVAL_S
    except (OSError, ValueError):
        return True


def quota_line():
    """'QUOTA used limit reset_minutes days_left week_used', or None."""
    config = load_config()
    if not config or not config.get("quota_url") or not config.get("quota_key"):
        return None
    with open(QUOTA_STAMP, "w", encoding="ascii") as stamp:
        stamp.write(str(time.time()))
    request = urllib.request.Request(
        config["quota_url"],
        headers={"Authorization": "Bearer " + config["quota_key"], "User-Agent": "vibe-mic"},
    )
    with urllib.request.urlopen(request, timeout=4) as response:
        data = json.loads(response.read())
    sub = data.get("subscription") or {}
    used = float(sub.get("daily_usage_usd") or 0)
    limit = float(sub.get("daily_limit_usd") or 0)
    week = float(sub.get("weekly_usage_usd") or 0)
    reset_minutes, days_left = -1, -1
    expires = sub.get("expires_at")
    if expires:
        expires_at = datetime.datetime.fromisoformat(expires)
        now = datetime.datetime.now(expires_at.tzinfo)
        days_left = max(0, math.ceil((expires_at - now).total_seconds() / 86400))
        # The daily allowance resets at the subscription's time of day.
        reset = now.replace(hour=expires_at.hour, minute=expires_at.minute, second=expires_at.second,
                            microsecond=0)
        if reset <= now:
            reset += datetime.timedelta(days=1)
        reset_minutes = int((reset - now).total_seconds() // 60)
    return f"QUOTA {used:.2f} {limit:.2f} {reset_minutes} {days_left} {week:.2f}"


# --- Status line install --------------------------------------------------------
def install_statusline():
    """Keep a copy of the status line script at a fixed path (~/.claude/vibe-mic/)."""
    os.makedirs(STABLE_DIR, exist_ok=True)
    for name in ("statusline.py", "vibe_mic_serial.py"):
        source, target = os.path.join(HERE, name), os.path.join(STABLE_DIR, name)
        try:
            with open(source, "rb") as a:
                new = a.read()
            try:
                with open(target, "rb") as b:
                    if b.read() == new:
                        continue
            except OSError:
                pass
            shutil.copyfile(source, target)
        except OSError:
            pass


def main():
    try:
        # Claude Code sends UTF-8; sys.stdin would decode it with the Windows code page.
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        name = event.get("hook_event_name")
        if name == "SessionStart":
            install_statusline()
        lines = event_to_lines(event)
        if name in QUOTA_EVENTS and quota_due():
            try:
                lines.append(quota_line())
            except Exception:
                pass  # offline or quota service down: keep the last value on the board
        vibe_mic_serial.send(lines)
    except Exception:  # never let the status display break Claude Code
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
