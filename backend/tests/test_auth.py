import pytest
from httpx import AsyncClient, ASGITransport

from lake.database import get_db
from lake.models import User
from api.auth import hash_password
from main import app


@pytest.mark.asyncio
async def test_login_and_protected_route(db_session):
    # Seed a user directly
    user = User(
        email="user@klarlens.local",
        hashed_password=hash_password("s3cret-pass"),
        is_active=True,
        is_admin=True,
    )
    db_session.add(user)
    await db_session.flush()

    async def _get_db_override():
        yield db_session

    # NOTE: deliberately do NOT override get_current_user here — we test the real guard.
    app.dependency_overrides[get_db] = _get_db_override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            # 1. Protected route without a token -> 401
            unauth = await ac.get("/api/v1/emails/")
            assert unauth.status_code == 401

            # 2. Wrong password -> 401
            bad = await ac.post("/api/v1/auth/login", json={"email": "user@klarlens.local", "password": "nope"})
            assert bad.status_code == 401

            # 3. Correct login -> token
            ok = await ac.post("/api/v1/auth/login", json={"email": "user@klarlens.local", "password": "s3cret-pass"})
            assert ok.status_code == 200
            token = ok.json()["access_token"]
            assert token

            # 4. Protected route with token -> 200
            headers = {"Authorization": f"Bearer {token}"}
            auth = await ac.get("/api/v1/emails/", headers=headers)
            assert auth.status_code == 200

            # 5. /auth/me returns the current user
            me = await ac.get("/api/v1/auth/me", headers=headers)
            assert me.status_code == 200
            assert me.json()["email"] == "user@klarlens.local"
    finally:
        app.dependency_overrides.clear()
