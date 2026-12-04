from __future__ import annotations

import socket
import threading
import time

import uvicorn

import main as application
from main import CrossProcessFileLock, append_system_log


SERVER_PORT_PAIRS = ((8121, 8122), (8123, 8124), (8125, 8126), (8127, 8128))


def unavailable_bindings(bindings: tuple[tuple[str, int], ...]) -> list[str]:
    unavailable: list[str] = []
    for host, port in bindings:
        # A local TCP port can also appear as the source port of an unrelated
        # outbound connection (for example a proxy).  Binding a probe socket
        # therefore reports false conflicts.  Only an actual local listener
        # should prevent the service from starting.
        probe_host = "127.0.0.1" if host in {"127.0.0.1", "0.0.0.0"} else host
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.25)
            try:
                if sock.connect_ex((probe_host, port)) == 0:
                    unavailable.append(f"{host}:{port}")
            except OSError:
                pass
    return unavailable


def can_bind(host: str, port: int) -> bool:
    """Check a candidate listener without changing system state."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
            return True
        except OSError:
            return False


def select_server_bindings() -> tuple[tuple[str, int], ...]:
    for local_port, portal_port in SERVER_PORT_PAIRS:
        bindings = (("127.0.0.1", local_port), ("0.0.0.0", portal_port))
        if not unavailable_bindings(bindings) and all(can_bind(*binding) for binding in bindings):
            return bindings
    raise RuntimeError("没有可用的本机/访客服务端口")


def local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except Exception:
        return "本机IP"


def run_server(host: str, port: int) -> None:
    try:
        config = uvicorn.Config(
            "main:app",
            host=host,
            port=port,
            log_level="warning",
            access_log=False,
            use_colors=False,
        )
        uvicorn.Server(config).run()
    except Exception as exc:
        details = {"host": host, "port": port, "error": str(exc)}
        try:
            append_system_log("dual_server_thread_failed", details)
        except Exception:
            pass
        print(f"Service thread failed on {host}:{port}: {exc}", flush=True)
        raise


def main() -> int:
    instance_lock = CrossProcessFileLock("dual_server")
    try:
        if not instance_lock.acquire():
            print("The dual-port service is already starting or running.", flush=True)
            return 1
    except Exception as exc:
        details = {"phase": "instance_lock", "path": str(instance_lock.path), "error": str(exc)}
        try:
            append_system_log("dual_server_startup_failed", details)
        except Exception:
            pass
        print(f"Service startup failed while opening the instance lock: {exc}", flush=True)
        return 1

    try:
        bindings = select_server_bindings()
    except RuntimeError as exc:
        instance_lock.release()
        print(f"Service startup aborted: {exc}", flush=True)
        return 1

    local_port = bindings[0][1]
    portal_port = bindings[1][1]
    # Access control in main.py distinguishes the local and visitor servers
    # by their ports. Keep that distinction correct when a fallback pair is
    # needed because another process reserved the preferred ports.
    application.LOCAL_PORT = local_port
    application.PORTAL_PORT = portal_port
    ip = local_ip()
    print(f"本机地址: http://127.0.0.1:{local_port}", flush=True)
    print(f"访客地址: http://{ip}:{portal_port}", flush=True)
    servers = [threading.Thread(target=run_server, args=binding, daemon=True) for binding in bindings]
    for thread in servers:
        thread.start()
    try:
        while any(thread.is_alive() for thread in servers):
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("正在关闭服务...", flush=True)
    finally:
        instance_lock.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
