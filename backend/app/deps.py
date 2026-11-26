from typing import Annotated

from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings
from app.security import AuthenticatedUser, AuthError, JWTVerifier

bearer_scheme = HTTPBearer(auto_error=False)


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> AuthenticatedUser:
    """Verify the Supabase access token and return the user. The user id always comes from the
    verified token, never from a request body or query string."""
    if credentials is None or not credentials.credentials:
        raise AuthError("missing_token", "A Bearer access token is required")
    verifier: JWTVerifier = request.app.state.verifier
    # The first call per key may fetch the JWKS over the network, so keep it off the event loop.
    user = await run_in_threadpool(verifier.verify, credentials.credentials)
    request.state.user_id = user.id
    return user


CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]
