# SQL + semantic retrieval
"""
ClientIQ — Hybrid Retriever
Combines Pinecone semantic search with SQL metadata pre-filtering
to achieve accurate, context-aware document retrieval.
"""

import math
import re
from collections import Counter
from typing import List, Dict, Any, Optional
from backend.rag.embedder import embedder
from backend.rag.pinecone_store import pinecone_store
from backend.graph.state import RetrievedChunk
from backend.utils.config import settings
from backend.utils.logger import logger

_KEYWORD_STOP_WORDS = {
    "a", "about", "all", "an", "and", "are", "as", "at", "be", "by", "client",
    "clients", "company", "customer", "customers", "for", "from", "give", "has",
    "have", "i", "in", "is", "it", "last", "latest", "me", "meeting", "meetings",
    "notes", "of", "on", "please", "recent", "show", "summary", "tell", "the",
    "their", "this", "to", "what", "with",
}


class HybridRetriever:
    """
    Hybrid Retrieval combining:
    1. Semantic search (Pinecone dense vectors)
    2. Metadata filtering (company_id, source_type, date range)
    3. BM25 keyword reranking of the semantic candidate set
    4. Score-based filtering and deduplication
    """

    def __init__(self):
        self.top_k = settings.top_k_results

    def retrieve(
        self,
        query: str,
        top_k: int = None,
        metadata_filter: Optional[Dict] = None,
        min_score: float = 0.30,
        occurred_on: Optional[str] = None,
    ) -> List[RetrievedChunk]:
        """
        Execute hybrid retrieval for a query.

        Args:
            query: Natural language query
            top_k: Number of results to return
            metadata_filter: Pinecone metadata filter dict
            min_score: Minimum cosine similarity threshold
            occurred_on: Optional exact event date in YYYY-MM-DD format

        Returns:
            List of RetrievedChunk objects, ranked by score.
        """
        k = top_k or self.top_k

        # 1. Embed the query
        try:
            query_vector = embedder.embed(query)
        except Exception as e:
            logger.error("[HybridRetriever] Embedding failed: {}", e)
            raise

        # 2. Semantic search in Pinecone
        raw_results = pinecone_store.query(
            vector=query_vector,
            top_k=max(k * 20, 100) if occurred_on else max(k * 5, 25),
            metadata_filter=metadata_filter,
        )
        if occurred_on:
            raw_results = [
                result
                for result in raw_results
                if str(result.get("occurred_at", ""))[:10] == occurred_on
            ]

        # 3. Deduplicate before hybrid ranking; strong keyword matches can
        # rescue candidates that fall just below the dense-score threshold.
        seen_ids = set()
        unique = []
        for r in raw_results:
            cid = r.get("chunk_id", "")
            if cid not in seen_ids:
                seen_ids.add(cid)
                unique.append(r)

        # Combine dense similarity with BM25 keyword relevance within the
        # metadata-scoped semantic candidate set.
        keyword_scores = self._bm25_scores(
            query,
            [f"{r.get('source', '')} {r.get('text', '')}" for r in unique],
        )
        candidates = [
            (result, keyword_score)
            for result, keyword_score in zip(unique, keyword_scores)
            if result.get("score", 0) >= min_score or keyword_score > 0
        ]
        ranked = sorted(
            candidates,
            key=lambda item: 0.75 * item[0].get("score", 0.0) + 0.25 * item[1],
            reverse=True,
        )

        # 4. Convert ranked results into typed chunks.
        chunks: List[RetrievedChunk] = []
        for r, keyword_score in ranked[:k]:
            chunk: RetrievedChunk = {
                "chunk_id":    r.get("chunk_id", ""),
                "source":      r.get("source", ""),
                "source_type": r.get("source_type", ""),
                "company_id":  r.get("company_id", ""),
                "text":        r.get("text", ""),
                "score":       0.75 * r.get("score", 0.0) + 0.25 * keyword_score,
                "source_id":   r.get("source_id", ""),
                "company_name": r.get("company_name", ""),
                "occurred_at": r.get("occurred_at", ""),
            }
            chunks.append(chunk)

        logger.info(
            "[HybridRetriever] Query='{}' | raw={} candidates={} hybrid_ranked={} returned={}",
            query[:60], len(raw_results), len(candidates), len(unique), len(chunks)
        )
        return chunks

    def _bm25_scores(self, query: str, documents: List[str]) -> List[float]:
        query_terms = _keyword_tokens(query)
        document_terms = [_keyword_tokens(document) for document in documents]
        if not query_terms or not document_terms:
            return [0.0] * len(documents)

        document_lengths = [len(tokens) for tokens in document_terms]
        average_length = sum(document_lengths) / len(document_lengths) or 1.0
        document_frequency = Counter(
            term for tokens in document_terms for term in set(tokens)
        )
        scores = []
        for tokens, length in zip(document_terms, document_lengths):
            term_frequency = Counter(tokens)
            score = 0.0
            for term in query_terms:
                frequency = term_frequency[term]
                if not frequency:
                    continue
                inverse_frequency = math.log(
                    1 + (len(document_terms) - document_frequency[term] + 0.5)
                    / (document_frequency[term] + 0.5)
                )
                denominator = frequency + 1.2 * (1 - 0.75 + 0.75 * length / average_length)
                score += inverse_frequency * frequency * 2.2 / denominator
            scores.append(score)

        max_score = max(scores, default=0.0)
        return [score / max_score for score in scores] if max_score else scores

    def retrieve_by_company(
        self,
        query: str,
        company_id: str,
        source_types: Optional[List[str]] = None,
        top_k: int = 5,
    ) -> List[RetrievedChunk]:
        """Retrieve documents scoped to a specific company."""
        filt: Dict[str, Any] = {"company_id": {"$eq": company_id}}
        if source_types:
            filt["source_type"] = {"$in": source_types}
        return self.retrieve(query=query, top_k=top_k, metadata_filter=filt)

    def retrieve_multi_company(
        self,
        query: str,
        top_k: int = 10,
    ) -> List[RetrievedChunk]:
        """Retrieve across all companies — for portfolio-level analysis."""
        return self.retrieve(query=query, top_k=top_k, metadata_filter=None)


def _keyword_tokens(text: str) -> List[str]:
    return [
        token
        for token in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(token) > 1 and token not in _KEYWORD_STOP_WORDS
    ]

