"""Send window-targeted QA messages ONLY to an identity-verified project test process."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes as W
import datetime as dt
import hashlib
import json
from pathlib import Path
import time

from bisect_run import BASE, PATCH_TARGET, capture_windows, game_processes, user32, windows_for_pids


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--key", type=int)
    parser.add_argument("--click", type=float, nargs=2, metavar=("X_FRACTION", "Y_FRACTION"))
    parser.add_argument("--wait", type=float, default=3)
    parser.add_argument("--close", action="store_true")
    parser.add_argument("--name", default="capture")
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    pid = report["launched_pid"]
    recorded = next((p for sample in report.get("samples", []) for p in sample["processes"] if p["ProcessId"] == pid), None)
    current = next((p for p in game_processes() if p["ProcessId"] == pid), None)
    if not current or not recorded or any(current[key] != recorded[key] for key in ("CreationDate", "ExecutablePath", "ParentProcessId")):
        raise RuntimeError("Test process identity no longer matches; not sending input")
    windows = windows_for_pids({pid})
    if not windows:
        raise RuntimeError("No visible test window; not restoring or changing focus")
    hwnd = windows[0][0]
    event = {"timestamp": dt.datetime.now().astimezone().isoformat(), "pid": pid,
             "foreground_before": int(user32.GetForegroundWindow() or 0),
             "args": {key: str(value) if isinstance(value, Path) else value for key, value in vars(args).items()}}
    if args.key is not None:
        user32.PostMessageW(hwnd, 0x0100, args.key, 1)
        time.sleep(0.1)
        user32.PostMessageW(hwnd, 0x0101, args.key, 0xC0000001)
    if args.click:
        rect = W.RECT()
        user32.GetClientRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        x, y = [int(fraction * size) for fraction, size in zip(args.click, (rect.right, rect.bottom))]
        packed = x | (y << 16)
        user32.PostMessageW(hwnd, 0x0200, 0, packed)
        user32.PostMessageW(hwnd, 0x0201, 1, packed)
        time.sleep(0.1)
        user32.PostMessageW(hwnd, 0x0202, 0, packed)
        event["client_click"] = [x, y]
    if args.close:
        user32.PostMessageW(hwnd, 0x0010, 0, 0)
    time.sleep(args.wait)
    event["screenshots"] = capture_windows(windows_for_pids({pid}), args.report.parent,
        args.name + "_" + dt.datetime.now().strftime("%H%M%S"))
    event["foreground_after"] = int(user32.GetForegroundWindow() or 0)
    event["remaining_processes"] = game_processes()
    if args.close and not event["remaining_processes"] and PATCH_TARGET.exists():
        if hashlib.file_digest(PATCH_TARGET.open("rb"), "sha256").hexdigest() == report["installed_sha256"]:
            PATCH_TARGET.unlink()
            event["patch_removed"] = True
    report.setdefault("interaction_events", []).append(event)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(event, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
