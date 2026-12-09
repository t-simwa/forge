from __future__ import annotations

import socket
import threading
from typing import Any

from .config import Config
from .core import ForgeError
from .ui import make_server


def available() -> bool:
    try:
        import webview  # noqa: F401
    except ImportError:
        return False
    return True


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def open_desktop(config: Config, ref: str | None = None, port: int = 0) -> dict[str, Any]:
    try:
        import webview
    except ImportError as exc:
        raise ForgeError(
            'pywebview is not installed. Install it with `pip install "forge-engine[desktop]"`.',
            "desktop_dependency",
        ) from exc
    server, project = make_server(config, ref, port or _free_port())
    actual_port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{actual_port}/"
    window = webview.create_window(
        f"Forge — {project['name']}",
        url,
        width=1440,
        height=920,
        min_size=(980, 700),
        text_select=True,
    )
    try:
        webview.start()
    except Exception as exc:
        raise ForgeError(f"desktop window failed: {exc}", "desktop_start") from exc
    finally:
        server.shutdown()
        server.server_close()
    return {"ok": True, "project": project["id"], "url": url, "window": bool(window)}


def status() -> dict[str, Any]:
    return {
        "available": available(),
        "backend": "pywebview",
        "install": 'pip install "forge-engine[desktop]"',
    }
