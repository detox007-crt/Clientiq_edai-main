# Compliance agent
"""
ClientIQ — Compliance & Policy Agent
Enforces RBAC rules, filters sensitive data, and validates governance policies
before any query proceeds through the pipeline.
"""

import re
from typing import List
from backend.graph.state import GraphState
from backend.services.permissions import ROLE_PERMISSIONS, has_permission
from backend.utils.logger import logger


# Requests for credentials or prompt disclosure are blocked for every role.
ALWAYS_BLOCKED_PATTERNS = [
    (r"\bpassword\b|\bcredential\b", "Credential access"),
    (r"\bignore previous instructions\b|\breveal hidden\b|\bsystem prompt\b|\bdeveloper message\b", "Prompt injection attempt"),
]

# Patterns that suggest permission-controlled data access
SENSITIVE_PATTERNS = [
    (r"\bssn\b|\bsocial security\b", "SSN data access", "read_pii"),
    (r"\bcredit card\b|\bpayment card\b", "Payment card data", "read_pii"),
    (r"\bsalary\b|\bcompensation\b", "Employee compensation", "read_pii"),
    (r"\bexport all\b|\bdump all\b|\bextract all\b", "Mass data export", "export_data"),
    (r"\baudit log\b|\baccess log\b", "Audit log access", "read_audit_logs"),
    (r"\bcontracts?\b|\bagreement details\b", "Contract details", "read_contracts"),
    (r"\b(?:emails?|email threads?)\b", "Email records", "read_emails"),
    (r"\b(?:calls?|call transcripts?)\b", "Call records", "read_calls"),
    (r"\b(?:revenue|financials?|profit|margin|arr|mrr)\b", "Financial data", "read_financials"),
    (r"\b(?:email address|phone number|personal contact details)\b", "Personal contact data", "read_pii"),
]


class ComplianceAgent:
    """
    Compliance & Policy Agent.

    Runs BEFORE any data access to:
    1. Check RBAC permissions against query intent
    2. Detect sensitive data requests
    3. Redact PII if user lacks permission
    4. Log compliance events
    """

    def __init__(self):
        self.name = "compliance_agent"

    def run(self, state: GraphState) -> GraphState:
        """Main compliance check — runs on every query."""
        logger.info("[Compliance] Checking query for user_role={}", state.get("user_role"))

        user_role = state.get("user_role", "viewer")
        query = state.get("user_query", "").lower()
        flags: List[str] = []
        redacted: List[str] = []
        blocked = False

        permissions = ROLE_PERMISSIONS.get(user_role, ROLE_PERMISSIONS["viewer"])

        for pattern, description in ALWAYS_BLOCKED_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                flags.append(f"BLOCKED: {description}")
                blocked = True
                logger.warning("[Compliance] Blocked '{}' for role '{}'", description, user_role)

        # Check sensitive patterns
        for pattern, description, required_permission in SENSITIVE_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                if not has_permission(user_role, required_permission):
                    flags.append(f"BLOCKED: {description} (requires {required_permission})")
                    blocked = True
                    logger.warning("[Compliance] Blocked pattern '{}' for role '{}'", description, user_role)
                else:
                    flags.append(f"PERMITTED: {description}")

        # Check intent-based permission
        intent = state.get("intent", "")
        if intent == "crm_query" and not permissions.get("read_crm"):
            flags.append("BLOCKED: CRM access denied for role")
            blocked = True

        # PII redaction for non-admin users
        if not permissions.get("read_pii"):
            redacted.extend(["phone_numbers", "personal_emails", "ssn"])

        # Determine financial data access
        if "revenue" in query and not permissions.get("read_financials"):
            flags.append("BLOCKED: Financial data requires manager+ role")
            blocked = True

        state["compliance_flags"] = flags
        state["redacted_fields"] = redacted
        state["compliance_cleared"] = not blocked
        state["agent_trace"].append(self.name)

        if blocked:
            state["final_response"] = (
                "Access Denied: Your role does not have permission to access this information. "
                f"Please contact your administrator. Details: {'; '.join(flags)}"
            )
            state["completed"] = True
            logger.warning("[Compliance] Query blocked | role={} | flags={}", user_role, flags)
        else:
            logger.info("[Compliance] Query cleared | role={}", user_role)

        return state




