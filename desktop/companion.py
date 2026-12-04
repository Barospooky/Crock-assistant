"""Visible, opt-in app/idle sampler for Windows and macOS. Python 3.10+, no packages."""
import argparse
import ctypes
import datetime as dt
import getpass
import json
import os
import platform
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


def snapshot():
    system = platform.system()
    if system == "Windows":
        from ctypes import wintypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.GetTickCount.restype = wintypes.DWORD
        last = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
        if not user32.GetLastInputInfo(ctypes.byref(last)):
            raise RuntimeError("Cannot read idle time in this Windows session.")
        idle_seconds = ((kernel32.GetTickCount() - last.dwTime) & 0xFFFFFFFF) / 1000
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
        handle = kernel32.OpenProcess(0x1000, False, pid.value)
        name = "Unavailable application"
        if handle:
            try:
                buffer = ctypes.create_unicode_buffer(32768)
                size = wintypes.DWORD(len(buffer))
                if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                    # Only the executable basename leaves this function, never its path.
                    name = os.path.basename(buffer.value)
            finally:
                kernel32.CloseHandle(handle)
        return name, idle_seconds >= 60
    if system == "Darwin":
        # Returns application name only; never request window titles, documents, or content.
        name = subprocess.check_output(["osascript", "-e", 'tell application "System Events" to get name of first application process whose frontmost is true'], text=True, timeout=10).strip()
        idle_data = subprocess.check_output(["ioreg", "-c", "IOHIDSystem"], text=True, timeout=10)
        match = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', idle_data)
        if not match:
            raise RuntimeError("Cannot read macOS idle time. No activity will be estimated.")
        return name, int(match.group(1)) / 1_000_000_000 >= 60
    raise RuntimeError("Only Windows and macOS are supported.")


def make_sample(name, idle, start, end):
    # Sleep/resume gaps and clock changes are discarded, never billed as active work.
    if not 0 < (end - start).total_seconds() <= 120:
        return None
    iso = lambda value: value.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return {"id": str(uuid.uuid4()), "appName": name[:120], "idle": idle,
            "startedAt": iso(start), "endedAt": iso(end)}


def upload(server, token, samples):
    request = urllib.request.Request(server + "/api/desktop", data=json.dumps({"samples": samples}).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default="http://localhost:3000")
    parser.add_argument("--check", action="store_true", help="Check OS access once; send and save nothing.")
    args = parser.parse_args()
    if args.check:
        name, idle = snapshot()
        print(json.dumps({"platform": platform.system(), "application": name, "idle": idle}))
        return
    server = args.server.rstrip("/")
    url = urllib.parse.urlparse(server)
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1")):
        raise RuntimeError("Remote laptops require an HTTPS app URL. Localhost HTTP is allowed for a local demo.")
    print("Daily Assistant desktop companion — visible, opt-in recording")
    print("Collects foreground application NAME and active/idle time every 15 seconds.")
    print("No screenshots, window titles, files, browsing URLs, or keystrokes. Idle threshold: 60 seconds.")
    print("Samples stay in memory until sent. Review task attribution in Work progress before submitting hours.")
    print("No background service or auto-start is installed. Ctrl+C stops collection.")
    token = getpass.getpass("Paste the device token from Work progress (hidden): ").strip()
    if not token:
        raise RuntimeError("A paired device token is required.")
    input("Press Enter to consent and start visible collection, or Ctrl+C to cancel.")
    queue = []
    start = dt.datetime.now(dt.timezone.utc)
    name, idle = snapshot()
    try:
        while True:
            time.sleep(15)
            end = dt.datetime.now(dt.timezone.utc)
            sample = make_sample(name, idle, start, end)
            if sample:
                queue.append(sample)
            start = end
            name, idle = snapshot()
            print(f"{end.strftime('%H:%M:%S')} UTC | {'Idle' if idle else 'Active'} | {name}", flush=True)
            if queue:
                batch = queue[:100]
                try:
                    upload(server, token, batch)
                    del queue[:len(batch)]
                except urllib.error.HTTPError as error:
                    if error.code in (400, 401, 403):
                        raise RuntimeError(f"Upload rejected ({error.code}); check token and clock. Collection stopped.") from None
                    print("Server unavailable; retaining samples in memory.")
                except (urllib.error.URLError, TimeoutError):
                    print("Connection unavailable; retaining samples in memory.")
            if len(queue) >= 1000:
                raise RuntimeError("Offline queue full; collection stopped. No further time recorded.")
    except KeyboardInterrupt:
        print(f"\nCollection stopped. {len(queue)} unsent samples discarded from memory.")


if __name__ == "__main__":
    main()
