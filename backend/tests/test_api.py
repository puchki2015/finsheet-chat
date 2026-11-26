"""HTTP-level tests. Skipped automatically when fastapi / httpx are not installed."""

import time
import uuid

import jwt
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("pydantic_settings")

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

SECRET = "api-test-secret-api-test-secret-12345"
SUPABASE_URL = "https://proj.supabase.co"
ORIGIN = "http://localhost:5173"
USER_ID = str(uuid.uuid4())


@pytest.fixture(scope="module")
def client():
    settings = Settings(
        supabase_url=SUPABASE_URL,
        supabase_jwt_secret=SECRET,
        cors_origins=ORIGIN,
        app_env="test",
        _env_file=None,
    )
    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        yield c


def token(**overrides):
    claims = {
        "sub": USER_ID,
        "aud": "authenticated",
        "role": "authenticated",
        "email": "me@example.com",
        "iss": f"{SUPABASE_URL}/auth/v1",
        "exp": int(time.time()) + 3600,
    }
    claims.update(overrides)
    return jwt.encode(claims, SECRET, algorithm="HS256")


def bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_health_is_public(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "environment": "test"}


def test_me_requires_token(client):
    r = client.get("/health/me")
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"
    body = r.json()["error"]
    assert body["code"] == "missing_token"
    assert body["request_id"]


def test_me_rejects_garbage_token(client):
    r = client.get("/health/me", headers=bearer("garbage"))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_token"


def test_me_rejects_expired_token(client):
    r = client.get("/health/me", headers=bearer(token(exp=int(time.time()) - 600)))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "token_expired"


def test_me_rejects_anon_role(client):
    r = client.get("/health/me", headers=bearer(token(role="anon")))
    assert r.status_code == 401


def test_me_returns_user_from_token(client):
    r = client.get("/health/me", headers=bearer(token()))
    assert r.status_code == 200
    assert r.json() == {"user_id": USER_ID, "email": "me@example.com", "role": "authenticated"}


def test_user_id_in_query_string_is_ignored(client):
    r = client.get(f"/health/me?user_id={uuid.uuid4()}", headers=bearer(token()))
    assert r.json()["user_id"] == USER_ID


def test_unknown_route_uses_error_format(client):
    r = client.get("/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_request_id_is_echoed_when_safe_and_replaced_when_not(client):
    assert client.get("/health", headers={"X-Request-ID": "abc-123"}).headers["x-request-id"] == "abc-123"
    replaced = client.get("/health", headers={"X-Request-ID": "bad id with spaces"})
    assert replaced.headers["x-request-id"] != "bad id with spaces"


def test_cors_preflight_allows_configured_origin(client):
    r = client.options(
        "/health/me",
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == ORIGIN


def test_cors_preflight_rejects_other_origin(client):
    r = client.options(
        "/health/me",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in r.headers
