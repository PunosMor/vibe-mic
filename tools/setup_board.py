"""Give the Vibe Mic board its WiFi and quota key over USB serial (stored in the board's NVS).

    python setup_board.py WIFI_PROFILE [SSID]

WIFI_PROFILE is a WiFi network this Windows PC has joined: its password is read from the
saved profile (netsh), so it never has to be typed. Pass SSID to use another network name
with the same password (e.g. the router's 2.4 GHz band; the ESP32 has no 5 GHz).
The quota URL and key come from ~/.claude/vibe-mic/config.json:
    {"quota_url": "https://.../v1/usage", "quota_key": "..."}
Secrets are sent to the board only; nothing secret is printed. Needs pyserial.
"""

import json
import os
import subprocess
import sys
import time

import serial
from serial.tools import list_ports

# Same file the Claude Code plugin reads; the older location still works.
CONFIG_PATHS = [os.path.expanduser("~/.claude/vibe-mic/config.json"), os.path.expanduser("~/.claude/hooks/vibe_mic.json")]


def wifi_profile(name):
    raw = subprocess.run(["netsh", "wlan", "show", "profile", f"name={name}", "key=clear"],
                         capture_output=True).stdout
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("gbk", "replace")
    ssid = password = None
    for line in text.splitlines():
        key, _, value = line.partition(":")
        key = key.strip().lower()
        if key in ("ssid name", "ssid 名称"):
            ssid = value.strip().strip('"').strip("“”")
        elif key in ("key content", "关键内容"):
            password = value.strip()
    if not ssid or password is None:
        sys.exit(f"could not read the saved WiFi profile {name!r}")
    return ssid, password


def talk(port, line, wait=1.5, until=None):
    port.reset_input_buffer()
    port.write((line + "\n").encode("utf-8"))
    deadline = time.time() + wait
    out = b""
    while time.time() < deadline:
        out += port.read(port.in_waiting or 1)
        if until and until.encode() in out:
            break
    return [l for l in out.decode("utf-8", "replace").splitlines() if l]


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    ssid, password = wifi_profile(sys.argv[1])
    if len(sys.argv) > 2:
        ssid = sys.argv[2]
    path = next((p for p in CONFIG_PATHS if os.path.exists(p)), None)
    if not path:
        sys.exit("no quota config: create ~/.claude/vibe-mic/config.json")
    with open(path, encoding="utf-8") as f:
        config = json.load(f)

    device = next((p.device for p in list_ports.comports() if p.vid == 0x303A), None)
    if not device:
        sys.exit("board not found")
    with serial.Serial(device, 115200, timeout=0.2) as port:
        time.sleep(0.3)
        print(*talk(port, f"WIFI {ssid}|{password}"))
        print(*talk(port, f"QKEY {config['quota_url']}|{config['quota_key']}"))
        for _ in range(10):  # wait for WiFi and network time
            time.sleep(2)
            status = [l for l in talk(port, "NET") if l.startswith("NET")]
            if status:
                print(status[0])
                if " wifi=3 " in status[0] and "time=1" in status[0]:
                    break


if __name__ == "__main__":
    main()
