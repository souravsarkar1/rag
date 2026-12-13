from fastapi import APIRouter, Response, status

from app.core.dependencies import CurrentUserId, DatabaseSession
from app.core.exceptions import UnauthorizedError
from app.schemas.auth import (
    LoginRequest,
    RefreshRequest,
    SignupRequest,
    TokenResponse,
)
from app.schemas.user import UserResponse
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/signup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def signup(
    request: SignupRequest,
    response: Response,
    session: DatabaseSession,
) -> TokenResponse:
    auth_service = AuthService(session)
    user = await auth_service.signup(
        full_name=request.full_name,
        email=request.email,
        password=request.password,
    )

    access_token, refresh_token, _ = await auth_service.login(request.email, request.password)

    set_auth_cookies(response, access_token, refresh_token)

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    request: LoginRequest,
    response: Response,
    session: DatabaseSession,
) -> TokenResponse:
    auth_service = AuthService(session)
    access_token, refresh_token, user = await auth_service.login(request.email, request.password)

    set_auth_cookies(response, access_token, refresh_token)

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
    )


@router.post("/logout")
async def logout(response: Response) -> dict:
    clear_auth_cookies(response)
    return {"success": True, "message": "Logged out successfully"}


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: RefreshRequest,
    response: Response,
    session: DatabaseSession,
) -> TokenResponse:
    auth_service = AuthService(session)
    access_token, refresh_token = await auth_service.refresh_tokens(request.refresh_token)

    set_auth_cookies(response, access_token, refresh_token)

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
    )


@router.get("/me", response_model=UserResponse)
async def get_current_user(
    user_id: CurrentUserId,
    session: DatabaseSession,
) -> UserResponse:
    auth_service = AuthService(session)
    user = await auth_service.get_user_by_id(user_id)

    if not user:
        raise UnauthorizedError("User not found")

    return UserResponse.model_validate(user)


from app.core.security import clear_auth_cookies, set_auth_cookies
