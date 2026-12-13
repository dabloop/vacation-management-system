from datetime import timedelta

from app.security import create_access_token
from tests.conftest import PASSWORD


def test_login_returns_token_and_user(client, employee):
    res = client.post("/auth/login", json={"email": employee.email, "password": PASSWORD})
    assert res.status_code == 200
    body = res.json()
    assert body["token_type"] == "bearer"
    assert body["user"] == {
        "id": employee.id,
        "full_name": employee.full_name,
        "email": employee.email,
        "role": "employee",
    }
    assert "password_hash" not in str(body)


def test_login_email_is_case_insensitive(client, employee):
    res = client.post("/auth/login", json={"email": employee.email.upper(), "password": PASSWORD})
    assert res.status_code == 200


def test_wrong_password_and_unknown_email_get_the_same_401(client, employee):
    wrong_pw = client.post("/auth/login", json={"email": employee.email, "password": "nope"})
    no_user = client.post("/auth/login", json={"email": "ghost@test.local", "password": "nope"})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()  # no user enumeration


def test_me_requires_token(client):
    res = client.get("/auth/me")
    assert res.status_code == 401
    assert res.headers["WWW-Authenticate"] == "Bearer"


def test_me_with_valid_token(client, employee, auth_headers):
    res = client.get("/auth/me", headers=auth_headers(employee))
    assert res.status_code == 200
    assert res.json()["email"] == employee.email


def test_garbage_token_is_401(client):
    res = client.get("/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert res.status_code == 401


def test_expired_token_is_401(client, employee):
    token = create_access_token(employee.id, expires_in=timedelta(seconds=-1))
    res = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401


def test_token_signed_with_other_secret_is_401(client, employee):
    import jwt

    forged = jwt.encode({"sub": str(employee.id)}, "attacker-secret", algorithm="HS256")
    res = client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert res.status_code == 401
