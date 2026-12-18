"""Background worker entry point: `python -m app.worker`.

Run several of these (or scale the docker-compose `worker` service) to process
documents in parallel; Redis distributes the jobs.
"""
from __future__ import annotations

import logging

from redis import Redis
from rq import Queue, Worker

from .config import app_settings
from .db import init_db


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    init_db()
    conn = Redis.from_url(app_settings().redis_url)
    Worker([Queue("documents", connection=conn)], connection=conn).work(with_scheduler=True)


if __name__ == "__main__":
    main()
