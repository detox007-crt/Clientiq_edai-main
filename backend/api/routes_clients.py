# Client routes
"""
ClientIQ — Client Routes
Company profiles, contact lists, meeting history, contracts, tickets.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from typing import Optional

from backend.database.connection import get_db
from backend.database.models import Company, Contact, Meeting, Contract, SupportTicket, Email, CallTranscript
from backend.api.dependencies import require_permission
from backend.services.permissions import permissions_for_role, redact_pii, role_name_for_user

router = APIRouter()


@router.get("/")
async def list_clients(
    search: Optional[str] = None,
    tier: Optional[str] = None,
    limit: int = Query(50, le=200),
    offset: int = 0,
    current_user=Depends(require_permission("read_crm")),
    db: AsyncSession = Depends(get_db),
):
    """List all clients with optional search/filter."""
    q = select(Company).order_by(desc(Company.health_score))
    if search:
        q = q.where(Company.name.ilike(f"%{search}%"))
    if tier:
        q = q.where(Company.account_tier == tier)
    q = q.limit(limit).offset(offset)
    result = await db.execute(q)
    companies = result.scalars().all()
    permissions = permissions_for_role(await role_name_for_user(db, current_user))
    return [
        redact_pii(_company_data(company, permissions))
        if not permissions["read_pii"]
        else _company_data(company, permissions)
        for company in companies
    ]


@router.get("/{company_id}")
async def get_client(
    company_id: str,
    current_user=Depends(require_permission("read_crm")),
    db: AsyncSession = Depends(get_db),
):
    """Get full company profile."""
    result = await db.execute(select(Company).where(Company.id == company_id))
    company = result.scalar_one_or_none()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    permissions = permissions_for_role(await role_name_for_user(db, current_user))
    data = _company_data(company, permissions)
    return redact_pii(data) if not permissions["read_pii"] else data


@router.get("/{company_id}/contacts")
async def get_contacts(
    company_id: str,
    current_user=Depends(require_permission("read_crm")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Contact).where(Contact.company_id == company_id))
    records = result.scalars().all()
    permissions = permissions_for_role(await role_name_for_user(db, current_user))
    contacts = []
    for contact in records:
        data = contact.to_dict()
        if not permissions["read_pii"]:
            data = redact_pii(data)
        # Roles allowed to read CRM emails need recipient addresses for approved drafts.
        if permissions["read_emails"]:
            data["email"] = contact.email
        contacts.append(data)
    return contacts


@router.get("/{company_id}/meetings")
async def get_meetings(
    company_id: str,
    limit: int = 20,
    current_user=Depends(require_permission("read_crm")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Meeting).where(Meeting.company_id == company_id)
        .order_by(desc(Meeting.scheduled_at)).limit(limit)
    )
    meetings = [m.to_dict() for m in result.scalars().all()]
    if not permissions_for_role(await role_name_for_user(db, current_user))["read_pii"]:
        meetings = redact_pii(meetings)
    return meetings


@router.get("/{company_id}/contracts")
async def get_contracts(
    company_id: str,
    current_user=Depends(require_permission("read_contracts")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Contract).where(Contract.company_id == company_id))
    contracts = [contract.to_dict() for contract in result.scalars().all()]
    if not permissions_for_role(await role_name_for_user(db, current_user))["read_pii"]:
        contracts = redact_pii(contracts)
    return contracts


@router.get("/{company_id}/tickets")
async def get_tickets(
    company_id: str,
    status: Optional[str] = None,
    limit: int = 20,
    current_user=Depends(require_permission("read_crm")),
    db: AsyncSession = Depends(get_db),
):
    q = select(SupportTicket).where(SupportTicket.company_id == company_id).order_by(desc(SupportTicket.opened_at)).limit(limit)
    if status:
        q = q.where(SupportTicket.status == status)
    result = await db.execute(q)
    tickets = [ticket.to_dict() for ticket in result.scalars().all()]
    if not permissions_for_role(await role_name_for_user(db, current_user))["read_pii"]:
        tickets = redact_pii(tickets)
    return tickets


@router.get("/{company_id}/emails")
async def get_emails(
    company_id: str,
    limit: int = 20,
    current_user=Depends(require_permission("read_emails")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Email).where(Email.company_id == company_id)
        .order_by(desc(Email.sent_at)).limit(limit)
    )
    emails = [email.to_dict() for email in result.scalars().all()]
    if not permissions_for_role(await role_name_for_user(db, current_user))["read_pii"]:
        emails = redact_pii(emails)
    return emails


@router.get("/{company_id}/calls")
async def get_calls(
    company_id: str,
    limit: int = 10,
    current_user=Depends(require_permission("read_calls")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(CallTranscript).where(CallTranscript.company_id == company_id)
        .order_by(desc(CallTranscript.called_at)).limit(limit)
    )
    calls = [call.to_dict() for call in result.scalars().all()]
    if not permissions_for_role(await role_name_for_user(db, current_user))["read_pii"]:
        calls = redact_pii(calls)
    return calls


def _company_data(company: Company, permissions: dict[str, bool]) -> dict:
    data = company.to_dict()
    if not permissions["read_financials"]:
        data.pop("annual_revenue", None)
    return data



