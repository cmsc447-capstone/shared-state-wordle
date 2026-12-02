from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
from supabase import AuthApiError
from postgrest.exceptions import APIError
import flask_server as app_module
import helpers

URL = "/users"   # match your decorator
FAKE_ID = "11111111-2222-3333-4444-555555555555"
GOOD = {"username": "alice", "email": "alice@example.com", "password": "hunter2hunter2"}


@pytest.fixture
def client():
    app_module.app.config["TESTING"] = True
    # TESTING re-raises unhandled errors into the test; turn that off to get the real 500
    app_module.app.config["PROPAGATE_EXCEPTIONS"] = False
    return app_module.app.test_client()


def fake_supabase(existing=None, create_error=None, update_error=None):
    sb = MagicMock()

    # username check: table().select().ilike().limit().execute()
    sb.table.return_value.select.return_value.ilike.return_value \
        .limit.return_value.execute.return_value.data = existing or []

    # Auth user creation (the on_auth_user_created trigger inserts the player row)
    if create_error:
        sb.auth.admin.create_user.side_effect = create_error
    else:
        sb.auth.admin.create_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id=FAKE_ID)
        )

    # language update: table().update().eq().execute()
    if update_error:
        sb.table.return_value.update.return_value.eq.return_value.execute.side_effect = update_error

    return sb


def use(monkeypatch, sb):
    # helpers does "from db import admin", so patch the name helpers calls
    monkeypatch.setattr(helpers, "admin", lambda: sb)


def test_success(client, monkeypatch):
    sb = fake_supabase()
    use(monkeypatch, sb)

    res = client.post(URL, json=GOOD)

    assert res.status_code == 201
    body = res.get_json()
    assert body["username"] == "alice"
    assert body["player_id"] == FAKE_ID
    assert "password" not in body

    # Auth got the credentials, and the username for the trigger in user_metadata
    sb.auth.admin.create_user.assert_called_once()
    sent = sb.auth.admin.create_user.call_args[0][0]
    assert sent["email"] == "alice@example.com"
    assert sent["user_metadata"] == {"username": "alice"}
    sb.table.return_value.insert.assert_not_called()    # the trigger makes the player row


def test_duplicate_username(client, monkeypatch):
    sb = fake_supabase(existing=[{"player_id": "someone-else"}])
    use(monkeypatch, sb)

    res = client.post(URL, json=GOOD)

    assert res.status_code == 409
    sb.auth.admin.create_user.assert_not_called()


def test_duplicate_email(client, monkeypatch):
    err = AuthApiError("Email already registered", 422, "email_exists")
    sb = fake_supabase(create_error=err)
    use(monkeypatch, sb)

    res = client.post(URL, json=GOOD)

    assert res.status_code == 409
    assert res.get_json() == {"error": "Email already registered"}


def test_username_race(client, monkeypatch):
    # Another signup takes the username between the check and create_user, so
    # the trigger's insert fails and Supabase rolls the Auth user back itself
    err = AuthApiError("Database error creating new user", 500, "unexpected_failure")
    sb = fake_supabase(create_error=err)
    check = sb.table.return_value.select.return_value.ilike.return_value.limit.return_value.execute
    check.side_effect = [SimpleNamespace(data=[]), SimpleNamespace(data=[{"player_id": "someone-else"}])]
    use(monkeypatch, sb)

    res = client.post(URL, json=GOOD)

    assert res.status_code == 409
    sb.auth.admin.delete_user.assert_not_called()


def test_language_failure_rolls_back_auth_user(client, monkeypatch):
    err = APIError({"message": "fk", "code": "23503", "hint": None, "details": None})
    sb = fake_supabase(update_error=err)
    use(monkeypatch, sb)

    res = client.post(URL, json={**GOOD, "lang_code": "xx"})

    assert res.status_code == 400
    sb.auth.admin.delete_user.assert_called_once_with(FAKE_ID)


def test_auth_failure(client, monkeypatch):
    sb = fake_supabase(create_error=Exception("auth down"))
    use(monkeypatch, sb)

    res = client.post(URL, json=GOOD)

    assert res.status_code == 500
    assert res.get_json() == {"error": "Internal Server Error"}


def test_weak_password_from_supabase(client, monkeypatch):
    err = AuthApiError("Password too weak", 422, "weak_password")
    sb = fake_supabase(create_error=err)
    use(monkeypatch, sb)

    assert client.post(URL, json=GOOD).status_code == 400


@pytest.mark.parametrize("body", [
    {},
    {**GOOD, "username": "ab"},              # too short
    {**GOOD, "username": "bad name!"},       # invalid characters
    {**GOOD, "email": "not-an-email"},       # bad email
    {**GOOD, "password": "short"},           # short password
])
def test_bad_input(client, monkeypatch, body):
    sb = fake_supabase()
    use(monkeypatch, sb)

    assert client.post(URL, json=body).status_code == 400
    sb.auth.admin.create_user.assert_not_called()