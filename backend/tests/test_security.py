"""Unit tests for JWT verification (needs only PyJWT + cryptography)."""

import base64
import hashlib
import hmac
import json
import time
import uuid
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.security import AuthError, JWTVerifier

SECRET = "unit-test-secret-unit-test-secret-1234"
ISSUER = "https://proj.supabase.co/auth/v1"
USER_ID = str(uuid.uuid4())


def make_claims(**overrides):
    claims = {
        "sub": USER_ID,
        "aud": "authenticated",
        "role": "authenticated",
        "email": "user@example.com",
        "iss": ISSUER,
        "iat": int(time.time()),
        "exp": int(time.time()) + 3600,
    }
    claims.update(overrides)
    return {k: v for k, v in claims.items() if v is not None}


def hs256(claims=None, secret=SECRET):
    return jwt.encode(claims or make_claims(), secret, algorithm="HS256")


@pytest.fixture
def verifier():
    return JWTVerifier(hs256_secret=SECRET, issuer=ISSUER)


def expect_error(verifier, token, code):
    with pytest.raises(AuthError) as info:
        verifier.verify(token)
    assert info.value.code == code
    return info.value


# --- HS256 -----------------------------------------------------------------


def test_valid_token_returns_user(verifier):
    user = verifier.verify(hs256())
    assert user.id == USER_ID
    assert user.email == "user@example.com"
    assert user.role == "authenticated"


def test_expired_token(verifier):
    expect_error(verifier, hs256(make_claims(exp=int(time.time()) - 600)), "token_expired")


def test_small_clock_skew_is_tolerated(verifier):
    assert verifier.verify(hs256(make_claims(exp=int(time.time()) - 3)))


def test_wrong_secret(verifier):
    expect_error(verifier, hs256(secret="another-secret-another-secret-12345"), "invalid_token")


def test_wrong_audience(verifier):
    expect_error(verifier, hs256(make_claims(aud="someone-else")), "invalid_token")


def test_wrong_issuer(verifier):
    expect_error(verifier, hs256(make_claims(iss="https://evil.example/auth/v1")), "invalid_token")


def test_missing_issuer_rejected_when_issuer_is_enforced(verifier):
    expect_error(verifier, hs256(make_claims(iss=None)), "invalid_token")


def test_missing_subject(verifier):
    expect_error(verifier, hs256(make_claims(sub=None)), "invalid_token")


def test_non_uuid_subject(verifier):
    expect_error(verifier, hs256(make_claims(sub="not-a-uuid")), "invalid_token")


def test_missing_expiry(verifier):
    expect_error(verifier, hs256(make_claims(exp=None)), "invalid_token")


@pytest.mark.parametrize("role", ["anon", "service_role"])
def test_non_user_roles_rejected(verifier, role):
    expect_error(verifier, hs256(make_claims(role=role)), "invalid_token")


def test_garbage_token(verifier):
    expect_error(verifier, "not.a.jwt", "invalid_token")


def test_alg_none_rejected(verifier):
    def b64(data: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    token = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64(make_claims())}."
    expect_error(verifier, token, "invalid_token")


def test_hs256_rejected_when_no_secret_is_configured():
    jwks_only = JWTVerifier(jwk_client=SimpleNamespace(), issuer=ISSUER)
    expect_error(jwks_only, hs256(), "invalid_token")


def test_requires_some_key_material():
    with pytest.raises(ValueError):
        JWTVerifier()


# --- ES256 via JWKS ----------------------------------------------------------


class StubJWKClient:
    def __init__(self, public_key=None, error=None):
        self._public_key = public_key
        self._error = error

    def get_signing_key_from_jwt(self, token):
        if self._error:
            raise self._error
        return SimpleNamespace(key=self._public_key)


@pytest.fixture
def ec_keys():
    private = ec.generate_private_key(ec.SECP256R1())
    return private, private.public_key()


def es256(private, claims=None):
    return jwt.encode(claims or make_claims(), private, algorithm="ES256", headers={"kid": "k1"})


def test_es256_token_verified_with_jwks(ec_keys):
    private, public = ec_keys
    verifier = JWTVerifier(jwk_client=StubJWKClient(public), issuer=ISSUER)
    assert verifier.verify(es256(private)).id == USER_ID


def test_es256_signed_by_unknown_key_is_rejected(ec_keys):
    private, _ = ec_keys
    other_public = ec.generate_private_key(ec.SECP256R1()).public_key()
    verifier = JWTVerifier(jwk_client=StubJWKClient(other_public), issuer=ISSUER)
    expect_error(verifier, es256(private), "invalid_token")


def test_unknown_kid_is_rejected(ec_keys):
    private, _ = ec_keys
    verifier = JWTVerifier(
        jwk_client=StubJWKClient(error=jwt.PyJWKClientError("kid not found")), issuer=ISSUER
    )
    expect_error(verifier, es256(private), "invalid_token")


def test_jwks_outage_returns_503(ec_keys):
    private, _ = ec_keys
    verifier = JWTVerifier(
        jwk_client=StubJWKClient(error=jwt.PyJWKClientConnectionError("down")), issuer=ISSUER
    )
    err = expect_error(verifier, es256(private), "auth_unavailable")
    assert err.status_code == 503


def test_expired_es256_token(ec_keys):
    private, public = ec_keys
    verifier = JWTVerifier(jwk_client=StubJWKClient(public), issuer=ISSUER)
    expect_error(verifier, es256(private, make_claims(exp=int(time.time()) - 600)), "token_expired")


def test_algorithm_confusion_attack_is_blocked(ec_keys):
    """An attacker signs an HS256 token using the (public) verification key as the HMAC secret."""
    _, public = ec_keys
    public_pem = public.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()
    # Current PyJWT refuses to sign with a PEM key, so build the forged token by hand like an
    # attacker would.
    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    signing_input = (
        b64(json.dumps({"alg": "HS256", "typ": "JWT", "kid": "k1"}).encode())
        + "."
        + b64(json.dumps(make_claims()).encode())
    )
    signature = hmac.new(public_pem.encode(), signing_input.encode(), hashlib.sha256).digest()
    forged = f"{signing_input}.{b64(signature)}"

    # JWKS-only verifier: HS256 is not accepted at all.
    jwks_only = JWTVerifier(jwk_client=StubJWKClient(public), issuer=ISSUER)
    expect_error(jwks_only, forged, "invalid_token")

    # Verifier that also has a legacy secret: HS256 is verified against that secret only.
    both = JWTVerifier(hs256_secret=SECRET, jwk_client=StubJWKClient(public), issuer=ISSUER)
    expect_error(both, forged, "invalid_token")
