from backend.agents.crm_sql_agent import CRMSQLAgent
from backend.agents.retrieval_agent import RetrievalAgent
from backend.graph.router import classify_intent, get_required_agents
from backend.rag import hybrid_retriever
from backend.services.company_resolution import (
    extract_company_mention,
    resolve_company_name,
)
from backend.services.date_resolution import extract_query_date


def test_company_name_resolution_handles_typos_and_rejects_ambiguous_names():
    companies = ["Johnson and Sons", "Acme Labs", "Acme Laboratory"]

    assert resolve_company_name("Jonson & Sons", companies) == "Johnson and Sons"
    assert resolve_company_name("Acme", companies) is None
    assert resolve_company_name("Unknown Industries", companies) is None


def test_company_mention_extraction_ignores_portfolio_wide_requests():
    assert extract_company_mention("Give me the last meeting notes of Johnson and Sons") == "Johnson and Sons"
    assert extract_company_mention("Show recent meetings for all companies") is None
    assert extract_company_mention(
        "give me recommendations for the clients who are at high risk level"
    ) is None
    assert extract_company_mention("What are recommendations for at-risk clients?") is None
    assert extract_company_mention("Show revenue trends for enterprise accounts") is None


def test_company_extraction_stops_before_date_and_resolves_typo():
    query = "give me meeting notes of jordon plc of 13 apr 2026"

    mention = extract_company_mention(query)

    assert mention == "jordon plc"
    assert resolve_company_name(mention, ["Jordan PLC"]) == "Jordan PLC"
    assert extract_query_date(query).isoformat() == "2026-04-13"


def test_high_risk_client_group_routes_to_data_and_recommendation_agents():
    query = "give me recommendations for the clients who are at high risk level"

    assert classify_intent(query) == "risk_analysis"
    required = get_required_agents(classify_intent(query))
    assert "crm_sql_agent" in required
    assert "retrieval_agent" in required
    assert "recommendation_agent" in required


def test_latest_meeting_sql_includes_notes_date_and_resolved_company_scope():
    agent = CRMSQLAgent.__new__(CRMSQLAgent)

    sql = agent._generate_sql(
        "Give me the last meeting summary",
        {"company_id": "client-123", "company_name": "Johnson and Sons"},
        "viewer",
    )

    assert sql is not None
    assert "m.notes" in sql
    assert "m.scheduled_at" in sql
    assert "ORDER BY m.scheduled_at DESC LIMIT 1" in sql
    assert "WHERE m.company_id = 'client-123'" in sql
    assert agent._sanitize_sql(
        "SELECT m.notes FROM meetings m ORDER BY m.scheduled_at DESC LIMIT 1",
        "viewer",
        "client-123",
    ) is None


def test_meeting_sql_filters_exact_date_and_resolved_company():
    agent = CRMSQLAgent.__new__(CRMSQLAgent)

    sql = agent._generate_sql(
        "Give me meeting notes of Jordon PLC of 13 Apr 2026",
        {"company_id": "client-123", "company_name": "Jordan PLC"},
        "viewer",
    )

    assert sql is not None
    assert "m.company_id = 'client-123'" in sql
    assert "m.scheduled_at >= '2026-04-13 00:00:00'" in sql
    assert "m.scheduled_at < '2026-04-14 00:00:00'" in sql
    assert "m.notes" in sql


def test_retrieval_agent_passes_date_and_year_filters_to_vector_search():
    class StubRetriever:
        kwargs = None

        def retrieve(self, **kwargs):
            self.kwargs = kwargs
            return []

    agent = RetrievalAgent()
    stub = StubRetriever()
    agent.retriever = stub
    state = {
        "user_query": "Meeting notes of Jordan PLC on 13 Apr 2026",
        "user_role": "viewer",
        "entity_context": {
            "company_id": "client-123",
            "requested_company_name": "Jordan PLC",
        },
        "routing_metadata": {},
        "sql_results": [],
        "agent_trace": [],
    }

    agent.run(state)

    assert stub.kwargs["occurred_on"] == "2026-04-13"
    assert stub.kwargs["metadata_filter"]["fiscal_year"] == {"$eq": 2026}
    assert "13 Apr 2026" not in stub.kwargs["query"]


def test_hybrid_retrieval_uses_keyword_match_to_rescue_low_dense_score(monkeypatch):
    results = [
        {
            "chunk_id": "semantic",
            "source": "Meeting",
            "text": "The monthly outlook remains stable.",
            "score": 0.30,
        },
        {
            "chunk_id": "keyword",
            "source": "Meeting",
            "text": "API integration failure and API outage were documented.",
            "score": 0.25,
        },
    ]
    monkeypatch.setattr(hybrid_retriever.embedder, "embed", lambda _query: [0.1])
    monkeypatch.setattr(hybrid_retriever.pinecone_store, "query", lambda **_kwargs: results)

    chunks = hybrid_retriever.HybridRetriever().retrieve("API failure", top_k=1)

    assert [chunk["chunk_id"] for chunk in chunks] == ["keyword"]
    assert hasattr(hybrid_retriever.HybridRetriever, "retrieve_by_company")


def test_hybrid_retrieval_filters_candidates_to_the_requested_day(monkeypatch):
    results = [
        {
            "chunk_id": "wrong-day",
            "source": "Meeting",
            "text": "Relevant meeting notes",
            "occurred_at": "2026-04-14T09:00:00",
            "score": 0.99,
        },
        {
            "chunk_id": "right-day",
            "source": "Meeting",
            "text": "Relevant meeting notes",
            "occurred_at": "2026-04-13T09:00:00",
            "score": 0.80,
        },
    ]
    query_args = {}
    monkeypatch.setattr(hybrid_retriever.embedder, "embed", lambda _query: [0.1])

    def fake_query(**kwargs):
        query_args.update(kwargs)
        return results

    monkeypatch.setattr(hybrid_retriever.pinecone_store, "query", fake_query)

    chunks = hybrid_retriever.HybridRetriever().retrieve(
        "meeting notes",
        top_k=1,
        occurred_on="2026-04-13",
    )

    assert [chunk["chunk_id"] for chunk in chunks] == ["right-day"]
    assert query_args["top_k"] == 100
