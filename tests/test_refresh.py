# CMSC 447 - Shared-State Wordle
# Tests for POST /users/refresh. Uses the in-process test client, no server needed

import pytest
from conftest import PASSWORD # Dummy password password123



# Returns the session tokens of a new player
@pytest.fixture
def session(client, sofia):
    res = client.post("/users/login", json={"username": sofia["username"], "password": PASSWORD})
    assert res.status_code == 200
    return res.get_json()


def test_refresh_returns_new_tokens(client, session):
    res = client.post("/users/refresh", json={"refresh_token": session["refresh_token"]})

    assert res.status_code == 200
    body = res.get_json()
    assert set(body) == {"access_token", "refresh_token", "expires_at"}
    assert body["refresh_token"] != session["refresh_token"] # New unique token


def test_refreshed_access_token_works(client, session):
    res = client.post("/users/refresh", json={"refresh_token": session["refresh_token"]})
    token = res.get_json()["access_token"]

    res = client.get("/games/match", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200


def test_rotated_refresh_token_can_refresh_again(client, session):
    first  = client.post("/users/refresh", json={"refresh_token": session["refresh_token"]})
    second = client.post("/users/refresh", json={"refresh_token": first.get_json()["refresh_token"]})
    assert second.status_code == 200
