# Retrieval agent
"""
ClientIQ — Retrieval Agent
Performs hybrid RAG: semantic search via Pinecone + optional SQL context fusion.
Returns ranked, deduplicated chunks to the shared state.
"""

from backend.graph.state import GraphState, RetrievedChunk, record_agent_outcome
from backend.rag.hybrid_retriever import HybridRetriever
from backend.rag.context_fusion import ContextFusion
from backend.services.date_resolution import extract_query_date, strip_query_date
from backend.services.permissions import permissions_for_role, redact_pii
from backend.utils.logger import logger
import re
import time
from datetime import datetime


class RetrievalAgent:
    """
    Retrieval Agent — Hybrid RAG.

    Combines:
    - Pinecone vector search (semantic similarity)
    - SQL-backed metadata filtering (company, date range, source type)
    - Context fusion (merges and ranks results)
    """

    def __init__(self):
        self.retriever = HybridRetriever()
        self.fusion = ContextFusion()
        self.name = "retrieval_agent"

    def run(self, state: GraphState) -> GraphState:
        """Execute hybrid retrieval and fuse results."""
        query = state["user_query"]
        logger.info("[Retrieval] Running hybrid RAG for: {}", query[:80])
        started = time.perf_counter()
        started_at = datetime.now().astimezone().isoformat()

        entity_context = state.get("entity_context", {})
        permissions = permissions_for_role(state.get("user_role", "viewer"))
        requested_date = extract_query_date(query)

        # Build metadata filter from context
        metadata_filter = {}
        if entity_context.get("company_id"):
            metadata_filter["company_id"] = {"$eq": entity_context["company_id"]}
        elif entity_context.get("company_name"):
            metadata_filter["company_name"] = {"$eq": entity_context["company_name"]}
        requested_source = entity_context.get("source_type")
        if not requested_source:
            source = re.search(r"\b(meeting|email|call|ticket|contract)s?\b", query.lower())
            requested_source = source.group(1) if source else None
        year = re.search(r"\b(?:fy|fiscal year|financial year)\s*(20\d{2})\b", query.lower())
        if year:
            metadata_filter["fiscal_year"] = {"$eq": int(year.group(1))}
        elif requested_date:
            metadata_filter["fiscal_year"] = {"$eq": requested_date.year}

        allowed_source_types = ["meeting", "ticket"]
        if permissions["read_emails"]:
            allowed_source_types.append("email")
        if permissions["read_calls"]:
            allowed_source_types.append("call")
        if permissions["read_contracts"]:
            allowed_source_types.append("contract")

        if requested_source:
            if requested_source not in allowed_source_types:
                raise PermissionError("Requested source type is not permitted for this role.")
            metadata_filter["source_type"] = {"$eq": requested_source}
        else:
            metadata_filter["source_type"] = {"$in": allowed_source_types}

        retrieval_query = strip_query_date(query)
        company_mention = entity_context.get("requested_company_name")
        if company_mention:
            retrieval_query = re.sub(
                re.escape(company_mention),
                " ",
                retrieval_query,
                flags=re.IGNORECASE,
            )

        state["retrieved_chunks"] = []
        state["retrieval_metadata"] = {
            "query_execution_id": state.get("query_execution_id"),
            "query": retrieval_query,
            "metadata_filter": metadata_filter,
            "occurred_on": requested_date.isoformat() if requested_date else None,
            "started_at": started_at,
        }

        # Retrieve from Pinecone. A clean empty result is no_data; exceptions
        # and malformed output are recorded as failures instead of empty hits.
        chunks: list[RetrievedChunk] = []
        error = None
        malformed_count = 0
        try:
            raw_chunks = self.retriever.retrieve(
                query=retrieval_query,
                top_k=state.get("routing_metadata", {}).get("top_k", 5),
                metadata_filter=metadata_filter,
                occurred_on=requested_date.isoformat() if requested_date else None,
            )
            if not isinstance(raw_chunks, list):
                raise TypeError("Retrieval returned malformed output; expected a list of chunks")

            for raw_chunk in raw_chunks:
                if not isinstance(raw_chunk, dict) or not isinstance(raw_chunk.get("text"), str):
                    malformed_count += 1
                    continue
                chunk = dict(raw_chunk)
                score = chunk.get("score")
                if score is not None:
                    try:
                        chunk["score"] = float(score)
                    except (TypeError, ValueError):
                        malformed_count += 1
                        continue
                chunks.append(chunk)

            if malformed_count and not chunks:
                raise TypeError("Retrieval returned only malformed chunks")
            if not permissions["read_pii"]:
                chunks = [
                    {**chunk, "text": redact_pii(chunk.get("text", ""))}
                    for chunk in chunks
                ]
            state["retrieved_chunks"] = chunks
            logger.info("[Retrieval] Retrieved {} chunks from Pinecone", len(chunks))
            status = "partial" if malformed_count else ("success" if chunks else "no_data")
            if malformed_count:
                error = f"Ignored {malformed_count} malformed retrieval chunk(s); valid chunks were retained"
            record_agent_outcome(state, self.name, status, chunks, error)
        except Exception as e:
            error = str(e) or e.__class__.__name__
            logger.error("[Retrieval] Retrieval failed: {}", error)
            state["retrieved_chunks"] = []
            record_agent_outcome(state, self.name, "error", [], error)

        state["retrieval_metadata"].update({
            "status": state.get("agent_statuses", {}).get(self.name, "error"),
            "returned_count": len(state.get("retrieved_chunks", [])),
            "malformed_count": malformed_count,
            "completed_at": datetime.now().astimezone().isoformat(),
            "execution_time_ms": round((time.perf_counter() - started) * 1000, 2),
            "error": error,
        })

        # Fuse: merge SQL results + vector chunks into unified context
        fused = self.fusion.fuse(
            sql_results=state.get("sql_results", []),
            chunks=state.get("retrieved_chunks", []),
            query=query,
        )
        state["fused_context"] = fused

        state.setdefault("agent_trace", []).append(self.name)
        return state



