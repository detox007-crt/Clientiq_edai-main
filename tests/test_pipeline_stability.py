import pytest

from backend.agents.citation_agent import CitationAgent
from backend.agents.crm_sql_agent import CRMSQLAgent
from backend.agents.retrieval_agent import RetrievalAgent
from backend.api.routes_query import QueryResponse
from backend.graph.router import route_after_compliance, route_after_crm_sql, route_after_retrieval
from backend.graph.state import record_agent_outcome
from backend.graph.workflow import _run_sync, build_graph, create_initial_state, should_finalize
from backend.rag import hybrid_retriever
from backend.graph import workflow as workflow_module


def _state(**overrides):
    state = create_initial_state(
        user_query="Summarize recent meeting notes",
        session_id="session-1",
        user_id="user-1",
        user_role="viewer",
    )
    state.update(overrides)
    return state


def _sql_agent(monkeypatch, result=None, error=None):
    agent = CRMSQLAgent.__new__(CRMSQLAgent)
    agent.name = "crm_sql_agent"
    agent._last_validation_error = None
    monkeypatch.setattr(agent, "_generate_sql", lambda *_args: "SELECT name FROM companies LIMIT 5")

    async def execute(_sql):
        if error:
            raise error
        return result

    monkeypatch.setattr(agent, "_execute_sql", execute)
    return agent


def test_initial_state_is_request_local_and_has_execution_contract():
    history = [{"role": "user", "content": "previous turn"}]
    context = {"company": {"id": "company-1"}}
    first = create_initial_state("one", "session-1", "user-1", conversation_history=history, entity_context=context)
    second = create_initial_state("two", "session-2", "user-1", conversation_history=history, entity_context=context)

    first["conversation_history"].append({"role": "assistant", "content": "answer"})
    first["entity_context"]["company"]["id"] = "changed"
    first["agent_statuses"]["retrieval_agent"] = "success"

    assert first["query_execution_id"] != second["query_execution_id"]
    assert second["conversation_history"] == history
    assert second["entity_context"] == context
    assert second["agent_statuses"]["retrieval_agent"] == "skipped"
    assert second["agent_results"] == {}
    assert second["agent_errors"] == {}
    assert second["sql_metadata"] == {}
    assert second["retrieval_metadata"] == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(("rows", "expected_status"), [([], "no_data"), ([{"name": "Acme"}], "success")])
async def test_sql_success_and_empty_results_have_distinct_statuses(monkeypatch, rows, expected_status):
    state = _state()

    result = await _sql_agent(monkeypatch, result=rows).arun(state)

    assert result["sql_results"] == rows
    assert result["agent_statuses"]["crm_sql_agent"] == expected_status
    assert result["sql_metadata"]["status"] == expected_status
    assert result["sql_metadata"]["row_count"] == len(rows)


@pytest.mark.asyncio
async def test_sql_execution_error_is_recorded_and_not_converted_to_empty_success(monkeypatch):
    state = _state()

    result = await _sql_agent(monkeypatch, error=RuntimeError("database unavailable")).arun(state)

    assert result["sql_results"] == []
    assert result["sql_error"] == "database unavailable"
    assert result["agent_statuses"]["crm_sql_agent"] == "error"
    assert result["agent_errors"]["crm_sql_agent"] == "database unavailable"
    assert result["sql_metadata"]["status"] == "error"


@pytest.mark.asyncio
async def test_sql_malformed_and_partial_outputs_are_distinguished(monkeypatch):
    malformed_state = _state()
    malformed = await _sql_agent(monkeypatch, result="not rows").arun(malformed_state)
    assert malformed["agent_statuses"]["crm_sql_agent"] == "error"
    assert "malformed result" in malformed["sql_error"]

    partial_state = _state()
    partial = await _sql_agent(
        monkeypatch,
        result=[{"name": "Acme"}, "bad row"],
    ).arun(partial_state)
    assert partial["sql_results"] == [{"name": "Acme"}]
    assert partial["agent_statuses"]["crm_sql_agent"] == "partial"
    assert "malformed row" in partial["agent_errors"]["crm_sql_agent"]


def test_retrieval_empty_result_is_no_data():
    class EmptyRetriever:
        def retrieve(self, **_kwargs):
            return []

    state = _state()
    agent = RetrievalAgent()
    agent.retriever = EmptyRetriever()

    result = agent.run(state)

    assert result["retrieved_chunks"] == []
    assert result["agent_statuses"]["retrieval_agent"] == "no_data"
    assert result["retrieval_metadata"]["status"] == "no_data"


def test_pinecone_failure_is_error_and_keeps_sql_results():
    class BrokenRetriever:
        def retrieve(self, **_kwargs):
            raise RuntimeError("Pinecone unavailable")

    sql_rows = [{"company_name": "Acme", "health_score": 82}]
    state = _state(sql_results=sql_rows)
    agent = RetrievalAgent()
    agent.retriever = BrokenRetriever()

    result = agent.run(state)

    assert result["retrieved_chunks"] == []
    assert result["sql_results"] == sql_rows
    assert result["agent_statuses"]["retrieval_agent"] == "error"
    assert result["agent_errors"]["retrieval_agent"] == "Pinecone unavailable"
    assert result["retrieval_metadata"]["error"] == "Pinecone unavailable"
    assert "Structured CRM Data" in result["fused_context"]


def test_retrieval_malformed_output_is_error_and_mixed_output_is_partial():
    class MalformedRetriever:
        def retrieve(self, **_kwargs):
            return {"unexpected": "object"}

    bad_state = _state()
    agent = RetrievalAgent()
    agent.retriever = MalformedRetriever()
    bad_result = agent.run(bad_state)
    assert bad_result["agent_statuses"]["retrieval_agent"] == "error"
    assert "expected a list" in bad_result["agent_errors"]["retrieval_agent"]

    class PartiallyMalformedRetriever:
        def retrieve(self, **_kwargs):
            return [
                {
                    "chunk_id": "chunk-1",
                    "source_id": "meeting-1",
                    "source_type": "meeting",
                    "text": "Valid meeting evidence",
                    "score": 0.76,
                },
                {"chunk_id": "broken", "text": None},
            ]

    partial_state = _state()
    agent.retriever = PartiallyMalformedRetriever()
    partial_result = agent.run(partial_state)
    assert len(partial_result["retrieved_chunks"]) == 1
    assert partial_result["agent_statuses"]["retrieval_agent"] == "partial"
    assert partial_result["retrieval_metadata"]["malformed_count"] == 1


def test_citations_preserve_provenance_without_artificial_scores():
    state = _state(
        retrieved_chunks=[{
            "chunk_id": "chunk-1",
            "source_id": "meeting-1",
            "source_type": "meeting",
            "source": "QBR notes",
            "company_id": "company-1",
            "company_name": "Acme",
            "text": "Discussed the launch timeline.",
            "score": 0.73,
            "occurred_at": "2026-11-03T10:00:00",
        }],
        sql_results=[{
            "meeting_id": "meeting-2",
            "company_name": "Acme",
            "title": "Renewal review",
            "notes": "Renewal planned for Q4.",
            "scheduled_at": "2026-10-08T10:00:00",
        }],
    )

    result = CitationAgent().run(state)
    vector_citation, sql_citation = result["citations"]

    assert vector_citation["source_id"] == "meeting-1"
    assert vector_citation["source_type"] == "meeting"
    assert vector_citation["excerpt"] == "Discussed the launch timeline."
    assert vector_citation["score"] == 0.73
    assert vector_citation["retrieval_info"]["relevance_score"] == 0.73
    assert sql_citation["source_id"] == "meeting-2"
    assert sql_citation["retrieval_info"]["method"] == "sql"
    assert sql_citation["score"] is None
    assert result["evidence_provenance"][0]["source_id"] == "meeting-1"
    assert result["confidence_score"] is None


def test_query_response_accepts_missing_confidence_estimate():
    response = QueryResponse(
        response="Evidence is available.",
        session_id="session-1",
        intent="document_search",
        confidence=None,
        citations=[],
        agents_used=["retrieval_agent"],
    )

    assert response.confidence is None


def test_routing_continues_after_agent_errors_and_stops_on_compliance_rejection():
    state = _state(
        required_agents=["compliance_agent", "crm_sql_agent", "retrieval_agent", "citation_agent"],
        agent_trace=["compliance_agent", "crm_sql_agent"],
        errors=["database unavailable"],
        agent_statuses={"crm_sql_agent": "error"},
    )

    assert route_after_crm_sql(state) == "retrieval_agent"
    state["agent_trace"].append("retrieval_agent")
    state["agent_statuses"]["retrieval_agent"] = "error"
    assert route_after_retrieval(state) == "citation_agent"
    assert should_finalize(state) == "final_synthesis"

    state["compliance_cleared"] = False
    assert route_after_compliance(state) == "end"
    assert should_finalize(state) == "end"


@pytest.mark.parametrize("status", ["success", "no_data", "partial", "error"])
def test_crm_outcome_does_not_change_routing_to_remaining_agents(status):
    state = _state(
        required_agents=["compliance_agent", "crm_sql_agent", "retrieval_agent", "citation_agent"],
        agent_trace=["compliance_agent", "crm_sql_agent"],
        agent_statuses={"crm_sql_agent": status},
    )

    assert route_after_crm_sql(state) == "retrieval_agent"


def test_agent_exception_is_recorded_and_compliance_exception_fails_closed():
    def fail(_state):
        raise RuntimeError("node unavailable")

    state = _run_sync("retrieval_agent", fail, _state())
    assert state["agent_statuses"]["retrieval_agent"] == "error"
    assert state["agent_errors"]["retrieval_agent"] == "retrieval_agent failed: node unavailable"
    assert "retrieval_agent" in state["agent_trace"]

    compliance_state = _run_sync("compliance_agent", fail, _state())
    assert compliance_state["compliance_cleared"] is False
    assert compliance_state["completed"] is True
    assert route_after_compliance(compliance_state) == "end"


def test_supervisor_plan_failure_uses_deterministic_route_and_graph_compiles():
    state = _state(user_query="Find meeting notes from the latest review", required_agents=[])

    assert route_after_compliance(state) == "crm_sql_agent"
    assert build_graph().compile() is not None


@pytest.mark.asyncio
async def test_graph_synthesizes_surviving_results_after_sql_failure(monkeypatch):
    def plan(state):
        state["intent"] = "document_search"
        state["required_agents"] = [
            "compliance_agent", "crm_sql_agent", "retrieval_agent", "citation_agent",
        ]
        state["agent_trace"].append("supervisor")
        return state

    def compliance(state):
        state["compliance_cleared"] = True
        state["agent_trace"].append("compliance_agent")
        return state

    async def sql_failure(state):
        state["sql_error"] = "database unavailable"
        record_agent_outcome(state, "crm_sql_agent", "error", [], "database unavailable")
        state["agent_trace"].append("crm_sql_agent")
        return state

    def retrieval_success(state):
        state["retrieved_chunks"] = [{
            "chunk_id": "chunk-1",
            "source_id": "meeting-1",
            "source_type": "meeting",
            "source": "QBR notes",
            "text": "The client approved the integration plan.",
            "score": 0.82,
        }]
        record_agent_outcome(state, "retrieval_agent", "success", state["retrieved_chunks"])
        state["agent_trace"].append("retrieval_agent")
        return state

    def synthesize(state):
        state["final_response"] = "The retrieved meeting notes show approval of the integration plan."
        state["completed"] = True
        state["agent_trace"].append("final_synthesis")
        return state

    monkeypatch.setattr(workflow_module.supervisor_agent, "run", plan)
    monkeypatch.setattr(workflow_module.compliance_agent, "run", compliance)
    monkeypatch.setattr(workflow_module.crm_sql_agent, "arun", sql_failure)
    monkeypatch.setattr(workflow_module.retrieval_agent, "run", retrieval_success)
    monkeypatch.setattr(workflow_module.supervisor_agent, "synthesize", synthesize)

    final = await build_graph().compile().ainvoke(_state())

    assert final["agent_statuses"]["crm_sql_agent"] == "error"
    assert final["agent_statuses"]["retrieval_agent"] == "success"
    assert final["citations"][0]["source_id"] == "meeting-1"
    assert final["final_response"].startswith("The retrieved meeting notes")
    assert final["completed"] is True


def test_hybrid_embedding_failure_propagates_to_retrieval_agent(monkeypatch):
    def fail(_query):
        raise RuntimeError("embedding service unavailable")

    monkeypatch.setattr(hybrid_retriever.embedder, "embed", fail)

    with pytest.raises(RuntimeError, match="embedding service unavailable"):
        hybrid_retriever.HybridRetriever().retrieve("meeting notes")
