import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import Role

ROLE_PERMISSIONS = {
    "admin": {
        "export_data": True,
        "read_audit_logs": True,
        "read_contracts": True,
        "read_crm": True,
        "read_financials": True,
        "read_pii": True,
        "read_emails": True,
        "read_calls": True,
        "manage_users": True,
    },
    "manager": {
        "export_data": True,
        "read_audit_logs": False,
        "read_contracts": True,
        "read_crm": True,
        "read_financials": True,
        "read_pii": False,
        "read_emails": True,
        "read_calls": True,
        "manage_users": False,
    },
    "analyst": {
        "export_data": False,
        "read_audit_logs": False,
        "read_contracts": False,
        "read_crm": True,
        "read_financials": True,
        "read_pii": False,
        "read_emails": True,
        "read_calls": True,
        "manage_users": False,
    },
    "viewer": {
        "export_data": False,
        "read_audit_logs": False,
        "read_contracts": False,
        "read_crm": True,
        "read_financials": False,
        "read_pii": False,
        "read_emails": False,
        "read_calls": False,
        "manage_users": False,
    },
}

_EMAIL_PATTERN = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE_PATTERN = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}(?!\w)"
)
_SSN_PATTERN = re.compile(r"\b\d{3}[- ]?\d{2}[- ]?\d{4}\b")
_PII_FIELDS = {"email", "phone", "personal_email", "personal_phone", "ssn", "social_security_number"}


def permissions_for_role(role_name: str) -> dict[str, bool]:
    return dict(ROLE_PERMISSIONS.get((role_name or "").lower(), ROLE_PERMISSIONS["viewer"]))


def has_permission(role_name: str, permission: str) -> bool:
    return permissions_for_role(role_name).get(permission, False)


async def role_name_for_user(db: AsyncSession, user: Any) -> str:
    role = await db.scalar(select(Role.name).where(Role.id == user.role_id))
    role_name = (role or "viewer").lower()
    return role_name if role_name in ROLE_PERMISSIONS else "viewer"


def redact_pii(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if key.lower() in _PII_FIELDS else redact_pii(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_pii(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_pii(item) for item in value)
    if isinstance(value, str):
        text = _EMAIL_PATTERN.sub("[REDACTED EMAIL]", value)
        text = _PHONE_PATTERN.sub("[REDACTED PHONE]", text)
        return _SSN_PATTERN.sub("[REDACTED SSN]", text)
    return value
