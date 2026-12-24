"""``python -m clipfactory.api``: serve the dashboard, or make a token for the agent. ``clipfactory serve`` is the same server."""
from __future__ import annotations

import argparse
import socket
import sys
from collections.abc import Callable

from clipfactory.core.config import Config, ConfigError

from .auth import AgentKey
from .settings import ApiSettings, settings


class CannotListen(RuntimeError):
    pass


def bind(own: ApiSettings, port: int | None = None) -> socket.socket:
    """Take the port first, so that an address is only printed when it is ours."""
    port = own.port if port is None else port
    family = socket.AF_INET6 if ":" in own.host else socket.AF_INET
    s = socket.socket(family, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind((own.host, port))
        s.listen(128)                                    # from here on nobody who has the address is turned away, only made to wait
    except OSError as e:
        s.close()
        raise CannotListen(f"port {port} on {own.host} cannot be used: {e.strerror or e}") from None
    return s


def address(own: ApiSettings, port: int) -> str:
    host = "localhost" if own.host in ("127.0.0.1", "::1") else own.host
    return f"http://{f'[{host}]' if ':' in host else host}:{port}"


def serve(cfg: Config, port: int | None = None, *, ready: Callable[[str], None]) -> None:
    """Run until SIGTERM or Ctrl-C. ``ready`` gets the address once the port is ours."""
    import uvicorn

    from .app import create_app
    own = settings(cfg)
    s = bind(own, port)
    try:
        app = create_app(cfg)
        ready(address(own, s.getsockname()[1]))
        uvicorn.Server(uvicorn.Config(app, access_log=False, server_header=False, log_level="warning", timeout_graceful_shutdown=3)).run(sockets=[s])
    finally:
        s.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m clipfactory.api", description="The dashboard and the HTTP API.")
    p.add_argument("command", nargs="?", choices=["serve", "agent-token"], default="serve", help="serve (default), or agent-token: make a new token for the agent; the old one stops working")
    p.add_argument("--config", help="config file; default: CLIPFACTORY_CONFIG")
    p.add_argument("--port", type=int)
    a = p.parse_args(argv)
    try:
        cfg = Config.load(a.config)
        settings(cfg)
    except ConfigError as e:
        print(f"The config cannot be used: {e}", file=sys.stderr)
        return 2
    if a.command == "agent-token":
        print(AgentKey(cfg.paths.data_dir).make())
        print("This is the only time it is shown. Give it to the agent as a secret, not in a file of the project.", file=sys.stderr)
        return 0
    try:
        serve(cfg, a.port, ready=lambda url: print(f"Dashboard: {url}", file=sys.stderr, flush=True))
    except CannotListen as e:
        print(f"{e}. Choose another one with --port.", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
