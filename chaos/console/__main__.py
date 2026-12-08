"""python -m console [--port 8090] (from chaos/; make console). Binds 127.0.0.1 only."""

from __future__ import annotations

import argparse
import os
import sys

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="console", description="ShopLite console")
    parser.add_argument("--host", default="127.0.0.1", help="loopback only")
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args(argv)
    if args.host not in LOOPBACK:
        print(f"console: refusing to bind {args.host}: 127.0.0.1 only", file=sys.stderr)
        return 2
    os.environ["OTEL_SDK_DISABLED"] = "true"  # belt and braces: nothing here uses it

    import uvicorn

    from .app import create_app
    from .backend import install_output_router

    install_output_router()
    print(f"ShopLite console on http://{args.host}:{args.port}", flush=True)
    uvicorn.run(create_app(), host=args.host, port=args.port, access_log=False,
                log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
