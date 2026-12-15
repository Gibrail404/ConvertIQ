"""Run a worker as its own process: `python -m convertiq.worker` (set CONVERTIQ_WORKER=off on the API service so only this process takes jobs)."""
from __future__ import annotations

import logging
import signal
import threading

from .api import build_worker


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    worker = build_worker()
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())          # finish the current job, then exit: its lease protects it if we are killed
    worker.loop(stop)


if __name__ == "__main__":
    main()
