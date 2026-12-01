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


WRITE_TIMEOUT_MS = 300


def _write_windows(port, payload):
    """Write with a timeout. A plain open()/write() on a COM port waits forever when the
    device doesn't read (e.g. an erased chip or other firmware), and the stuck hook then
    keeps the port locked for everyone else."""
    import ctypes
    from ctypes import wintypes

    class COMMTIMEOUTS(ctypes.Structure):
        _fields_ = [(name, wintypes.DWORD) for name in (
            "ReadIntervalTimeout", "ReadTotalTimeoutMultiplier", "ReadTotalTimeoutConstant",
            "WriteTotalTimeoutMultiplier", "WriteTotalTimeoutConstant")]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                     wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel32.SetCommTimeouts.argtypes = [wintypes.HANDLE, ctypes.POINTER(COMMTIMEOUTS)]
    kernel32.WriteFile.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD,
                                   ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    GENERIC_WRITE, OPEN_EXISTING = 0x40000000, 3
    INVALID_HANDLE = wintypes.HANDLE(-1).value

    handle = kernel32.CreateFileW(r"\\.\%s" % port, GENERIC_WRITE, 0, None, OPEN_EXISTING, 0, None)
    if handle in (None, INVALID_HANDLE):
        raise OSError(ctypes.get_last_error(), "cannot open %s" % port)
    try:
        timeouts = COMMTIMEOUTS(0, 0, 0, 0, WRITE_TIMEOUT_MS)
        if not kernel32.SetCommTimeouts(handle, ctypes.byref(timeouts)):
            raise OSError(ctypes.get_last_error(), "cannot set timeouts on %s" % port)
        written = wintypes.DWORD(0)
        ok = kernel32.WriteFile(handle, payload, len(payload), ctypes.byref(written), None)
        if not ok or written.value != len(payload):
            raise OSError(ctypes.get_last_error(), "write to %s timed out" % port)
    finally:
        kernel32.CloseHandle(handle)


def _write(port, payload):
    if os.name == "nt":
        _write_windows(port, payload)
        return
    # Non-blocking: a device that doesn't read makes write() fail instead of hang.
    fd = os.open(port, os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        if os.write(fd, payload) != len(payload):
            raise OSError("short write to %s" % port)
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
