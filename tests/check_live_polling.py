import argparse
from concurrent.futures import ThreadPoolExecutor
import http.cookiejar
import json
import math
import threading
import time
import urllib.request


def percentile(values, ratio):
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, math.ceil(len(ordered) * ratio) - 1))]


def create_client(base_url, user_id=""):
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    if user_id:
        request = urllib.request.Request(
            base_url + "/api/admin/switch-user",
            data=json.dumps({"user_id": user_id}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(request, timeout=15) as response:
            json.load(response)
    return opener


def run_client(name, opener, base_url, task_path, deadline, metrics, lock):
    routes = {
        "realtime": ("/api/realtime/status", 2.0),
        "queue": ("/api/process/queue/status", 5.0),
        "tasks": (task_path, 10.0),
        "latest": ("/api/process/jobs/latest", 15.0),
    }
    next_run = {key: time.monotonic() for key in routes}
    while time.monotonic() < deadline:
        now = time.monotonic()
        due = [key for key in routes if next_run[key] <= now]
        if not due:
            time.sleep(min(0.2, max(0.01, min(next_run.values()) - now)))
            continue
        for key in due:
            path, interval = routes[key]
            started_at = time.perf_counter()
            error = ""
            try:
                with opener.open(base_url + path, timeout=25) as response:
                    json.load(response)
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            elapsed_ms = (time.perf_counter() - started_at) * 1000
            with lock:
                metrics.setdefault(key, []).append(elapsed_ms)
                if error:
                    metrics.setdefault("errors", []).append({"client": name, "route": key, "error": error})
            next_run[key] = max(next_run[key] + interval, time.monotonic())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8121")
    parser.add_argument("--duration", type=int, default=300)
    args = parser.parse_args()
    client_specs = [
        ("admin", "", "/api/tasks"),
        ("large-user", "user_0a709d0a", "/api/tasks?scope=date&date=2026-09-09"),
        ("user-786", "user_786a5f2e", "/api/tasks"),
        ("user-basic", "user", "/api/tasks"),
    ]
    clients = [
        (name, create_client(args.base_url, user_id), task_path)
        for name, user_id, task_path in client_specs
    ]
    metrics = {"errors": []}
    lock = threading.Lock()
    deadline = time.monotonic() + max(1, args.duration)
    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        futures = [
            pool.submit(run_client, name, opener, args.base_url, task_path, deadline, metrics, lock)
            for name, opener, task_path in clients
        ]
        next_report = time.monotonic() + 30
        while any(not future.done() for future in futures):
            time.sleep(1)
            if time.monotonic() >= next_report:
                with lock:
                    calls = sum(len(metrics.get(key, [])) for key in ("realtime", "queue", "tasks", "latest"))
                    errors = len(metrics["errors"])
                print(json.dumps({"elapsed_seconds": args.duration - max(0, int(deadline - time.monotonic())), "calls": calls, "errors": errors}), flush=True)
                next_report += 30
        for future in futures:
            future.result()
    summary = {
        key: {
            "calls": len(metrics.get(key, [])),
            "max_ms": round(max(metrics.get(key, [0.0])), 2),
            "p95_ms": round(percentile(metrics.get(key, []), 0.95), 2),
        }
        for key in ("realtime", "queue", "tasks", "latest")
    }
    summary["errors"] = metrics["errors"]
    print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
