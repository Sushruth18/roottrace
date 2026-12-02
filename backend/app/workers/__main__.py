"""Entry point: `python -m app.workers [--concurrency N]`."""

from __future__ import annotations

import argparse

from app.config import get_settings
from app.core.logging import configure_logging
from app.db.session import make_engine, make_session_factory
from app.workers.handlers import register_handlers
from app.workers.loop import run_worker


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.workers", description=__doc__)
    parser.add_argument(
        "--concurrency", type=_positive, default=1, help="worker threads (default 1)"
    )
    args = parser.parse_args()

    configure_logging()
    settings = get_settings()
    # One connection per thread, plus one for stale recovery and a spare.
    engine = make_engine(settings, pool_size=args.concurrency + 2)
    try:
        run_worker(
            make_session_factory(engine),
            settings,
            args.concurrency,
            register_handlers(),
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
