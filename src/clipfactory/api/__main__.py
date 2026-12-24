"""``python -m clipfactory.api``: serve the dashboard, or make a token for the agent."""
from __future__ import annotations

import argparse
import sys

from clipfactory.core.config import Config, ConfigError

from .auth import AgentKey
from .settings import settings


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m clipfactory.api", description="The dashboard and the HTTP API.")
    p.add_argument("command", nargs="?", choices=["serve", "agent-token"], default="serve", help="serve (default), or agent-token: make a new token for the agent; the old one stops working")
    p.add_argument("--config", help="config file; default: CLIPFACTORY_CONFIG")
    p.add_argument("--port", type=int)
    a = p.parse_args(argv)
    try:
        cfg = Config.load(a.config)
        own = settings(cfg)
    except ConfigError as e:
        print(f"The config cannot be used: {e}", file=sys.stderr)
        return 2
    if a.command == "agent-token":
        print(AgentKey(cfg.paths.data_dir).make())
        print("This is the only time it is shown. Give it to the agent as a secret, not in a file of the project.", file=sys.stderr)
        return 0
    import uvicorn

    from .app import create_app
    port = own.port if a.port is None else a.port
    print(f"Dashboard: http://{'localhost' if own.host in ('127.0.0.1', '::1') else own.host}:{port}", file=sys.stderr)
    uvicorn.run(create_app(cfg), host=own.host, port=port, access_log=False, server_header=False, log_level="warning", timeout_graceful_shutdown=3)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
