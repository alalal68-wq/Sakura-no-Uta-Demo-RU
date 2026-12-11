"""Background-window runtime tests. Never replace existing patches or kill a user game."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as W
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from make_test_pfs import normalize_name, write_pf8

BASE = Path(__file__).resolve().parents[1]
BASELINE = json.loads((BASE / "BACKUP/game_dir_baseline_manifest.json").read_text(encoding="utf-8"))
GAME = Path(BASELINE["game_dir"])
PATCH_TARGET = GAME / "sakuranouta_demo.pfs.003"
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
user32.EnumDesktopWindows.argtypes = [W.HANDLE, W.LPVOID, W.LPARAM]
user32.CreateDesktopW.argtypes = [W.LPCWSTR, W.LPCWSTR, W.LPVOID, W.DWORD, W.DWORD, W.LPVOID]
user32.CreateDesktopW.restype = W.HANDLE
user32.SetThreadDesktop.argtypes = [W.HANDLE]
user32.GetThreadDesktop.argtypes = [W.DWORD]
user32.GetThreadDesktop.restype = W.HANDLE
user32.CloseDesktop.argtypes = [W.HANDLE]
user32.IsIconic.argtypes = [W.HWND]
user32.ShowWindow.argtypes = [W.HWND, ctypes.c_int]
ACTIVE_DESKTOP = None
user32.GetForegroundWindow.restype = W.HWND
user32.GetWindowDC.argtypes = [W.HWND]
user32.GetWindowDC.restype = W.HDC
user32.ReleaseDC.argtypes = [W.HWND, W.HDC]
user32.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
user32.IsWindowVisible.argtypes = [W.HWND]
user32.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
user32.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
user32.PrintWindow.argtypes = [W.HWND, W.HDC, W.UINT]
user32.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
gdi32.CreateCompatibleDC.argtypes = [W.HDC]
gdi32.CreateCompatibleDC.restype = W.HDC
gdi32.CreateCompatibleBitmap.argtypes = [W.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = W.HBITMAP
gdi32.SelectObject.argtypes = [W.HDC, W.HGDIOBJ]
gdi32.SelectObject.restype = W.HGDIOBJ
gdi32.DeleteObject.argtypes = [W.HGDIOBJ]
gdi32.DeleteDC.argtypes = [W.HDC]
gdi32.GetDIBits.argtypes = [W.HDC, W.HBITMAP, W.UINT, W.UINT, W.LPVOID, W.LPVOID, W.UINT]


def game_processes() -> list[dict]:
    command = "@(Get-CimInstance Win32_Process -Filter \"Name = 'sakuranouta_demo.exe'\" | Select-Object ProcessId,ParentProcessId,CreationDate,ExecutablePath) | ConvertTo-Json -Compress"
    result = subprocess.run(["powershell.exe", "-NoProfile", "-Command", command],
                            capture_output=True, text=True, timeout=20, check=True)
    data = json.loads(result.stdout.strip() or "[]")
    return [data] if isinstance(data, dict) else data


def windows_for_pids(pids: set[int]) -> list[tuple[int, str]]:
    found = []
    callback_type = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)

    def callback(hwnd, _):
        owner = W.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value in pids and user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(1024)
            user32.GetWindowTextW(hwnd, title, len(title))
            found.append((int(hwnd), title.value))
        return True

    callback_pointer = callback_type(callback)
    if ACTIVE_DESKTOP:
        user32.EnumDesktopWindows(ACTIVE_DESKTOP, callback_pointer, 0)
    else:
        user32.EnumWindows(callback_pointer, 0)
    return found


def capture_windows(windows, directory: Path, prefix: str = "window") -> list[dict]:
    from PIL import Image

    class BitmapInfo(ctypes.Structure):
        _fields_ = [("size", W.DWORD), ("width", W.LONG), ("height", W.LONG),
                    ("planes", W.WORD), ("bits", W.WORD), ("compression", W.DWORD),
                    ("image_size", W.DWORD), ("xppm", W.LONG), ("yppm", W.LONG),
                    ("colors", W.DWORD), ("important", W.DWORD)]

    records = []
    for index, (hwnd, title) in enumerate(windows):
        rect = W.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            continue
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width <= 0 or height <= 0 or width * height > 32000000:
            continue
        screen_dc = user32.GetWindowDC(hwnd)
        memory_dc = gdi32.CreateCompatibleDC(screen_dc)
        bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
        previous = gdi32.SelectObject(memory_dc, bitmap)
        try:
            success = bool(user32.PrintWindow(hwnd, memory_dc, 2))
            info = BitmapInfo(ctypes.sizeof(BitmapInfo), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
            buffer = ctypes.create_string_buffer(width * height * 4)
            lines = gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer, ctypes.byref(info), 0)
            image = Image.frombytes("RGB", (width, height), buffer.raw, "raw", "BGRX")
            path = directory / f"{prefix}_{index}.png"
            image.save(path)
            records.append({"hwnd": hwnd, "title": title, "printwindow": success,
                            "dib_lines": lines, "size": [width, height], "path": str(path.relative_to(BASE))})
        finally:
            gdi32.SelectObject(memory_dc, previous)
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(memory_dc)
            user32.ReleaseDC(hwnd, screen_dc)
    return records


def resolve(entry: dict) -> tuple[str, bytes]:
    name = normalize_name(entry["name"])
    if "orig" in entry:
        archive, rest = entry["orig"].split("/", 1)
        path = BASE / "EXTRACTED/decoded" / archive / Path(*rest.replace("\\", "/").split("/"))
    else:
        path = BASE / entry["path"]
    return name, path.read_bytes()


def main() -> None:
    global ACTIVE_DESKTOP
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    label = spec.get("label", "runtime")
    if not label.replace("_", "").replace("-", "").isalnum():
        raise ValueError("Invalid test label")
    stamp = dt.datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%z")
    directory = BASE / "TESTS" / (stamp + "_" + label)
    directory.mkdir(parents=True)
    report = {"timestamp": stamp, "label": label, "spec": spec,
              "installation": "temporary PFS.003 only; original EXE/DLL/PFS untouched",
              "russian_text_confirmed": False, "visual_review": "PENDING",
              "status": "PREPARING"}
    output = directory / "runtime.json"

    def save():
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    save()
    before = game_processes()
    report["processes_before"] = before
    if before:
        report["status"] = "BLOCKED_EXISTING_GAME"
        save()
        raise RuntimeError("A game is already running; no files or processes changed")
    if PATCH_TARGET.exists() or (GAME / "root.pfs").exists():
        report["status"] = "BLOCKED_EXISTING_PATCH"
        save()
        raise RuntimeError("Existing .003/root.pfs found; refusing replacement")
    report["original_hashes"] = {}
    for name in ("sakuranouta_demo.exe", "d3dcompiler_47.dll", "iarsys64.dll", "sakuranouta_demo.pfs.002"):
        actual = hashlib.file_digest((GAME / name).open("rb"), "sha256").hexdigest()
        report["original_hashes"][name] = actual
        if actual != BASELINE["files"][name]:
            save()
            raise RuntimeError(f"Original differs from baseline: {name}")
    resources = [resolve(entry) for entry in spec["resources"]]
    package = directory / "sakuranouta_demo.pfs.003"
    report["package"] = write_pf8(resources, package)
    report["resources"] = [{"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                           for name, data in resources]
    # Exclusive creation: never silently overwrite an installed package.
    with PATCH_TARGET.open("xb") as target, package.open("rb") as source:
        shutil.copyfileobj(source, target)
    report["installed_sha256"] = hashlib.file_digest(PATCH_TARGET.open("rb"), "sha256").hexdigest()
    report["foreground_before"] = int(user32.GetForegroundWindow() or 0)
    report["status"] = "RUNNING"
    save()
    env = dict(os.environ, SteamAppId="5167480", SteamGameId="5167480", SteamOverlayGameId="5167480")
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 4  # SW_SHOWNOACTIVATE; never use SetForegroundWindow/SendInput.
    original_desktop = None
    if spec.get("isolated_desktop", False):
        # A non-input desktop prevents the engine itself from stealing user focus.
        # We NEVER call SwitchDesktop. This is supplementary automated QA, not
        # a substitute for the final user-visible ordinary-launch acceptance test.
        original_desktop = user32.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
        desktop_name = "SakuraRuTest_" + str(os.getpid())
        ACTIVE_DESKTOP = user32.CreateDesktopW(desktop_name, None, None, 0, 0x01FF, None)
        if not ACTIVE_DESKTOP or not user32.SetThreadDesktop(ACTIVE_DESKTOP):
            raise ctypes.WinError(ctypes.get_last_error())
        startup.lpDesktop = desktop_name
        report["desktop"] = {"name": desktop_name, "input_desktop_switched": False,
                             "ordinary_user_desktop_acceptance": False}
    proc = None
    try:
        proc = subprocess.Popen([str(GAME / "sakuranouta_demo.exe")], cwd=GAME, env=env, startupinfo=startup)
        report["launched_pid"] = proc.pid
        started = time.monotonic()
        pids = {proc.pid}
        windows = []
        duration = float(spec.get("duration", 35))
        for elapsed_target in range(0, int(duration) + 1, 5):
            time.sleep(max(0, started + elapsed_target - time.monotonic()))
            processes = game_processes()
            # Only the process we started and its direct descendants are ours to close.
            for process in processes:
                if int(process["ParentProcessId"]) in pids:
                    pids.add(int(process["ProcessId"]))
            windows = windows_for_pids(pids)
            if ACTIVE_DESKTOP:
                for hwnd, _ in windows:
                    if user32.IsIconic(hwnd):
                        user32.ShowWindow(hwnd, 4)
            for action in spec.get("actions", []):
                if elapsed_target < action["at"] or action.get("done") or not windows:
                    continue
                hwnd = windows[0][0]
                if "key" in action:
                    key = int(action["key"])
                    user32.PostMessageW(hwnd, 0x0100, key, 1)
                    user32.PostMessageW(hwnd, 0x0101, key, 0xC0000001)
                elif "click" in action:
                    x, y = action["click"]
                    packed = int(x) | (int(y) << 16)
                    user32.PostMessageW(hwnd, 0x0200, 0, packed)
                    user32.PostMessageW(hwnd, 0x0201, 1, packed)
                    time.sleep(0.1)
                    user32.PostMessageW(hwnd, 0x0202, 0, packed)
                action["done"] = True
                time.sleep(1)
            report.setdefault("samples", []).append({"elapsed": round(time.monotonic() - started, 2),
                "exit_code": proc.poll(), "windows": windows, "processes": processes,
                "foreground": int(user32.GetForegroundWindow() or 0)})
            if windows:
                report.setdefault("screenshots", []).extend(capture_windows(windows, directory, f"t{elapsed_target:03d}"))
            save()
            if proc.poll() is not None and not any(int(p["ProcessId"]) in pids for p in processes):
                break
        report["owned_pids"] = sorted(pids)
        report["natural_exit_code"] = proc.poll()
        report["window_observed"] = any(sample["windows"] for sample in report.get("samples", []))
        if spec.get("close", True):
            # Graceful WM_CLOSE exclusively for windows belonging to this test.
            for hwnd, _ in windows_for_pids(pids):
                user32.PostMessageW(hwnd, 0x0010, 0, 0)
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                pass
            report["close_method"] = "WM_CLOSE to owned test windows only; no taskkill"
        report["exit_code_after_close"] = proc.poll()
        report["remaining_processes"] = game_processes()
        report["foreground_after"] = int(user32.GetForegroundWindow() or 0)
        report["status"] = "CAPTURED_REQUIRES_VISUAL_REVIEW" if report["window_observed"] else "NO_GAME_WINDOW"
    finally:
        remaining = game_processes()
        if not remaining and PATCH_TARGET.exists():
            actual = hashlib.file_digest(PATCH_TARGET.open("rb"), "sha256").hexdigest()
            if actual == report["installed_sha256"]:
                PATCH_TARGET.unlink()
                report["patch_removed"] = True
            else:
                report["patch_removed"] = False
                report["cleanup_error"] = "Installed package changed; not removing"
        else:
            report["patch_removed"] = False
            report["cleanup_error"] = "Game remains open; package retained until it closes"
        if ACTIVE_DESKTOP and original_desktop:
            user32.SetThreadDesktop(original_desktop)
            user32.CloseDesktop(ACTIVE_DESKTOP)
            ACTIVE_DESKTOP = None
        save()
    print(json.dumps({"report": str(output), "status": report["status"],
                      "window_observed": report.get("window_observed"),
                      "exit_code": report.get("exit_code_after_close"), "patch_removed": report["patch_removed"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
