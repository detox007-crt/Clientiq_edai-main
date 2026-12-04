"""Index all client communications and contract documents into Pinecone."""

import asyncio
from typing import Any, Callable, Dict, List

from sqlalchemy import select

from backend.database.connection import get_db_session
from backend.database.models import Company, Contract, Email, Meeting, CallTranscript, SupportTicket
from backend.rag.chunker import chunker
from backend.rag.embedder import embedder
from backend.rag.pinecone_store import pinecone_store
from backend.utils.config import settings
from backend.utils.logger import logger


PAGE_SIZE = 250


def _iso(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value or "")


def _document(source_type: str, record: Any, company_name: str, title: str,
              text: str, occurred_at: Any, attributes: Dict[str, Any] = None) -> Dict[str, Any]:
    """Build a consistent, flat Pinecone metadata shape for filtering and citations."""
    occurred = _iso(occurred_at)
    year = occurred_at.year if hasattr(occurred_at, "year") else None
    metadata = {
        "source_type": source_type,
        "source_id": str(record.id),
        "company_id": str(record.company_id),
        "company_name": str(company_name or ""),
        "title": str(title or source_type.title())[:200],
        "occurred_at": occurred,
    }
    if isinstance(year, int):
        metadata["fiscal_year"] = year
    metadata.update({key: value for key, value in (attributes or {}).items() if value is not None})
    return {
        "text": f"{source_type.title()}: {title}\n\n{text or ''}",
        "source": str(title or source_type.title())[:200],
        "source_type": source_type,
        "source_id": str(record.id),
        "company_id": str(record.company_id),
        "metadata": metadata,
    }


async def _index_all(session, model, statement, transform: Callable, label: str) -> int:
    """Page through every row so indexing is bounded in memory and has no row cap."""
    count = 0
    offset = 0
    while True:
        result = await session.execute(
            statement.order_by(model.id).offset(offset).limit(PAGE_SIZE)
        )
        rows = result.all()
        if not rows:
            break
        documents = [transform(record, company_name) for record, company_name in rows]
        count += _chunk_embed_upsert(documents, label)
        offset += len(rows)
        logger.info("[Indexer] {} processed: {} records", label, offset)
    return count


async def fetch_and_index_emails(session) -> int:
    stmt = select(Email, Company.name).join(Company, Company.id == Email.company_id)
    return await _index_all(session, Email, stmt, lambda e, name: _document(
        "email", e, name, e.subject, e.body, e.sent_at,
        {"direction": e.direction, "sentiment_label": e.sentiment_label},
    ), "emails")


async def fetch_and_index_meetings(session) -> int:
    stmt = select(Meeting, Company.name).join(Company, Company.id == Meeting.company_id)
    return await _index_all(session, Meeting, stmt, lambda m, name: _document(
        "meeting", m, name, m.title,
        "\n".join(filter(None, [m.notes, "Attendees: " + str(m.attendees or ""),
                               "Action items: " + str(m.action_items or "")])),
        m.scheduled_at, {"meeting_type": m.meeting_type},
    ), "meetings")


async def fetch_and_index_calls(session) -> int:
    stmt = select(CallTranscript, Company.name).join(Company, Company.id == CallTranscript.company_id)
    return await _index_all(session, CallTranscript, stmt, lambda c, name: _document(
        "call", c, name, f"{c.call_type} call {str(c.id)[:8]}",
        "\n".join(filter(None, [c.transcript, c.summary, "Key topics: " + str(c.key_topics or "")])),
        c.called_at, {"call_type": c.call_type},
    ), "calls")


async def fetch_and_index_tickets(session) -> int:
    stmt = select(SupportTicket, Company.name).join(Company, Company.id == SupportTicket.company_id)
    return await _index_all(session, SupportTicket, stmt, lambda t, name: _document(
        "ticket", t, name, f"{t.ticket_number}: {t.title}",
        "\n".join(filter(None, [t.description, "Resolution: " + str(t.resolution or "Pending")])),
        t.opened_at, {"priority": t.priority, "status": t.status, "category": t.category},
    ), "tickets")


async def fetch_and_index_contracts(session) -> int:
    stmt = select(Contract, Company.name).join(Company, Company.id == Contract.company_id)
    return await _index_all(session, Contract, stmt, lambda c, name: _document(
        "contract", c, name, c.title,
        f"Type: {c.contract_type}; Value: {c.value} {c.currency}; Status: {c.status}\n{c.terms_text or ''}",
        c.start_date, {"contract_type": c.contract_type, "status": c.status,
                       "value": float(c.value) if c.value is not None else None,
                       "currency": c.currency},
    ), "contracts")


def _chunk_embed_upsert(documents: List[Dict], label: str) -> int:
    if not documents:
        return 0
    chunks = chunker.chunk_batch(documents)
    if not chunks:
        return 0

    embeddings = embedder.embed_batch(
        [chunk.text for chunk in chunks], batch_size=64, show_progress=False
    )
    if len(embeddings) != len(chunks):
        raise RuntimeError(f"Embedding count mismatch for {label}: {len(embeddings)} != {len(chunks)}")

    vectors = []
    for chunk, vector in zip(chunks, embeddings):
        # Keep only Pinecone filter fields and a bounded content field; avoid nested
        # metadata and null values, which are awkward to filter and inflate records.
        metadata = {
            "text": chunk.text[:1500],
            "source": chunk.source[:200],
            "source_type": chunk.source_type,
            "source_id": chunk.source_id,
            "company_id": chunk.company_id,
            **chunk.metadata,
        }
        vectors.append({"id": chunk.chunk_id, "values": vector, "metadata": metadata})

    return pinecone_store.upsert(vectors, batch_size=settings.pinecone_upsert_batch_size)


async def main():
    logger.info("Starting complete ClientIQ document indexing")
    total = 0
    async with get_db_session() as session:
        for index_function in (
            fetch_and_index_emails,
            fetch_and_index_meetings,
            fetch_and_index_calls,
            fetch_and_index_tickets,
            fetch_and_index_contracts,
        ):
            total += await index_function(session)

    stats = pinecone_store.get_stats()
    logger.info("Indexing finished | current run upserted={} | index stats={}", total, stats)
    print(f"\nUpserted {total} vectors into Pinecone index '{pinecone_store.index_name}'")
    print(f"Index stats: {stats}")


if __name__ == "__main__":
    asyncio.run(main())
