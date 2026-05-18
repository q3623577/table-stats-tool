from __future__ import annotations

import argparse
import ctypes
import json
import os
import socket
import subprocess
import sys
import time
import webbrowser
from contextlib import suppress
from pathlib import Path

import httpx
import uvicorn

from table_stats_tool.main import create_app
from table_stats_tool.runtime import DEFAULT_PORT, RuntimeConfig, resolve_runtime_config

STATE_FILENAME = "launcher-state.json"
LOCK_FILENAME = "launcher.lock"
HEALTH_PATH = "/health"
HEALTH_TIMEOUT_SECONDS = 20.0
PORT_SCAN_LIMIT = 20


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    config = resolve_runtime_config()
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else config.data_dir
    runtime = RuntimeConfig(
        host=args.host or config.host,
        preferred_port=args.port or config.preferred_port,
        data_dir=data_dir,
    )

    if args.serve:
        return _run_server(runtime)
    return _launch_application(runtime)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Launch the Table Stats Tool desktop app.")
    parser.add_argument("--serve", action="store_true", help="Run the local FastAPI server instead of launching the browser.")
    parser.add_argument("--host", default=None, help="Server host.")
    parser.add_argument("--port", type=int, default=None, help="Preferred server port.")
    parser.add_argument("--data-dir", default=None, help="Override the local data directory.")
    return parser


def _run_server(config: RuntimeConfig) -> int:
    config.data_dir.mkdir(parents=True, exist_ok=True)
    _ensure_background_stdio(config.data_dir.parent / "logs")
    app = create_app(config.data_dir)
    server_config = uvicorn.Config(
        app,
        host=config.host,
        port=config.preferred_port,
        log_level="warning",
        access_log=False,
        log_config=None,
        loop="asyncio",
    )
    uvicorn.Server(server_config).run()
    return 0


def _launch_application(config: RuntimeConfig) -> int:
    app_root = config.data_dir.parent
    app_root.mkdir(parents=True, exist_ok=True)
    state_path = app_root / STATE_FILENAME

    with _launcher_lock(app_root / LOCK_FILENAME):
        existing_port = _find_running_port(config, state_path)
        if existing_port is not None:
            _open_browser(config.host, existing_port)
            return 0

        port = _find_available_port(config.host, _read_last_port(state_path) or config.preferred_port)
        process = _spawn_server_process(config, port)

        if not _wait_for_health(config.host, port, timeout_seconds=HEALTH_TIMEOUT_SECONDS):
            with suppress(Exception):
                process.terminate()
            _show_error(
                "表格统计工具启动失败。\n\n请检查端口占用、杀毒软件拦截，或稍后重试。"
            )
            return 1

        _write_last_port(state_path, port)
        _open_browser(config.host, port)
        return 0


def _find_running_port(config: RuntimeConfig, state_path: Path) -> int | None:
    candidate_ports = []
    last_port = _read_last_port(state_path)
    if last_port:
        candidate_ports.append(last_port)
    if config.preferred_port not in candidate_ports:
        candidate_ports.append(config.preferred_port)

    for port in candidate_ports:
        if _wait_for_health(config.host, port, timeout_seconds=0.8):
            _write_last_port(state_path, port)
            return port
    return None


def _read_last_port(state_path: Path) -> int | None:
    if not state_path.exists():
        return None
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    port = payload.get("last_port")
    if isinstance(port, int) and 1 <= port <= 65535:
        return port
    return None


def _write_last_port(state_path: Path, port: int) -> None:
    state_path.write_text(json.dumps({"last_port": port}, ensure_ascii=False, indent=2), encoding="utf-8")


def _find_available_port(host: str, starting_port: int) -> int:
    candidates = [starting_port]
    if DEFAULT_PORT not in candidates:
        candidates.append(DEFAULT_PORT)
    candidates.extend(port for port in range(starting_port + 1, starting_port + PORT_SCAN_LIMIT + 1))

    seen: set[int] = set()
    for port in candidates:
        if port in seen:
            continue
        seen.add(port)
        if _port_is_available(host, port):
            return port
    raise RuntimeError("No available local port was found.")


def _port_is_available(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        return sock.connect_ex((host, port)) != 0


def _spawn_server_process(config: RuntimeConfig, port: int) -> subprocess.Popen:
    command = _build_server_command(config, port)
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    return subprocess.Popen(
        command,
        cwd=str(Path(__file__).resolve().parents[2]),
        creationflags=creationflags,
    )


def _build_server_command(config: RuntimeConfig, port: int) -> list[str]:
    if getattr(sys, "frozen", False):
        executable = Path(sys.executable)
        return [
            str(executable),
            "--serve",
            "--host",
            config.host,
            "--port",
            str(port),
            "--data-dir",
            str(config.data_dir),
        ]

    return [
        sys.executable,
        "-m",
        "table_stats_tool.desktop",
        "--serve",
        "--host",
        config.host,
        "--port",
        str(port),
        "--data-dir",
        str(config.data_dir),
    ]


def _wait_for_health(host: str, port: int, timeout_seconds: float) -> bool:
    deadline = time.monotonic() + timeout_seconds
    url = f"http://{host}:{port}{HEALTH_PATH}"
    while time.monotonic() < deadline:
        try:
            response = httpx.get(url, timeout=0.6)
            if response.status_code == 200 and response.json().get("status") == "ok":
                return True
        except Exception:
            time.sleep(0.25)
            continue
        time.sleep(0.1)
    return False


def _open_browser(host: str, port: int) -> None:
    webbrowser.open(f"http://{host}:{port}/")


class _launcher_lock:
    def __init__(self, path: Path):
        self.path = path
        self.handle = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("a+b")
        self.handle.seek(0)
        if os.name == "nt":
            import msvcrt

            while True:
                try:
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.15)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.handle is None:
            return
        if os.name == "nt":
            import msvcrt

            self.handle.seek(0)
            with suppress(OSError):
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
        self.handle.close()


def _show_error(message: str) -> None:
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, message, "表格统计工具", 0x10)
        return
    print(message, file=sys.stderr)


def _ensure_background_stdio(log_dir: Path) -> None:
    if sys.stdout is not None and sys.stderr is not None and not getattr(sys, "frozen", False):
        return

    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "server.log"
    log_stream = log_path.open("a", encoding="utf-8")
    if sys.stdout is None or getattr(sys, "frozen", False):
        sys.stdout = log_stream
    if sys.stderr is None or getattr(sys, "frozen", False):
        sys.stderr = log_stream


if __name__ == "__main__":
    raise SystemExit(main())
