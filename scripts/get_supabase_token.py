"""Sign in with Supabase password auth and print a short-lived access token."""

from __future__ import annotations

import getpass
import json
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def read_frontend_env() -> dict[str, str]:
    env_path = Path(__file__).resolve().parents[1] / "frontend" / ".env"
    values: dict[str, str] = {}
    if not env_path.exists():
        raise RuntimeError(f"Frontend env file not found: {env_path}")
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


def main() -> int:
    try:
        env = read_frontend_env()
        project_url = env.get("VITE_SUPABASE_URL", "").rstrip("/")
        anon_key = env.get("VITE_SUPABASE_ANON_KEY", "")
        if not project_url or not anon_key:
            raise RuntimeError(
                "Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY in frontend/.env first."
            )

        email = input("Supabase account email: ").strip()
        password = getpass.getpass("Password: ")
        if not email or not password:
            raise RuntimeError("Email and password are required.")

        body = json.dumps({"email": email, "password": password}).encode("utf-8")
        request = Request(
            f"{project_url}/auth/v1/token?grant_type=password",
            data=body,
            headers={
                "apikey": anon_key,
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read())

        token = result.get("access_token")
        if not token:
            raise RuntimeError("Supabase response did not include an access token.")
        print("\nAccess token (short-lived; keep it private):")
        print(token)
        print(f"\nExpires in: {result.get('expires_in', 'unknown')} seconds")
        return 0
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(f"Supabase sign-in failed ({exc.code}): {detail}", file=sys.stderr)
    except (URLError, TimeoutError) as exc:
        print(f"Could not reach Supabase: {exc}", file=sys.stderr)
    except (OSError, RuntimeError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
