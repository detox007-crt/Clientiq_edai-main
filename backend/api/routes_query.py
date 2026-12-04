# Query routes
"""
ClientIQ — Query Routes
Main endpoint for executing AI queries through the LangGraph agent pipeline.
"""

import uuid
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import or_, select
from pydantic import BaseModel
from typing import Optional, List, Dict, Any

from backend.database.connection import get_db
from backend.database.models import Company, Role
from backend.api.routes_auth import get_current_user
from backend.services.audit_service import audit_service
from backend.services.company_resolution import (
    extract_company_mention,
    normalize_company_name,
    resolve_company_name,
)
from backend.utils.logger import logger

router = APIRouter()


# --- Schemas ------------------------------------------------------------------

class QueryRequest(BaseModel):
    query: str
    session_id: Optional[str] = None
    company_id: Optional[str] = None
    company_name: Optional[str] = None

class Citation(BaseModel):
    source: str
    chunk_id: str
    score: float
    excerpt: str

class QueryResponse(BaseModel):
    response: str
    session_id: str
    intent: str
    confidence: Optional[float] = None
    citations: List[Dict]
    agents_used: List[str]
    sentiment: Optional[str] = None
    risk_scores: Optional[List[Dict]] = None
    recommendations: Optional[List[str]] = None
    analytics: Optional[Dict] = None
    kg_nodes: Optional[List[Dict]] = None
    kg_edges: Optional[List[Dict]] = None


# --- Endpoint -----------------------------------------------------------------

@router.post("/", response_model=QueryResponse)
async def execute_query(
    body: QueryRequest,
    request: Request,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Execute a natural language query through the full multi-agent pipeline.

    This endpoint:
    1. Routes through LangGraph (11 agents)
    2. Performs hybrid RAG retrieval
    3. Returns structured response with citations
    """
    if not body.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty")

    session_id = body.session_id or str(uuid.uuid4())
    requested_company = body.company_name or extract_company_mention(body.query)
    company_records = []
    if body.company_id:
        company = await db.scalar(select(Company).where(Company.id == body.company_id))
        if not company:
            raise HTTPException(status_code=404, detail="Client not found")
        company_records = [(company.id, company.name)]
        requested_company = company.name
    elif requested_company:
        name_tokens = normalize_company_name(requested_company).split()
        if name_tokens:
            candidates = await db.execute(
                select(Company.id, Company.name).where(
                    or_(*(Company.name.ilike(f"%{token}%") for token in name_tokens))
                )
            )
            company_records = candidates.all()
        if not company_records:
            candidates = await db.execute(select(Company.id, Company.name))
            company_records = candidates.all()

    canonical_company = (
        resolve_company_name(
            requested_company,
            [company_name for _, company_name in company_records],
        )
        if requested_company
        else None
    )
    if requested_company and not canonical_company:
        from backend.graph.router import classify_intent

        message = (
            f"I couldn't reliably match “{requested_company}” to one client in the CRM, "
            "so I did not search other clients' data. Please provide the exact client name."
        )
        await audit_service.log(
            db,
            current_user.id,
            "query_company_unresolved",
            details={"query": body.query, "company_name": requested_company},
            ip_address=request.client.host if request.client else None,
        )
        return QueryResponse(
            response=message,
            session_id=session_id,
            intent=classify_intent(body.query),
            confidence=None,
            citations=[],
            agents_used=["company_resolution"],
        )

    # Resolve typed or imperfect company names to a canonical CRM record before retrieval.
    entity_context: Dict[str, Any] = {}
    if canonical_company:
        company_id = next(
            record_id for record_id, name in company_records if name == canonical_company
        )
        entity_context["company_id"] = company_id
        entity_context["company_name"] = canonical_company
        entity_context["requested_company_name"] = requested_company

    # Get user role
    role_result = await db.execute(select(Role).where(Role.id == current_user.role_id))
    role = role_result.scalar_one_or_none()
    user_role = role.name if role else "viewer"

    logger.info("[QueryAPI] user={} role={} query={}", current_user.id, user_role, body.query[:60])

    try:
        from backend.graph.workflow import execute_query as run_graph
        final_state = await run_graph(
            user_query=body.query,
            session_id=session_id,
            user_id=current_user.id,
            user_role=user_role,
            entity_context=entity_context,
        )
    except Exception as e:
        logger.error("[QueryAPI] Graph execution failed: {}", e)
        await audit_service.log(db, current_user.id, "query_failed",
                                details={"query": body.query, "error": str(e)}, status="failure")
        raise HTTPException(status_code=500, detail="Agent pipeline error")

    # Audit log
    await audit_service.log(
        db, current_user.id, "query_executed",
        details={"query": body.query, "intent": final_state.get("intent"), "session_id": session_id},
        ip_address=request.client.host if request.client else None,
    )

    return QueryResponse(
        response=final_state.get("final_response", "No response generated."),
        session_id=session_id,
        intent=final_state.get("intent", "general_qa"),
        confidence=final_state.get("confidence_score"),
        citations=final_state.get("citations", []),
        agents_used=final_state.get("agent_trace", []),
        sentiment=final_state.get("sentiment_label"),
        risk_scores=final_state.get("risk_scores", [])[:5],
        recommendations=final_state.get("recommendations", []),
        analytics=final_state.get("analytics_data"),
        kg_nodes=final_state.get("kg_nodes"),
        kg_edges=final_state.get("kg_edges"),
    )


@router.get("/intents")
async def list_intents():
    """Return all supported query intents."""
    from backend.graph.router import INTENT_AGENT_MAP
    return {
        "intents": [
            {"intent": k, "agents": v}
            for k, v in INTENT_AGENT_MAP.items()
        ]
    }



