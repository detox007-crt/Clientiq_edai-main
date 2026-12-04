# Knowledge graph routes
"""
ClientIQ — Knowledge Graph Routes
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional

from backend.database.connection import get_db
from backend.services.graph_service import graph_service
from backend.api.dependencies import require_permission
from backend.services.permissions import permissions_for_role, redact_pii, role_name_for_user

router = APIRouter()


@router.get("/")
async def get_graph(
    company_id: Optional[str] = None,
    limit: int = Query(200, le=500),
    current_user=Depends(require_permission("read_crm")),
    db: AsyncSession = Depends(get_db),
):
    """Return Cytoscape.js-compatible knowledge graph data."""
    data = await graph_service.get_graph_data(db, company_id=company_id, limit=limit)
    permissions = permissions_for_role(await role_name_for_user(db, current_user))
    return redact_pii(data) if not permissions["read_pii"] else data


@router.get("/centrality")
async def graph_centrality(
    current_user=Depends(require_permission("read_crm")),
    db: AsyncSession = Depends(get_db),
):
    """Return betweenness centrality scores for all nodes."""
    data = await graph_service.get_graph_data(db, limit=200)
    centrality = graph_service.analyze_centrality(data["nodes"], data["edges"])
    permissions = permissions_for_role(await role_name_for_user(db, current_user))
    if not permissions["read_pii"]:
        centrality = redact_pii(centrality)
    return {"centrality": centrality}



