from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user_id
from app.db.database import get_async_session

DatabaseSession = Annotated[AsyncSession, Depends(get_async_session)]
CurrentUserId = Annotated[str, Depends(get_current_user_id)]


async def get_pagination_params(
    page: int = 1,
    page_size: int = 20,
) -> tuple[int, int]:
    page = max(page, 1)
    if page_size < 1:
        page_size = 20
    page_size = min(page_size, 100)
    return page, page_size


PaginationParams = Annotated[tuple[int, int], Depends(get_pagination_params)]
