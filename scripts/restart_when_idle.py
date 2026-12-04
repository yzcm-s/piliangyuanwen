"""One-time, account-wide idle restart of the local two-port service.

Without --apply this only checks whether it is safe to restart.  It never
changes queue switches or task records.  Active and near-due work is left to
finish; owner, submission, layout and task locks prevent new work during the
short stop/start window.
"""
from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import main


def listeners() -> dict[int, int]:
    result = subprocess.run(["rtk", "netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, check=True)
    found: dict[int, int] = {}
    for line in result.stdout.splitlines():
        match = re.search(r"^\s*TCP\s+\S+:(8121|8122)\s+\S+\s+LISTENING\s+(\d+)\s*$", line, re.I)
        if match:
            found[int(match.group(1))] = int(match.group(2))
    return found


def open_verified_process(pid: int):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x0001 | 0x1000 | 0x00100000, False, pid)
    if not handle:
        raise OSError(ctypes.get_last_error(), "cannot open the running service process")
    kernel.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
    kernel.QueryFullProcessImageNameW.restype = ctypes.c_int
    buffer = ctypes.create_unicode_buffer(32768)
    size = ctypes.c_uint32(len(buffer))
    if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
        kernel.CloseHandle(ctypes.c_void_p(handle))
        raise OSError(ctypes.get_last_error(), "cannot verify the service executable")
    if os.path.normcase(os.path.abspath(buffer.value)) != os.path.normcase(os.path.abspath(sys.executable)):
        kernel.CloseHandle(ctypes.c_void_p(handle))
        raise RuntimeError("the listener is not the expected application Python")
    return kernel, handle


def pending_schedule_near_now() -> bool:
    now = dt.datetime.now()
    for path in main.SCHEDULE_DIR.glob("*.json"):
        data = main.read_json(path, {}) or {}
        if not isinstance(data, dict):
            continue
        status = main.clean_cell(data.get("status"))
        if status in {"creating", "running"}:
            return True
        if status not in {"pending", "waiting_execute", "waiting_retry"}:
            continue
        target = main.parse_task_datetime(data.get("next_retry_at") if status == "waiting_retry" else data.get("run_at"))
        # Startup can spend several minutes rebuilding historical indexes.
        # Do not restart just before a due task, or while one is overdue.
        if target and target <= now + dt.timedelta(minutes=15):
            return True
    return False


def snapshot_tasks() -> tuple[dict[str, dict], set[str]]:
    metas: dict[str, dict] = {}
    owners = {"local", "system"}
    for account in main.read_accounts().get("accounts", []):
        user_id = main.clean_cell(account.get("user_id"))
        if user_id:
            owners.add(main.site_submit_owner_key(main.OWNER_USER, user_id))
    for path in main.META_DIR.glob("*.json"):
        book_id = main.safe_book_id(path.stem)
        if not book_id:
            continue
        meta = main.read_json(path, {}) or {}
        if not isinstance(meta, dict) or not meta:
            raise RuntimeError("a task record was changing; retry the idle check")
        metas[book_id] = meta
        owners.add(main.site_submit_owner_key(*main.task_owner_from_meta(meta)))
    return metas, owners


def acquire_idle_locks() -> tuple[list[main.CrossProcessFileLock], str]:
    held: list[main.CrossProcessFileLock] = []
    try:
        if pending_schedule_near_now():
            return [], "a scheduled task is due soon"
        metas, owners = snapshot_tasks()
        if any(main.clean_cell(meta.get("queue_status")) == "processing" or main.clean_cell(meta.get("queue_lease_id")) for meta in metas.values()):
            return [], "a task is processing"
        locks = []
        for owner in sorted(owners):
            locks.extend(main.CrossProcessFileLock(f"{kind}_{owner}") for kind in ("process", "site_submit", "layout_job", "bookid_fetch"))
        locks.extend(main.task_processing_cross_process_lock(book_id) for book_id in sorted(metas))
        for lock in locks:
            if not lock.acquire(timeout=0):
                return [], "a processing, submission or layout lock is active"
            held.append(lock)
        fresh, current_owners = snapshot_tasks()
        if set(fresh) != set(metas) or current_owners != owners or pending_schedule_near_now():
            return [], "task or schedule state changed during the idle check"
        if any(main.clean_cell(meta.get("queue_status")) == "processing" or main.clean_cell(meta.get("queue_lease_id")) for meta in fresh.values()):
            return [], "a task started during the idle check"
        result = held
        held = []
        return result, "idle"
    finally:
        for lock in reversed(held):
            lock.release()


def close_locks(locks: list[main.CrossProcessFileLock]) -> None:
    for lock in reversed(locks):
        lock.release()


def get_json(url: str, timeout: float = 3) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.load(response)


def wait_for_new_service(process: subprocess.Popen) -> None:
    deadline = time.monotonic() + 600
    last_update = 0.0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"new service exited during startup: {process.returncode}")
        try:
            schedule = get_json("http://127.0.0.1:8121/api/schedules?limit=1")
            status = get_json("http://127.0.0.1:8121/api/process/jobs/latest?limit=1")
            if "server_now" in schedule:
                recovery = status.get("recovery") or {"status": "ready"}
                if recovery.get("status") == "ready":
                    with socket.create_connection(("127.0.0.1", 8122), timeout=2):
                        pass
                    print("restarted and startup recovery is ready", flush=True)
                    return
                if recovery.get("status") == "failed":
                    raise RuntimeError("the restarted service reported a recovery failure")
                if time.monotonic() - last_update > 20:
                    print("service started; waiting for recovery:", recovery.get("stage", ""), flush=True)
                    last_update = time.monotonic()
        except (OSError, ValueError, urllib.error.URLError):
            pass
        time.sleep(3)
    raise RuntimeError("service started but recovery did not finish within ten minutes")


def run(pid: int, apply: bool) -> None:
    if os.name != "nt":
        raise RuntimeError("this restart helper is for Windows")
    previous_reason = ""
    while True:
        if listeners() != {8121: pid, 8122: pid}:
            raise RuntimeError("service listeners changed; refusing to stop the wrong process")
        kernel, handle = open_verified_process(pid)
        locks: list[main.CrossProcessFileLock] = []
        try:
            locks, reason = acquire_idle_locks()
            if not locks:
                if not apply:
                    print("not idle:", reason, flush=True)
                    return
                if reason != previous_reason:
                    print("waiting:", reason, flush=True)
                    previous_reason = reason
            elif not apply:
                print("idle: owner, submission, layout and task locks verified", flush=True)
                return
            else:
                if listeners() != {8121: pid, 8122: pid}:
                    raise RuntimeError("service listeners changed during the idle check")
                print("idle confirmed; restarting service", flush=True)
                os.kill(pid, signal.SIGTERM)
                kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
                kernel.WaitForSingleObject.restype = ctypes.c_uint32
                if kernel.WaitForSingleObject(handle, 15000) != 0:
                    raise RuntimeError("old service has not exited; refusing to start a second instance")
                break
        finally:
            close_locks(locks)
            kernel.CloseHandle(ctypes.c_void_p(handle))
        time.sleep(5)

    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    process = subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "dual_server.py")], cwd=str(ROOT),
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=flags, close_fds=True)
    print("new service launched", flush=True)
    wait_for_new_service(process)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    run(args.pid, args.apply)
