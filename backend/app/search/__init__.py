"""Task 5 - keyword filtering and semantic search over processed invoices.

keyword  : structured filters + PostgreSQL full-text search over invoice fields and document text
semantic : pgvector cosine similarity between the query embedding and invoice embeddings
hybrid   : both, merged with Reciprocal Rank Fusion (robust, needs no score calibration)
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..db.models import Document, DocumentPage, Invoice
from ..config import app_settings
from .embeddings import get_embedder


@dataclass
class SearchFilters:
    supplier: str | None = None
    customer: str | None = None
    invoice_number: str | None = None
    currency: str | None = None
    status: str | None = None          # valid | needs_review
    date_from: date | None = None
    date_to: date | None = None
    min_total: float | None = None
    max_total: float | None = None
    file_type: str | None = None


def _apply_filters(stmt: Select, f: SearchFilters) -> Select:
    conds = []
    if f.supplier:
        conds.append(Invoice.supplier_name.ilike(f"%{f.supplier}%"))
    if f.customer:
        conds.append(Invoice.customer_name.ilike(f"%{f.customer}%"))
    if f.invoice_number:
        conds.append(Invoice.invoice_number.ilike(f"%{f.invoice_number}%"))
    if f.currency:
        conds.append(Invoice.currency == f.currency.upper())
    if f.status:
        conds.append(Invoice.validation_status == f.status)
    if f.date_from:
        conds.append(Invoice.invoice_date >= f.date_from)
    if f.date_to:
        conds.append(Invoice.invoice_date <= f.date_to)
    if f.min_total is not None:
        conds.append(Invoice.total >= f.min_total)
    if f.max_total is not None:
        conds.append(Invoice.total <= f.max_total)
    if f.file_type:
        conds.append(Document.file_type == f.file_type.lower())
    return stmt.where(and_(*conds)) if conds else stmt


def _base() -> Select:
    return (select(Invoice).join(Document, Invoice.document_id == Document.id)
            .options(selectinload(Invoice.document), selectinload(Invoice.issues), selectinload(Invoice.line_items)))


def keyword_search(session: Session, q: str | None, f: SearchFilters, limit: int = 50) -> list[tuple[Invoice, float]]:
    stmt = _apply_filters(_base(), f)
    if q and q.strip():
        tsq = func.websearch_to_tsquery("simple", q)
        page_match = exists().where(DocumentPage.document_id == Invoice.document_id, DocumentPage.text_tsv.op("@@")(tsq))
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Invoice.search_tsv.op("@@")(tsq), page_match, Invoice.invoice_number.ilike(like),
                              Invoice.supplier_name.ilike(like), Invoice.customer_name.ilike(like)))
        rank = func.ts_rank(Invoice.search_tsv, tsq) + 0.1
        rows = session.execute(stmt.add_columns(rank.label("score")).order_by(rank.desc(), Invoice.created_at.desc()).limit(limit)).all()
        return [(r[0], float(r[1])) for r in rows]
    rows = session.scalars(stmt.order_by(Invoice.created_at.desc()).limit(limit)).all()
    return [(r, 1.0) for r in rows]


def semantic_search(session: Session, q: str, f: SearchFilters, limit: int = 50) -> list[tuple[Invoice, float]]:
    vec = get_embedder().embed([q], query=True)[0]
    dist = Invoice.embedding.cosine_distance(vec)
    stmt = _apply_filters(_base(), f).where(Invoice.embedding.is_not(None))
    rows = session.execute(stmt.add_columns(dist.label("d")).order_by(dist).limit(limit)).all()
    return [(r[0], round(1 - float(r[1]), 4)) for r in rows]


def hybrid_search(session: Session, q: str, f: SearchFilters, limit: int = 50, k: int = 60,
                  min_similarity: float | None = None) -> list[tuple[Invoice, float]]:
    """Keyword hits ranked with help from meaning (Reciprocal Rank Fusion). An invoice found only
    by meaning is added just when it is a strong match (SEMANTIC_MIN_SIMILARITY), so a search for
    "chair" does not also list every other invoice. If no invoice contains the words at all
    (e.g. "office furniture" when the invoices say "chair"), the meaning-based results are shown."""
    if min_similarity is None:
        min_similarity = app_settings().semantic_min_similarity
    kw = keyword_search(session, q, f, limit * 2)
    sem = semantic_search(session, q, f, limit * 2)
    if not kw:
        return sem[:limit]
    kw_ids = {inv.id for inv, _ in kw}
    fused: dict = {}
    for results in (kw, sem):
        for rank, (inv, s) in enumerate(results, start=1):
            if results is sem and inv.id not in kw_ids and s < min_similarity:
                continue
            entry = fused.setdefault(inv.id, [inv, 0.0])
            entry[1] += 1.0 / (k + rank)
    ordered = sorted(fused.values(), key=lambda e: e[1], reverse=True)[:limit]
    return [(inv, round(score, 5)) for inv, score in ordered]


def search(session: Session, q: str | None, mode: str, f: SearchFilters, limit: int = 50) -> list[tuple[Invoice, float]]:
    if mode == "semantic" and q:
        return semantic_search(session, q, f, limit)
    if mode == "hybrid" and q:
        return hybrid_search(session, q, f, limit)
    return keyword_search(session, q, f, limit)
