"""Find the Vibe Mic board's USB serial port and send it text lines.

Shared by the Claude Code hook (vibe_mic_hook.py) and status line (statusline.py).
Standard library only; every failure is silent, so a missing board never gets in the way.

Port lookup, first match wins:
  1. VIBE_MIC_PORT environment variable (e.g. COM6, /dev/ttyACM0, /dev/cu.usbmodem101)
  2. the port that worked last time (cached in the temp folder)
  3. Windows: COM ports registered for Espressif USB devices (VID 303A)
     Linux:   /dev/serial/by-id entries of the board (Vibe Coding Mic / Espressif)
     macOS:   /dev/cu.usbmodem*, only when exactly one exists
"""

import glob
import os
import sys
import tempfile

PORT_CACHE = os.path.join(tempfile.gettempdir(), "vibe_mic_port.txt")


def _windows_ports():
    import winreg

    ports = []
    try:
        usb = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\USB")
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
                            ports.append(winreg.QueryValueEx(params, "PortName")[0])
                    except OSError:
                        continue
    return ports


def _posix_ports():
    if sys.platform == "darwin":
        found = glob.glob("/dev/cu.usbmodem*")
        return found if len(found) == 1 else []
    found = []
    for link in glob.glob("/dev/serial/by-id/*"):
        name = os.path.basename(link).lower()
        if "vibe_coding_mic" in name or "espressif" in name or "303a" in name:
            found.append(os.path.realpath(link))
    return found


def candidate_ports():
    ports = []
    if os.environ.get("VIBE_MIC_PORT"):
        ports.append(os.environ["VIBE_MIC_PORT"])
    try:
        with open(PORT_CACHE, encoding="ascii") as cache:
            ports.append(cache.read().strip())
    except OSError:
        pass
    try:
        ports += _windows_ports() if os.name == "nt" else _posix_ports()
    except Exception:
        pass
    unique = []
    for port in ports:
        if port and port not in unique:
            unique.append(port)
    return unique


def _write(port, payload):
    if os.name == "nt":
        with open(r"\\.\%s" % port, "wb", buffering=0) as device:
            device.write(payload)
        return
    fd = os.open(port, os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        os.write(fd, payload)
    finally:
        os.close(fd)


def send(lines):
    """Send lines to the board. Returns True when a port accepted them."""
    payload = "".join(line + "\n" for line in lines if line).encode("utf-8")
    if not payload:
        return False
    for port in candidate_ports():
        try:
            _write(port, payload)
        except OSError:
            continue  # not plugged in, or another program holds the port
        try:
            with open(PORT_CACHE, "w", encoding="ascii") as cache:
                cache.write(port)
        except OSError:
            pass
        return True
    return False
