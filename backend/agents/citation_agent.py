# Citation agent
"""
ClientIQ — Citation Agent
Builds structured evidence metadata from SQL rows and retrieved chunks.
Citation metadata remains separate from the synthesized response.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List

from backend.graph.state import Citation, GraphState, RetrievedChunk, record_agent_outcome
from backend.utils.helpers import truncate_text
from backend.utils.logger import logger


class CitationAgent:
    """Collect provenance for the evidence used by response synthesis."""

    def __init__(self):
        self.name = "citation_agent"

    def run(self, state: GraphState) -> GraphState:
        """Build citations while preserving the original evidence identifiers."""
        chunks: List[RetrievedChunk] = state.get("retrieved_chunks", [])
        citations: List[Citation] = []
        retrieved_at = datetime.now(timezone.utc).isoformat()

        for chunk in chunks:
            source_type = str(chunk.get("source_type") or "document")
            source = str(chunk.get("source") or "Unknown")
            company = chunk.get("company_name")
            if company:
                source = f"{company} · {source_type} · {source}"
            occurred_at = chunk.get("occurred_at")
            if occurred_at:
                source = f"{source} · {str(occurred_at)[:10]}"

            retrieval_info: Dict[str, Any] = {"method": "hybrid_vector"}
            if chunk.get("score") is not None:
                retrieval_info["relevance_score"] = chunk["score"]
            if occurred_at:
                retrieval_info["occurred_at"] = occurred_at
            if chunk.get("company_id"):
                retrieval_info["company_id"] = chunk["company_id"]

            citations.append({
                "source": source,
                "source_id": str(chunk.get("source_id") or ""),
                "source_type": source_type,
                "chunk_id": str(chunk.get("chunk_id") or ""),
                "score": chunk.get("score"),
                "excerpt": truncate_text(str(chunk.get("text") or ""), 500),
                "retrieval_info": retrieval_info,
                "retrieved_at": retrieved_at,
            })

        sql_query_id = state.get("query_execution_id")
        for index, row in enumerate(state.get("sql_results", [])[:5], start=1):
            record_id = row.get("source_id") or row.get("meeting_id") or row.get("id") or ""
            source_type = row.get("source_type") or ("meeting" if row.get("meeting_id") else "CRM record")
            source = str(row.get("company_name") or "TiDB CRM")
            if row.get("title"):
                source = f"{source} · {source_type} · {row['title']}"
            occurred_at = row.get("scheduled_at") or row.get("occurred_at") or ""
            if occurred_at:
                source = f"{source} · {str(occurred_at)[:10]}"

            excerpt_fields = [
                str(row[key]).strip()
                for key in ("notes", "summary", "description", "action_items")
                if row.get(key)
            ]
            excerpt = " | ".join(excerpt_fields) or ", ".join(
                f"{key}: {value}"
                for key, value in row.items()
                if value is not None and key not in {"meeting_id", "id", "source_id"}
            )
            citations.append({
                "source": source,
                "source_id": str(record_id),
                "source_type": str(source_type),
                "chunk_id": str(record_id),
                "score": None,
                "excerpt": truncate_text(excerpt, 500),
                "retrieval_info": {
                    "method": "sql",
                    "query_execution_id": sql_query_id,
                    "query": state.get("sql_query", ""),
                    "row_index": index,
                },
                "retrieved_at": retrieved_at,
            })

        state["citations"] = citations
        state["evidence_provenance"] = [
            {
                "source_id": citation["source_id"],
                "source_type": citation["source_type"],
                "chunk_id": citation["chunk_id"],
                "excerpt": citation["excerpt"],
                "retrieval_info": citation["retrieval_info"],
            }
            for citation in citations
        ]
        record_agent_outcome(
            state,
            self.name,
            "success" if citations else "no_data",
            citations,
        )

        logger.info("[Citation] {} evidence citations built", len(citations))
        state.setdefault("agent_trace", []).append(self.name)
        return state
