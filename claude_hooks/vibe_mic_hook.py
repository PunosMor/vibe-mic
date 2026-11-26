"""Claude Code hook: push the agent's status to the Vibe Mic board.

Claude Code runs this for each configured hook event and passes the event as JSON on
stdin. We turn it into one line for the board's USB serial port, e.g.

    STATE working Bash|npm run test
    STATE waiting Bash|
    STATE done

and exit straight away. Standard library only; never prints to stdout (UserPromptSubmit
would add stdout to the conversation) and always exits 0, so a missing board never
blocks Claude Code.

Hook events used (see claude_hooks/settings-snippet.json):
    SessionStart, UserPromptSubmit, PreToolUse, PostToolUse, Notification, Stop, SessionEnd

Install: copy this file to ~/.claude/hooks/vibe_mic_hook.py and merge settings-snippet.json
into ~/.claude/settings.json. The copy matters: on Windows the hook command runs through
bash, and a non-ASCII path (like this repo's) reaches Python garbled, so the script is
never found. Re-copy after editing this file.
"""

import datetime
import json
import math
import os
import re
import sys
import tempfile
import time
import urllib.request
import winreg

PORT_CACHE = os.path.join(tempfile.gettempdir(), "vibe_mic_port.txt")
ESPRESSIF_USB_KEY = r"SYSTEM\CurrentControlSet\Enum\USB"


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


# What the agent is doing, at the level a person cares about: (action, what it acts on).
# Raw commands and tool names are deliberately left out.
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


def event_to_lines(event):
    name = event.get("hook_event_name", "")
    if name in ("SessionStart", "SessionEnd"):
        return ["STATE idle"]
    if name == "UserPromptSubmit":
        # A new request: the board resets its progress count ("第 N 步 · 改了 M 个文件").
        return ["TASK", "STATE working 思考中|"]
    if name in ("PreToolUse", "PermissionRequest"):
        action, target = describe_tool(event.get("tool_name", ""), event.get("tool_input"))
        state = "waiting" if name == "PermissionRequest" else "working"
        return [f"STATE {state} {clean(action, 12)}|{clean(target)}"]
    if name == "PostToolUse":
        # The tool ran, so any permission prompt has been answered.
        return ["STATE working"]
    if name == "Notification":
        message = event.get("message", "")
        if "permission" in message.lower():
            # Keep the step from PreToolUse on screen: that is what is being asked about.
            return ["STATE waiting"]
        # "Claude is waiting for your input" and similar: the turn is over.
        return ["STATE done"]
    if name == "Stop":
        return ["STATE done"]
    return []


def candidate_ports():
    """COM ports registered for Espressif USB devices, last working one first."""
    ports = []
    try:
        with open(PORT_CACHE, encoding="ascii") as cache:
            ports.append(cache.read().strip())
    except OSError:
        pass
    try:
        usb = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, ESPRESSIF_USB_KEY)
    except OSError:
        return ports
    with usb:
        index = 0
        while True:
            try:
                device = winreg.EnumKey(usb, index)
            except OSError:
                break
            index += 1
            if not device.upper().startswith("VID_303A"):
                continue
            with winreg.OpenKey(usb, device) as device_key:
                sub = 0
                while True:
                    try:
                        instance = winreg.EnumKey(device_key, sub)
                    except OSError:
                        break
                    sub += 1
                    try:
                        with winreg.OpenKey(device_key, instance + r"\Device Parameters") as params:
                            port = winreg.QueryValueEx(params, "PortName")[0]
                    except OSError:
                        continue
                    if port and port not in ports:
                        ports.append(port)
    return [p for p in ports if p]


def send(lines):
    payload = "".join(line + "\n" for line in lines if line).encode("utf-8")
    if not payload:
        return
    for port in candidate_ports():
        try:
            with open(r"\\.\%s" % port, "wb", buffering=0) as device:
                device.write(payload)
        except OSError:
            continue  # not plugged in, or another program holds the port
        try:
            with open(PORT_CACHE, "w", encoding="ascii") as cache:
                cache.write(port)
        except OSError:
            pass
        return


# --- Quota -------------------------------------------------------------------
# Optional: ~/.claude/hooks/vibe_mic.json with {"quota_url": ..., "quota_key": ...}
# (a sub2api-style /v1/usage endpoint). Kept out of the repo because it holds a key.
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vibe_mic.json")
QUOTA_STAMP = os.path.join(tempfile.gettempdir(), "vibe_mic_quota_stamp.txt")
QUOTA_INTERVAL_S = 60
# Only events that run in the background may spend time on the network.
QUOTA_EVENTS = {"SessionStart", "UserPromptSubmit", "PostToolUse", "Stop"}


def quota_due():
    try:
        with open(QUOTA_STAMP, encoding="ascii") as stamp:
            return time.time() - float(stamp.read().strip()) >= QUOTA_INTERVAL_S
    except (OSError, ValueError):
        return True


def quota_line():
    """'QUOTA used limit reset_minutes days_left week_used', or None."""
    try:
        with open(CONFIG_PATH, encoding="utf-8") as config_file:
            config = json.load(config_file)
    except (OSError, ValueError):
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


def main():
    try:
        # Claude Code sends UTF-8; sys.stdin would decode it with the Windows code page
        # (GBK here) and turn Chinese file names into mojibake.
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        lines = event_to_lines(event)
        if event.get("hook_event_name") in QUOTA_EVENTS and quota_due():
            try:
                lines.append(quota_line())
            except Exception:
                pass  # offline or quota service down: keep the last value on the board
        send(lines)
    except Exception:  # never let the status display break Claude Code
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
