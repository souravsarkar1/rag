from httpx import AsyncClient


class TestAuth:
    async def test_signup_success(self, client: AsyncClient):
        response = await client.post(
            "/api/v1/auth/signup",
            json={
                "full_name": "John Doe",
                "email": "john@example.com",
                "password": "StrongPassword123!",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["token_type"] == "bearer"

    async def test_signup_duplicate_email(self, client: AsyncClient, test_user):
        response = await client.post(
            "/api/v1/auth/signup",
            json={
                "full_name": "Another User",
                "email": test_user.email,
                "password": "StrongPassword123!",
            },
        )
        assert response.status_code == 409

    async def test_signup_invalid_password(self, client: AsyncClient):
        response = await client.post(
            "/api/v1/auth/signup",
            json={
                "full_name": "John Doe",
                "email": "john2@example.com",
                "password": "weak",
            },
        )
        assert response.status_code == 422

    async def test_signup_invalid_email(self, client: AsyncClient):
        response = await client.post(
            "/api/v1/auth/signup",
            json={
                "full_name": "John Doe",
                "email": "not-an-email",
                "password": "StrongPassword123!",
            },
        )
        assert response.status_code == 422

    async def test_login_success(self, client: AsyncClient, test_user):
        response = await client.post(
            "/api/v1/auth/login",
            json={
                "email": test_user.email,
                "password": "TestPassword123!",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert "refresh_token" in data

    async def test_login_invalid_password(self, client: AsyncClient, test_user):
        response = await client.post(
            "/api/v1/auth/login",
            json={
                "email": test_user.email,
                "password": "WrongPassword123!",
            },
        )
        assert response.status_code == 401

    async def test_login_nonexistent_user(self, client: AsyncClient):
        response = await client.post(
            "/api/v1/auth/login",
            json={
                "email": "nonexistent@example.com",
                "password": "StrongPassword123!",
            },
        )
        assert response.status_code == 401

    async def test_get_me(self, client: AsyncClient, auth_headers):
        response = await client.get("/api/v1/auth/me", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["email"] == "test@example.com"
        assert data["full_name"] == "Test User"

    async def test_get_me_unauthorized(self, client: AsyncClient):
        response = await client.get("/api/v1/auth/me")
        assert response.status_code == 401

    async def test_logout(self, client: AsyncClient, auth_headers):
        response = await client.post("/api/v1/auth/logout", headers=auth_headers)
        assert response.status_code == 200

    async def test_refresh_token(self, client: AsyncClient, test_user):
        from app.core.security import create_refresh_token
        refresh_token = create_refresh_token({"sub": test_user.id, "email": test_user.email})

        response = await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": refresh_token},
        )
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert "refresh_token" in data
