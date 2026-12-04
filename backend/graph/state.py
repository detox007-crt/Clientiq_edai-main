# State definitions
"""
ClientIQ — LangGraph Shared State
Defines the TypedDict that flows through the entire multi-agent graph.
Every agent reads from and writes into this shared state object.
"""

from typing import Any, Dict, List, Literal, Optional, TypedDict


AgentStatus = Literal["success", "no_data", "partial", "error", "skipped"]


class AgentMessage(TypedDict):
    """A single message in the conversation history."""
    role: str          # "user" | "assistant" | "system" | "tool"
    content: str
    agent: Optional[str]    # which agent produced this
    timestamp: str


class RetrievedChunk(TypedDict):
    """A single RAG retrieval result."""
    chunk_id: str
    source: str
    source_type: str   # "email" | "meeting" | "call" | "contract" | "ticket"
    company_id: str
    text: str
    score: float
    source_id: str
    company_name: str
    occurred_at: str


class Citation(TypedDict):
    """Evidence metadata kept separate from the synthesized response."""
    source: str
    source_id: str
    source_type: str
    chunk_id: str
    score: Optional[float]
    excerpt: str
    retrieval_info: Dict[str, Any]
    retrieved_at: str


class RiskScore(TypedDict):
    """Churn / renewal risk assessment."""
    company_id: str
    company_name: str
    churn_probability: float   # 0.0 – 1.0
    risk_level: str            # "low" | "medium" | "high" | "critical"
    key_factors: List[str]
    recommended_actions: List[str]


class GraphState(TypedDict):
    """
    Master shared state object passed through the LangGraph workflow.
    Each field is updated by one or more agents.
    """

    # -- Input -----------------------------------------------------------------
    user_query: str
    session_id: str
    user_id: str
    user_role: str                     # RBAC role name
    query_execution_id: str

    # -- Routing ---------------------------------------------------------------
    intent: str                        # classified intent
    required_agents: List[str]         # which agents to invoke
    current_agent: str                 # currently executing agent
    routing_metadata: Dict[str, Any]

    # -- SQL / CRM Results -----------------------------------------------------
    sql_query: str
    sql_results: List[Dict[str, Any]]
    sql_error: Optional[str]
    sql_metadata: Dict[str, Any]

    # -- Vector / RAG Results --------------------------------------------------
    retrieved_chunks: List[RetrievedChunk]
    fused_context: str                 # merged SQL + vector context
    retrieval_metadata: Dict[str, Any]

    # -- Citations -------------------------------------------------------------
    citations: List[Citation]
    confidence_score: Optional[float]
    evidence_provenance: List[Dict[str, Any]]

    # -- Sentiment -------------------------------------------------------------
    sentiment_score: float             # -1.0 to 1.0
    sentiment_label: str              # positive/neutral/negative
    emotion_signals: List[str]         # detected emotion keywords

    # -- Analytics -------------------------------------------------------------
    analytics_data: Dict[str, Any]
    kpi_summary: str

    # -- Risk & Recommendations ------------------------------------------------
    risk_scores: List[RiskScore]
    recommendations: List[str]
    next_best_actions: List[Dict[str, str]]

    # -- Knowledge Graph -------------------------------------------------------
    kg_nodes: List[Dict[str, Any]]
    kg_edges: List[Dict[str, Any]]

    # -- Memory / Conversation -------------------------------------------------
    conversation_history: List[AgentMessage]
    entity_context: Dict[str, Any]    # current company/contact in focus
    memory_summary: str               # compressed prior context

    # -- Compliance ------------------------------------------------------------
    compliance_cleared: bool
    compliance_flags: List[str]
    redacted_fields: List[str]

    # -- Final Output ----------------------------------------------------------
    final_response: str
    response_metadata: Dict[str, Any]
    agent_trace: List[str]             # execution order log
    errors: List[str]
    completed: bool

    # -- Per-agent execution contract -----------------------------------------
    agent_results: Dict[str, Any]
    agent_statuses: Dict[str, AgentStatus]
    agent_errors: Dict[str, str]


def record_agent_outcome(
    state: GraphState,
    agent: str,
    status: AgentStatus,
    result: Any = None,
    error: Optional[str] = None,
) -> None:
    """Record a consistent, request-local outcome for one agent."""
    state.setdefault("agent_statuses", {})[agent] = status
    if result is not None:
        state.setdefault("agent_results", {})[agent] = result
    if error:
        state.setdefault("agent_errors", {})[agent] = error
        errors = state.setdefault("errors", [])
        if error not in errors:
            errors.append(error)

