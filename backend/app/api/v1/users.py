from fastapi import APIRouter, Depends

from app.core.dependencies import CurrentUserId, DatabaseSession
from app.schemas.user import UserResponse
from app.services.auth_service import AuthService

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserResponse)
async def get_current_user_profile(
    session: DatabaseSession,
    user_id: CurrentUserId,
) -> UserResponse:
    auth_service = AuthService(session)
    user = await auth_service.get_user_by_id(user_id)

    if not user:
        from app.core.exceptions import NotFoundError
        raise NotFoundError("User not found")

    return UserResponse.model_validate(user)
