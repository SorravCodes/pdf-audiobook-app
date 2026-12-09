import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from backend.database import Base, get_db
from backend.main import app
from backend.models import User
from backend.security import hash_password

# Isolated in-memory SQLite database for fast, clean tests
TEST_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=TEST_ENGINE)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def setup_test_db():
    Base.metadata.create_all(bind=TEST_ENGINE)
    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=TEST_ENGINE)


client = TestClient(app)


def test_register_and_get_profile():
    res = client.post(
        "/auth/register",
        json={"email": "reader@example.com", "full_name": "Aarav Sharma", "password": "Password123"},
    )
    assert res.status_code == 201
    data = res.json()
    assert data["user"]["email"] == "reader@example.com"
    assert data["user"]["role"] == "user"
    assert "hashed_password" not in data["user"]
    assert "refresh_token" in res.cookies

    me_res = client.get("/auth/me", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert me_res.status_code == 200
    assert me_res.json()["full_name"] == "Aarav Sharma"


def test_reject_weak_password_and_duplicate_email():
    weak_res = client.post(
        "/auth/register",
        json={"email": "weak@example.com", "full_name": "Weak Pass", "password": "password"},
    )
    assert weak_res.status_code == 422

    client.post(
        "/auth/register",
        json={"email": "dup@example.com", "full_name": "First User", "password": "Password123"},
    )
    dup_res = client.post(
        "/auth/register",
        json={"email": "dup@example.com", "full_name": "Second User", "password": "Password123"},
    )
    assert dup_res.status_code == 409


def test_login_invalid_credentials():
    client.post(
        "/auth/register",
        json={"email": "login@example.com", "full_name": "Priya Nair", "password": "Password123"},
    )
    bad_res = client.post(
        "/auth/login",
        json={"email": "login@example.com", "password": "WrongPassword1"},
    )
    assert bad_res.status_code == 401


def test_refresh_token_rotation_and_logout():
    reg_res = client.post(
        "/auth/register",
        json={"email": "rotate@example.com", "full_name": "Rohan Verma", "password": "Password123"},
    )
    old_cookie = reg_res.cookies.get("refresh_token")
    assert old_cookie is not None

    # Refresh issues a new access token and rotates the refresh cookie
    ref_res = client.post("/auth/refresh")
    assert ref_res.status_code == 200
    assert ref_res.json()["access_token"]

    # Replaying the old revoked refresh cookie must fail
    client.cookies.set("refresh_token", old_cookie)
    replay_res = client.post("/auth/refresh")
    assert replay_res.status_code == 401

    # Logout clears active session
    logout_res = client.post("/auth/logout")
    assert logout_res.status_code == 200


def test_role_based_access_control():
    # Regular user cannot access /auth/admin/users
    user_res = client.post(
        "/auth/register",
        json={"email": "regular@example.com", "full_name": "Regular User", "password": "Password123"},
    )
    user_token = user_res.json()["access_token"]
    forbidden_res = client.get("/auth/admin/users", headers={"Authorization": f"Bearer {user_token}"})
    assert forbidden_res.status_code == 403

    # Seed an admin user directly and verify access succeeds
    db = TestingSessionLocal()
    admin_user = User(
        email="admin@example.com",
        full_name="System Admin",
        hashed_password=hash_password("AdminPass123"),
        role="admin",
    )
    db.add(admin_user)
    db.commit()
    db.close()

    admin_login = client.post(
        "/auth/login",
        json={"email": "admin@example.com", "password": "AdminPass123"},
    )
    admin_token = admin_login.json()["access_token"]
    ok_res = client.get("/auth/admin/users", headers={"Authorization": f"Bearer {admin_token}"})
    assert ok_res.status_code == 200
    assert len(ok_res.json()) == 2