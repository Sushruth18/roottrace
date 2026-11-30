from shoplite.services import auth


def test_login_then_verify(start):
    client, _ = start("auth")
    token = client.post("/login", json={"username": "alice"}).json()["token"]
    response = client.post("/verify", json={"token": token})
    assert (response.status_code, response.json()) == (200, {"user_id": "u-1001"})
    assert client.post("/login", json={"username": "alice"}).json()["token"] != token


def test_failures(start):
    client, _ = start("auth")
    assert len(auth.USERS) == 10
    assert client.post("/login", json={"username": "mallory"}).status_code == 401
    assert client.post("/login", json={"username": "a" * 65}).status_code == 422
    assert client.post("/verify", json={"token": "unknown"}).status_code == 401


def test_session_store_is_bounded(start, monkeypatch):
    monkeypatch.setattr(auth, "MAX_SESSIONS", 2)
    client, _ = start("auth")
    tokens = [client.post("/login", json={"username": "bob"}).json()["token"] for _ in range(3)]
    statuses = [client.post("/verify", json={"token": t}).status_code for t in tokens]
    assert statuses == [401, 200, 200]
