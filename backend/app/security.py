"""Supabase JWT verification.

Deliberately free of FastAPI imports so it can be unit-tested on its own.

Supabase projects sign access tokens in one of two ways:
  * legacy shared secret  -> HS256, verified with the project's JWT secret
  * signing keys          -> ES256 / RS256, verified with the public keys served from the JWKS endpoint

The algorithm is chosen from an allow-list that is tied to the key material we hold, never taken
on trust from the token header. That blocks "alg: none" and HS256-with-public-key confusion attacks.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import jwt
from jwt import PyJWKClient

logger = logging.getLogger(__name__)

ASYMMETRIC_ALGORITHMS = frozenset({"ES256", "RS256"})


class AuthError(Exception):
    """Raised when a request cannot be authenticated."""

    def __init__(self, code: str, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class AuthenticatedUser:
    id: str
    email: str | None
    role: str
    claims: dict[str, Any] = field(default_factory=dict, repr=False)


class SigningKeyProvider(Protocol):
    def get_signing_key_from_jwt(self, token: str) -> Any:  # returns an object with a .key attribute
        ...


class JWTVerifier:
    def __init__(
        self,
        *,
        hs256_secret: str | None = None,
        jwks_url: str | None = None,
        jwk_client: SigningKeyProvider | None = None,
        issuer: str | None = None,
        audience: str = "authenticated",
        leeway_seconds: int = 10,
    ) -> None:
        if not (hs256_secret or jwks_url or jwk_client):
            raise ValueError("Provide an HS256 secret and/or a JWKS URL to verify tokens")
        self._secret = hs256_secret or None
        self._jwk_client: SigningKeyProvider | None = jwk_client or (
            PyJWKClient(jwks_url, cache_keys=True, lifespan=3600, timeout=5) if jwks_url else None
        )
        self._issuer = issuer
        self._audience = audience
        self._leeway = leeway_seconds

    def verify(self, token: str) -> AuthenticatedUser:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise AuthError("invalid_token", "Malformed access token") from exc

        alg = header.get("alg")
        key: Any
        if alg == "HS256" and self._secret:
            key = self._secret
        elif alg in ASYMMETRIC_ALGORITHMS and self._jwk_client is not None:
            key = self._resolve_asymmetric_key(token)
        else:
            raise AuthError("invalid_token", "Unsupported token algorithm")

        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=[alg],
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": ["exp", "sub", "aud"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise AuthError("token_expired", "Access token has expired") from exc
        except jwt.PyJWTError as exc:
            logger.info("JWT rejected: %s", type(exc).__name__)
            raise AuthError("invalid_token", "Invalid access token") from exc

        return self._to_user(claims)

    def _resolve_asymmetric_key(self, token: str) -> Any:
        assert self._jwk_client is not None
        try:
            return self._jwk_client.get_signing_key_from_jwt(token).key
        except jwt.PyJWKClientConnectionError as exc:
            logger.warning("Could not reach the JWKS endpoint: %s", exc)
            raise AuthError(
                "auth_unavailable", "Unable to verify credentials right now", 503
            ) from exc
        except jwt.PyJWTError as exc:
            raise AuthError("invalid_token", "Invalid access token") from exc

    @staticmethod
    def _to_user(claims: dict[str, Any]) -> AuthenticatedUser:
        # Reject the public anon key and the service-role key: only signed-in end users.
        if claims.get("role") != "authenticated":
            raise AuthError("invalid_token", "Token does not belong to a signed-in user")
        try:
            user_id = str(uuid.UUID(str(claims["sub"])))
        except (ValueError, KeyError) as exc:
            raise AuthError("invalid_token", "Invalid access token") from exc
        email = claims.get("email")
        return AuthenticatedUser(
            id=user_id,
            email=email if isinstance(email, str) else None,
            role="authenticated",
            claims=claims,
        )
