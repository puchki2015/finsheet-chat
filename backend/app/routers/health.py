from fastapi import APIRouter

from app.deps import AppSettings, CurrentUser
from app.models.schemas import ErrorResponse, HealthResponse, MeResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health(settings: AppSettings) -> HealthResponse:
    return HealthResponse(status="ok", environment=settings.app_env)


@router.get(
    "/health/me",
    response_model=MeResponse,
    responses={401: {"model": ErrorResponse}},
)
async def me(user: CurrentUser) -> MeResponse:
    """Authenticated probe: proves the frontend token is accepted by the backend."""
    return MeResponse(user_id=user.id, email=user.email, role=user.role)
