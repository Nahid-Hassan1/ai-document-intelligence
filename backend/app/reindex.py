"""Rebuild the semantic search index (all invoice embeddings), e.g. after changing the
embedding text or model:

    docker compose run --rm api python -m app.reindex
"""
from __future__ import annotations

import sys

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .db import session_factory
from .db.models import Invoice
from .services import _embed


def main(batch: int = 50) -> int:
    with session_factory()() as session:
        rows = session.scalars(select(Invoice).options(selectinload(Invoice.line_items))).all()
        for i in range(0, len(rows), batch):
            warning = _embed(rows[i:i + batch])
            if warning:
                print(f"!! {warning}")
                return 1
        session.commit()
    print(f"Re-indexed {len(rows)} invoices.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
