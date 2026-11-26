"""Take screenshots of the Vibe Mic board's real panel over USB serial.

The firmware's SHOT command dumps the 480x480 RGB565 frame buffer; PREVIEW / STATE
commands put the UI into a given screen first. Needs pyserial (pip install pyserial).

    python screenshot.py                     # all standard screens -> ../design/device/
    python screenshot.py OUTDIR              # same, into OUTDIR
    python screenshot.py OUTDIR "PREVIEW QUOTA:3:quota.png" ...
                                             # custom steps: command : wait seconds : file
                                             # (empty command = just grab the current screen)

The board is found by its Espressif USB id; pass --port COMx to pick one by hand.
Close anything else holding the port first (the Claude Code hook only opens it briefly).
"""

import argparse
import os
import struct
import sys
import time
import zlib

import serial
from serial.tools import list_ports

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(HERE, "..", "design", "device")

# (command lines to send, seconds to wait, file name). Everything shown is demo data sent
# the way the Claude Code hook sends it, so published screenshots never show real usage.
DEMO_QUOTA = "QUOTA 12.80 50 380 23 96.50"  # used, limit, reset in minutes, days left, week
STANDARD_SCREENS = [
    (["STATE idle", "PREVIEW TALK"], 1.0, "idle.png"),
    (["PREVIEW LISTEN"], 2.5, "listening.png"),
    (["PREVIEW STOP", "TASK", "STATE working 搜索代码|", "STATE working 读文件|voice_ui.cpp",
      "STATE working 写代码|voice_ui.cpp", "STATE working 编译构建|", "PREVIEW STATUS"], 1.5,
     "status-working.png"),
    (["STATE waiting 执行命令|"], 1.0, "status-waiting.png"),
    # Opening the card starts a WiFi refresh; let it finish, then overwrite it with demo numbers.
    (["STATE done", "PREVIEW QUOTA"], 4.0, None),
    ([DEMO_QUOTA], 0.8, "quota.png"),
    (["PLAN 23.5 187 41.2 4210"], 0.8, "quota-plan.png"),  # Claude subscription (status line)
]
RESTORE = ["STATE idle", "PREVIEW TALK"]


def find_port():
    for port in list_ports.comports():
        if port.vid == 0x303A:
            return port.device
    sys.exit("board not found; plug it in or pass --port")


def write_png(path, width, height, rgb565):
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter: none
        base = y * width * 2
        for x in range(width):
            v = rgb565[base + 2 * x] | (rgb565[base + 2 * x + 1] << 8)
            r, g, b = (v >> 11) & 0x1F, (v >> 5) & 0x3F, v & 0x1F
            rows += bytes(((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)))

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def send(port, lines):
    for line in lines:
        if line:
            port.write((line + "\n").encode("utf-8"))
            time.sleep(0.15)


def grab(port, path):
    port.reset_input_buffer()
    port.write(b"SHOT\n")
    deadline = time.time() + 15
    buf = b""
    while b"FBSTART" not in buf or b"\n" not in buf.split(b"FBSTART", 1)[1]:
        if time.time() > deadline:
            sys.exit("no frame from the board")
        buf += port.read(port.in_waiting or 1)
    header, data = buf.split(b"FBSTART", 1)[1].split(b"\n", 1)
    width, height = (int(v) for v in header.split())
    need = width * height * 2
    while len(data) < need:
        if time.time() > deadline:
            sys.exit(f"short frame: {len(data)}/{need} bytes")
        data += port.read(min(65536, need - len(data)) or 1)
    write_png(path, width, height, data[:need])
    print("saved", os.path.basename(path))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("outdir", nargs="?", default=DEFAULT_OUT)
    parser.add_argument("steps", nargs="*", help='"COMMAND:WAIT:FILE.png"')
    parser.add_argument("--port")
    args = parser.parse_args()

    if args.steps:
        screens = []
        for step in args.steps:
            command, wait, name = step.rsplit(":", 2)
            screens.append(([command], float(wait), name))
        restore = []
    else:
        screens, restore = STANDARD_SCREENS, RESTORE

    os.makedirs(args.outdir, exist_ok=True)
    with serial.Serial(args.port or find_port(), 115200, timeout=0.3) as port:
        time.sleep(0.3)
        for lines, wait, name in screens:
            send(port, lines)
            time.sleep(wait)
            if name:
                grab(port, os.path.join(args.outdir, name))
        send(port, restore)


if __name__ == "__main__":
    main()
