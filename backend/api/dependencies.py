from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.routes_auth import get_current_user
from backend.database.connection import get_db
from backend.database.models import Role
from backend.services.permissions import has_permission


def require_permission(permission: str):
    async def check_permission(
        current_user=Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ):
        role = await db.scalar(select(Role).where(Role.id == current_user.role_id))
        role_name = role.name if role else "viewer"
        if not has_permission(role_name, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your role does not have permission to access this resource.",
            )
        return current_user

    return check_permission
