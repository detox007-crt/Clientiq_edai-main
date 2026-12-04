import pytest

from backend.agents.supervisor import SupervisorAgent


class StubPlanner:
    def __init__(self, response):
        self.response = response
        self.call = None

    def chat(self, **kwargs):
        self.call = kwargs
        return self.response


def test_supervisor_uses_llm_plan_and_maps_intent_to_allowed_agents():
    agent = SupervisorAgent()
    planner = StubPlanner('{"intent": "risk_analysis"}')
    agent.llm = planner
    state = {
        "user_query": "Recommend next steps for clients with high churn risk",
        "agent_trace": [],
    }

    result = agent.run(state)

    assert result["intent"] == "risk_analysis"
    assert "crm_sql_agent" in result["required_agents"]
    assert "retrieval_agent" in result["required_agents"]
    assert "recommendation_agent" in result["required_agents"]
    assert planner.call["temperature"] == 0.0
    assert "Return only a JSON object" in planner.call["system"]


def test_supervisor_routes_meeting_notes_to_sql_and_vector_agents():
    agent = SupervisorAgent()
    agent.llm = StubPlanner('{"intent": "document_search"}')
    state = {
        "user_query": "Get the latest meeting notes for Johnson and Sons",
        "agent_trace": [],
    }

    result = agent.run(state)

    assert "crm_sql_agent" in result["required_agents"]
    assert "retrieval_agent" in result["required_agents"]


def test_supervisor_uses_logged_fallback_for_invalid_llm_plan():
    agent = SupervisorAgent()
    agent.llm = StubPlanner('{"intent": "run_arbitrary_tool"}')

    assert agent._plan_intent("Show recent meeting notes") == "document_search"


def test_invalid_plan_does_not_break_high_risk_client_query():
    agent = SupervisorAgent()
    agent.llm = StubPlanner("The response format is not valid")
    state = {
        "user_query": "Which clients have the highest churn risk this quarter?",
        "agent_trace": [],
    }

    result = agent.run(state)

    assert result["intent"] == "risk_analysis"
    assert "crm_sql_agent" in result["required_agents"]
    assert "retrieval_agent" in result["required_agents"]
    assert "recommendation_agent" in result["required_agents"]


@pytest.mark.parametrize(
    "response",
    [
        "risk_analysis",
        '"risk_analysis"',
        '```json\n{"intent": "risk_analysis"}\n```',
        'Selected intent: {"intent": "risk_analysis"}',
        "I cannot format a valid intent response",
    ],
)
def test_supervisor_parses_or_safely_falls_back_from_common_llm_response_formats(response):
    agent = SupervisorAgent()
    agent.llm = StubPlanner(response)

    assert agent._plan_intent("Which clients are at risk?") == "risk_analysis"
