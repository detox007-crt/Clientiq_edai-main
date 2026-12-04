  # CRM SQL agent
"""
ClientIQ — CRM SQL Agent
Translates natural language questions into SQL queries,
executes them against TiDB, and returns structured results.
"""

import re
import asyncio
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional
from backend.graph.state import GraphState, record_agent_outcome
from backend.services.groq_client import GroqClient
from backend.services.permissions import permissions_for_role, redact_pii
from backend.services.date_resolution import extract_query_date
from backend.utils.logger import logger


# --- Schema context for SQL generation ---------------------------------------

SQL_SCHEMA_CONTEXT = """
Available tables in clientiq database:

companies(id, name, industry, size_category, annual_revenue, country, account_tier, health_score, churn_risk)
contacts(id, company_id, first_name, last_name, email, phone, job_title, department, sentiment_score, last_contacted)
opportunities(id, company_id, name, stage, amount, probability, close_date, source, notes)
contracts(id, company_id, title, contract_type, value, currency, start_date, end_date, status)
emails(id, company_id, contact_id, direction, subject, sentiment_score, sentiment_label, sent_at)
meetings(id, company_id, title, meeting_type, duration_mins, sentiment_score, scheduled_at, attendees, notes, action_items)
call_transcripts(id, company_id, call_type, duration_secs, sentiment_score, called_at)
support_tickets(id, company_id, title, description, priority, status, category, sentiment_score, first_response_hrs, resolution_hrs, opened_at)
health_snapshots(id, company_id, health_score, churn_risk, sentiment_avg, ticket_count, snapshot_date)
sentiment_timeline(id, company_id, source_type, source_id, sentiment_score, sentiment_label, recorded_at)

Important:
- SQL dialect is TiDB/MySQL, not PostgreSQL. Do not use DATE_TRUNC, ILIKE, :: casts, or quoted identifiers.
- For "this quarter", use a TiDB/MySQL-compatible range such as snapshot_date >= DATE_SUB(CURDATE(), INTERVAL 3 MONTH).
- churn_risk is numeric from 0.0 to 1.0. High churn risk means churn_risk >= 0.7, not churn_risk = 'High'.
- opportunities has no sentiment_score column. Do not calculate opportunity sentiment.
- For company-level sentiment, prefer health_snapshots.sentiment_avg or sentiment_timeline.sentiment_score.
- For communication sentiment, use emails, meetings, call_transcripts, or support_tickets sentiment_score.
- companies.annual_revenue is a current snapshot, not historical revenue. For a requested fiscal year, calculate contract value from contracts whose dates overlap that year; state that this is contract value unless recognized revenue data exists.
- Treat "FY2025", "financial year 2025", and "fiscal year 2025" as calendar dates from 2025-01-01 through 2025-12-31 because no fiscal calendar is configured.
"""


SQL_TABLE_COLUMNS = {
    "companies": {"id", "name", "industry", "size_category", "annual_revenue", "country", "account_tier", "health_score", "churn_risk"},
    "contacts": {"id", "company_id", "first_name", "last_name", "email", "phone", "job_title", "department", "sentiment_score", "last_contacted"},
    "opportunities": {"id", "company_id", "name", "stage", "amount", "probability", "close_date", "source", "notes"},
    "contracts": {"id", "company_id", "title", "contract_type", "value", "currency", "start_date", "end_date", "status"},
    "emails": {"id", "company_id", "contact_id", "direction", "subject", "sentiment_score", "sentiment_label", "sent_at"},
    "meetings": {"id", "company_id", "title", "meeting_type", "duration_mins", "sentiment_score", "scheduled_at", "attendees", "notes", "action_items"},
    "call_transcripts": {"id", "company_id", "call_type", "duration_secs", "sentiment_score", "called_at"},
    "support_tickets": {"id", "company_id", "title", "description", "priority", "status", "category", "sentiment_score", "first_response_hrs", "resolution_hrs", "opened_at"},
    "health_snapshots": {"id", "company_id", "health_score", "churn_risk", "sentiment_avg", "ticket_count", "snapshot_date"},
    "sentiment_timeline": {"id", "company_id", "source_type", "source_id", "sentiment_score", "sentiment_label", "recorded_at"},
}


def to_json_safe(value: Any) -> Any:
    """Convert DB driver values into JSON-serializable primitives."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value

UNSUPPORTED_SQL_PATTERNS = {
    r"\bDATE_TRUNC\s*\(": "DATE_TRUNC is PostgreSQL-only; use TiDB/MySQL date functions such as DATE_SUB(CURDATE(), INTERVAL 3 MONTH)",
    r"\bILIKE\b": "ILIKE is PostgreSQL-only; use LIKE with LOWER(...) if needed",
    r"::\s*[a-zA-Z_][\w]*": "PostgreSQL casts are not supported in TiDB/MySQL",
}

NUMERIC_COLUMNS = {
    "annual_revenue",
    "health_score",
    "churn_risk",
    "sentiment_score",
    "sentiment_avg",
    "amount",
    "probability",
    "duration_mins",
    "duration_secs",
    "first_response_hrs",
    "resolution_hrs",
    "ticket_count",
}


class CRMSQLAgent:
    """
    CRM SQL Agent.

    1. Uses LLM to generate SQL from natural language
    2. Validates SQL for safety (read-only, no DROP/DELETE)
    3. Executes against TiDB via SQLAlchemy
    4. Returns structured results to state
    """

    def __init__(self):
        self.llm = GroqClient()
        self.name = "crm_sql_agent"
        self._last_validation_error = None

    def run(self, state: GraphState) -> GraphState:
        """Sync compatibility wrapper for non-LangGraph callers."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.arun(state))
        raise RuntimeError("CRMSQLAgent.run() cannot be called from an active event loop; use arun()")

    async def arun(self, state: GraphState) -> GraphState:
        """Execute CRM SQL query from user's question."""
        query = state["user_query"]
        logger.info("[CRM SQL] Generating SQL for: {}", query[:80])
        started = time.perf_counter()
        started_at = datetime.now().astimezone().isoformat()
        user_role = state.get("user_role", "viewer")
        entity_context = state.get("entity_context", {})
        state["sql_query"] = ""
        state["sql_results"] = []
        state["sql_error"] = None
        state["sql_metadata"] = {
            "query_execution_id": state.get("query_execution_id"),
            "started_at": started_at,
        }

        sql = None
        try:
            sql = self._generate_sql(query, entity_context, user_role)
            state["sql_query"] = sql or ""
            if not sql:
                raise ValueError(self._last_validation_error or "Could not generate valid SQL")

            results = await self._execute_sql(sql)
            if not isinstance(results, list):
                raise TypeError("SQL execution returned a malformed result; expected a list of rows")

            valid_rows = [dict(row) for row in results if isinstance(row, dict)]
            malformed_count = len(results) - len(valid_rows)
            if malformed_count and not valid_rows:
                raise TypeError("SQL execution returned malformed rows")

            if not permissions_for_role(user_role)["read_pii"]:
                valid_rows = redact_pii(valid_rows)
            state["sql_results"] = valid_rows
            status = "partial" if malformed_count else ("success" if valid_rows else "no_data")
            error = (
                f"SQL execution returned {malformed_count} malformed row(s); valid rows were retained"
                if malformed_count
                else None
            )
            record_agent_outcome(state, self.name, status, valid_rows, error)
            logger.info("[CRM SQL] Query returned {} valid rows", len(valid_rows))
        except Exception as exc:
            error = str(exc) or exc.__class__.__name__
            state["sql_error"] = error
            record_agent_outcome(state, self.name, "error", [], error)
            logger.error("[CRM SQL] Query failed: {}", error)
        finally:
            state["sql_metadata"].update({
                "status": state.get("agent_statuses", {}).get(self.name, "error"),
                "row_count": len(state.get("sql_results", [])),
                "completed_at": datetime.now().astimezone().isoformat(),
                "execution_time_ms": round((time.perf_counter() - started) * 1000, 2),
                "error": state.get("sql_error"),
            })
            state.setdefault("agent_trace", []).append(self.name)
        return state

    def _generate_sql(self, query: str, entity_context: dict, user_role: str = "viewer") -> Optional[str]:
        """Use LLM to generate safe, read-only SQL."""
        company_hint = ""
        if entity_context.get("company_name"):
            company_hint = (
                f"\nResolved CRM client: {entity_context['company_name']} "
                f"(id={entity_context.get('company_id', 'unknown')})."
            )
        company_id = entity_context.get("company_id")
        company_ids = list(dict.fromkeys(
            str(value) for value in entity_context.get("company_ids", []) if value
        ))
        if company_ids and not company_id:
            safe_names = [str(value) for value in entity_context.get("company_names", []) if value]
            company_hint = (
                "\nResolved clients from retrieved evidence; constrain company_id to exactly "
                f"this verified ID list: {company_ids}. Names: {safe_names}."
            )
        requested_date = extract_query_date(query)
        if requested_date and re.search(r"\bmeetings?\b", query, re.IGNORECASE):
            date_start = requested_date.isoformat()
            date_end = (requested_date + timedelta(days=1)).isoformat()
            conditions = [
                f"m.scheduled_at >= '{date_start} 00:00:00'",
                f"m.scheduled_at < '{date_end} 00:00:00'",
            ]
            if company_id:
                escaped_id = str(company_id).replace("'", "''")
                conditions.insert(0, f"m.company_id = '{escaped_id}'")
            sql = (
                "SELECT c.name AS company_name, m.id AS meeting_id, m.title, "
                "m.meeting_type, m.notes, m.attendees, m.action_items, m.scheduled_at "
                "FROM meetings AS m JOIN companies AS c ON c.id = m.company_id "
                f"WHERE {' AND '.join(conditions)} "
                "ORDER BY m.scheduled_at DESC LIMIT 100"
            )
            return self._sanitize_sql(sql, user_role, company_id, company_ids)

        latest_meeting = (
            company_id
            and re.search(r"\b(?:last|latest|most\s+recent|recent)\b", query, re.IGNORECASE)
            and re.search(r"\b(?:meetings?|qbrs?|business reviews?)\b", query, re.IGNORECASE)
        )
        if latest_meeting:
            escaped_id = str(company_id).replace("'", "''")
            sql = (
                "SELECT c.name AS company_name, m.id AS meeting_id, m.title, "
                "m.meeting_type, m.notes, m.attendees, m.action_items, m.scheduled_at "
                "FROM meetings AS m JOIN companies AS c ON c.id = m.company_id "
                f"WHERE m.company_id = '{escaped_id}' "
                "ORDER BY m.scheduled_at DESC LIMIT 1"
            )
            return self._sanitize_sql(sql, user_role, company_id, company_ids)

        permissions = permissions_for_role(user_role)
        restricted_tables = []
        if not permissions["read_contracts"]:
            restricted_tables.append("contracts")
        if not permissions["read_emails"]:
            restricted_tables.append("emails")
        if not permissions["read_calls"]:
            restricted_tables.append("call_transcripts")
        access_rules = [
            f"Current role: {user_role}.",
            "Never select data the role is not permitted to read, even if requested by the user.",
        ]
        if restricted_tables:
            access_rules.append(f"Do not query these tables: {', '.join(restricted_tables)}.")
        if not permissions["read_financials"]:
            access_rules.append("Do not select financial fields such as annual_revenue, amount, or contract value.")
        if not permissions["read_pii"]:
            access_rules.append("Do not select contact email addresses, phone numbers, or other PII.")

        prompt = f"""You are a SQL expert for a CRM database. Generate a single, safe SELECT query.

{SQL_SCHEMA_CONTEXT}
{company_hint}
Access policy:
- {' '.join(access_rules)}

Rules:
- Only SELECT statements
- No INSERT, UPDATE, DELETE, DROP, TRUNCATE
- Always include LIMIT (max 100)
- Use JOINs where appropriate
- If a CRM client is resolved, constrain every data query to this client's ID and do not return other clients.
- If a verified client ID list is supplied, constrain the query with company_id IN (...) containing exactly those IDs.
- For meeting-note requests, select meetings.notes, meetings.scheduled_at, title, and action_items when present.
- Return ONLY the SQL query, no explanation

User question: {query}

SQL:"""

        response = self.llm.complete(prompt, temperature=0.1)
        sql = self._sanitize_sql(self._extract_sql(response), user_role, company_id, company_ids)
        if sql:
            return sql

        if self._last_validation_error:
            retry_prompt = f"""{prompt}

The previous SQL was invalid: {self._last_validation_error}
Generate a corrected SELECT query using only the listed table columns.

Corrected SQL:"""
            response = self.llm.complete(retry_prompt, temperature=0.0)
            sql = self._sanitize_sql(self._extract_sql(response), user_role, company_id, company_ids)
        return sql

    def _extract_sql(self, text: str) -> str:
        """Extract SQL from LLM response."""
        # Try to extract from code block
        match = re.search(r"```(?:sql)?\n?(.*?)```", text, re.DOTALL | re.IGNORECASE)
        if match:
            return match.group(1).strip()
        # Otherwise take first SELECT statement
        match = re.search(r"(SELECT\s+.+?)(?:;|$)", text, re.DOTALL | re.IGNORECASE)
        if match:
            return match.group(1).strip()
        return text.strip()

    def _sanitize_sql(
        self,
        sql: str,
        user_role: str = "viewer",
        company_id: Optional[str] = None,
        company_ids: Optional[List[str]] = None,
    ) -> Optional[str]:
        """Block dangerous SQL operations."""
        self._last_validation_error = None
        if not sql:
            return None
        sql = sql.strip()
        sql_upper = sql.upper()
        if not re.match(r"^\s*SELECT\b", sql, re.IGNORECASE):
            self._last_validation_error = "Only SELECT statements are allowed"
            logger.warning("[CRM SQL] Blocked non-SELECT SQL")
            return None
        if ";" in sql.rstrip(";"):
            self._last_validation_error = "Multiple SQL statements are not allowed"
            logger.warning("[CRM SQL] Blocked multiple SQL statements")
            return None
        forbidden = ["INSERT", "UPDATE", "DELETE", "DROP", "TRUNCATE", "CREATE", "ALTER", "GRANT"]
        for keyword in forbidden:
            if re.search(rf"\b{keyword}\b", sql_upper):
                logger.warning("[CRM SQL] Blocked dangerous SQL keyword: {}", keyword)
                return None
        validation_error = self._validate_columns(sql)
        if validation_error:
            self._last_validation_error = validation_error
            logger.warning("[CRM SQL] Invalid generated SQL: {}", validation_error)
            return None
        validation_error = self._validate_dialect_and_types(sql)
        if validation_error:
            self._last_validation_error = validation_error
            logger.warning("[CRM SQL] Invalid generated SQL: {}", validation_error)
            return None
        validation_error = self._validate_role_access(sql, user_role)
        if validation_error:
            self._last_validation_error = validation_error
            logger.warning("[CRM SQL] Role-restricted SQL for '{}': {}", user_role, validation_error)
            return None
        if company_id and not self._is_scoped_to_company(sql, company_id):
            self._last_validation_error = "Query must be scoped to the resolved CRM client ID"
            logger.warning("[CRM SQL] Blocked query that omitted the resolved company scope")
            return None
        if company_ids and not company_id and not self._is_scoped_to_companies(sql, company_ids):
            self._last_validation_error = "Query must be scoped to exactly the retrieved CRM client IDs"
            logger.warning("[CRM SQL] Blocked query that omitted or changed the retrieved company scope")
            return None
        # Ensure LIMIT exists
        if "LIMIT" not in sql_upper:
            sql = sql.rstrip(";") + " LIMIT 50"
        return sql

    def _is_scoped_to_companies(self, sql: str, company_ids: List[str]) -> bool:
        """Require an exact company_id IN set for retrieval-derived SQL scopes."""
        expected = {str(value) for value in company_ids}
        if not expected:
            return False
        matches = re.findall(
            r"\b(?:[a-zA-Z_]\w*\.)?company_id\s+IN\s*\(([^)]*)\)",
            sql,
            re.IGNORECASE,
        )
        for values_sql in matches:
            values = {
                single or double
                for single, double in re.findall(r"'([^']*)'|\"([^\"]*)\"", values_sql)
            }
            if values == expected:
                return True
        return False

    def _is_scoped_to_company(self, sql: str, company_id: str) -> bool:
        escaped_id = re.escape(str(company_id))
        return bool(
            re.search(
                rf"\b(?:company_id|[a-zA-Z_]\w*\.id)\s*=\s*['\"]?{escaped_id}['\"]?(?=\s|;|$)",
                sql,
                re.IGNORECASE,
            )
        )

    def _validate_role_access(self, sql: str, user_role: str) -> Optional[str]:
        permissions = permissions_for_role(user_role)
        tables = {
            table.lower()
            for table, _alias in re.findall(
                r"\b(?:FROM|JOIN)\s+([a-zA-Z_][\w]*)(?:\s+(?:AS\s+)?([a-zA-Z_][\w]*))?",
                sql,
                re.IGNORECASE,
            )
        }

        restricted_tables = {
            "contracts": "read_contracts",
            "emails": "read_emails",
            "call_transcripts": "read_calls",
        }
        for table, permission in restricted_tables.items():
            if table in tables and not permissions[permission]:
                return f"Role does not have permission to query the {table} table"

        select_clauses = re.findall(
            r"\bSELECT\b(.*?)(?:\bFROM\b|$)", sql, re.IGNORECASE | re.DOTALL
        )
        has_wildcard = any(
            re.search(r"(?:^|,)\s*(?:[a-zA-Z_]\w*\.)?\*\s*(?:,|$)", clause, re.IGNORECASE)
            for clause in select_clauses
        )
        if has_wildcard and not permissions["read_financials"] and tables.intersection({"companies", "opportunities", "contracts"}):
            return "Role does not have permission to select all financial fields"
        if has_wildcard and not permissions["read_pii"] and "contacts" in tables:
            return "Role does not have permission to select all contact fields"

        if not permissions["read_financials"] and re.search(
            r"\b(?:annual_revenue|revenue|amount|contract_value|arr|mrr)\b",
            sql,
            re.IGNORECASE,
        ):
            return "Role does not have permission to query financial fields"
        if not permissions["read_pii"] and re.search(
            r"\b(?:email|phone|ssn|social_security_number)\b",
            sql,
            re.IGNORECASE,
        ):
            return "Role does not have permission to query PII fields"
        return None

    def _validate_columns(self, sql: str) -> Optional[str]:
        """Validate simple alias.column references against the known CRM schema."""
        aliases = {}
        table_pattern = re.compile(
            r"\b(?:FROM|JOIN)\s+([a-zA-Z_][\w]*)(?:\s+(?:AS\s+)?(?!ON\b|WHERE\b|JOIN\b|LEFT\b|RIGHT\b|INNER\b|OUTER\b|FULL\b|GROUP\b|ORDER\b|LIMIT\b)([a-zA-Z_][\w]*))?",
            re.IGNORECASE,
        )
        for table, alias in table_pattern.findall(sql):
            table_l = table.lower()
            if table_l not in SQL_TABLE_COLUMNS:
                return f"Unknown table '{table}'"
            aliases[(alias or table).lower()] = table_l
            aliases[table_l] = table_l

        for alias, column in re.findall(r"\b([a-zA-Z_][\w]*)\.([a-zA-Z_][\w]*)\b", sql):
            alias_l = alias.lower()
            column_l = column.lower()
            table = aliases.get(alias_l)
            if not table:
                continue
            if column_l not in SQL_TABLE_COLUMNS[table]:
                return f"Unknown column '{alias}.{column}' for table '{table}'"
        return None

    def _validate_dialect_and_types(self, sql: str) -> Optional[str]:
        """Reject common PostgreSQL syntax and text comparisons against numeric CRM fields."""
        for pattern, message in UNSUPPORTED_SQL_PATTERNS.items():
            if re.search(pattern, sql, re.IGNORECASE):
                return message

        numeric_string_pattern = re.compile(
            r"(?:\b[a-zA-Z_][\w]*\.)?\b([a-zA-Z_][\w]*)\b\s*(=|!=|<>|>|<|>=|<=)\s*'([^']*)'",
            re.IGNORECASE,
        )
        for column, _operator, value in numeric_string_pattern.findall(sql):
            column_l = column.lower()
            if column_l not in NUMERIC_COLUMNS:
                continue
            try:
                float(value)
            except ValueError:
                return f"Numeric column '{column}' cannot be compared to text value '{value}'"
        return None

    async def _execute_sql(self, sql: str) -> List[Dict[str, Any]]:
        """Execute SQL against TiDB. Propagate technical failures to the caller."""
        try:
            import sqlalchemy as sa
            from backend.database.connection import engine

            async with engine.begin() as conn:
                result = await conn.execute(sa.text(sql))
                rows = result.fetchall()
                cols = result.keys()
                return [
                    {col: to_json_safe(value) for col, value in zip(cols, row)}
                    for row in rows
                ]

        except Exception as e:
            logger.error("[CRM SQL] Execution error: {}", e)
            raise




