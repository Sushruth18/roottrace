"""GET /api/audit and GET /api/audit/verify (read only, hash-chained audit log).

Rows are written with app.core.audit.record (the one writer), so the chain is real.
Tampering is done with plain UPDATEs on the throwaway test database, the way an
attacker with database access would do it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from app.core import audit
from app.db.models import User
from app.main import create_app

T0 = datetime(2026, 12, 7, 9, 0, 0, tzinfo=UTC)

ENTRY_KEYS = {
    "id",
    "at",
    "actor",
    "event",
    "entity",
    "entity_id",
    "payload",
    "prev_hash",
    "hash",
    "actor_user_id",
}


@pytest.fixture
def client(make_settings, sessions):
    with TestClient(create_app(make_settings(env="test"))) as test_client:
        yield test_client


@pytest.fixture
def add(sessions):
    """add(**fields) appends one audit row (committed) and returns its id."""
    counter = {"n": 0}

    def _add(
        *,
        actor: str = "system",
        event: str = "incident.opened",
        entity: str = "incident",
        entity_id: str = "INC-0001",
        payload: dict | None = None,
        at: datetime | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> int:
        counter["n"] += 1
        with sessions.begin() as session:
            row = audit.record(
                session,
                actor=actor,
                event=event,
                entity=entity,
                entity_id=entity_id,
                payload=payload if payload is not None else {"n": counter["n"]},
                at=at or T0 + timedelta(minutes=counter["n"]),
                actor_user_id=actor_user_id,
            )
            return row.id

    return _add


def _ids(response) -> list[int]:
    assert response.status_code == 200, response.text
    return [entry["id"] for entry in response.json()]


# ------------------------------------------------------------------ GET /api/audit


def test_list_returns_the_shape_the_frontend_reads(client, sessions, add):
    with sessions.begin() as session:
        user = User(username="maya", role="approver")
        session.add(user)
        session.flush()
        user_id = user.id
    row_id = add(
        actor="user",
        event="action.approved",
        entity="action",
        entity_id="a-1",
        payload={"new_status": "approved"},
        actor_user_id=user_id,
        at=T0,
    )

    response = client.get("/api/audit")

    assert response.status_code == 200
    (entry,) = (
        response.json()
    )  # a bare list, as AuditLogEntry[] in frontend/src/types/api.ts
    assert set(entry) == ENTRY_KEYS
    assert entry["id"] == row_id
    assert entry["at"].startswith("2026-12-07T09:00:00")
    assert datetime.fromisoformat(entry["at"]) == T0
    assert entry["actor"] == "user"
    assert entry["event"] == "action.approved"
    assert entry["entity"] == "action"
    assert entry["entity_id"] == "a-1"
    assert entry["payload"] == {"new_status": "approved"}
    assert entry["prev_hash"] == audit.GENESIS_PREV_HASH
    assert len(entry["hash"]) == 64
    assert entry["actor_user_id"] == str(user_id)


def test_list_is_newest_first_by_id(client, add):
    first, second, third = add(), add(), add()

    assert _ids(client.get("/api/audit")) == [third, second, first]


def test_list_of_an_empty_table_is_an_empty_list(client):
    response = client.get("/api/audit")

    assert response.status_code == 200
    assert response.json() == []


def test_limit_defaults_to_100_and_is_capped_at_500(client, add):
    for _ in range(3):
        add()

    assert len(client.get("/api/audit").json()) == 3
    assert len(_ids(client.get("/api/audit?limit=2"))) == 2
    assert client.get("/api/audit?limit=500").status_code == 200
    assert client.get("/api/audit?limit=501").status_code == 422
    assert client.get("/api/audit?limit=0").status_code == 422


def test_default_limit_is_100(client, sessions):
    with sessions.begin() as session:
        for n in range(101):
            audit.record(
                session,
                actor="system",
                event="tick",
                entity="job",
                entity_id=str(n),
                payload={},
                at=T0 + timedelta(seconds=n),
            )

    assert len(client.get("/api/audit").json()) == 100


def test_before_id_pages_backwards_without_gaps_or_repeats(client, add):
    ids = [add() for _ in range(5)]  # oldest .. newest

    page_1 = _ids(client.get("/api/audit?limit=2"))
    page_2 = _ids(client.get(f"/api/audit?limit=2&before_id={page_1[-1]}"))
    page_3 = _ids(client.get(f"/api/audit?limit=2&before_id={page_2[-1]}"))

    assert page_1 == [ids[4], ids[3]]
    assert page_2 == [ids[2], ids[1]]
    assert page_3 == [ids[0]]
    assert client.get(f"/api/audit?before_id={ids[0]}").json() == []


# ------------------------------------------------------------------ filters


def test_entity_filter_is_an_exact_match(client, add):
    action = add(entity="action", entity_id="a-1")
    add(entity="incident", entity_id="INC-1")
    add(entity="hypothesis", entity_id="h-1")

    assert _ids(client.get("/api/audit", params={"entity": "action"})) == [action]
    assert client.get("/api/audit", params={"entity": "acti"}).json() == []


def test_actor_filter_is_an_exact_match(client, add):
    add(actor="system")
    executor = add(actor="executor")
    add(actor="gemini")

    assert _ids(client.get("/api/audit", params={"actor": "executor"})) == [executor]


def test_filters_combine_with_paging(client, add):
    add(actor="user", entity="action")
    keep_1 = add(actor="user", entity="action")
    add(actor="system", entity="action")
    keep_2 = add(actor="user", entity="action")
    add(actor="user", entity="incident")

    params = {"actor": "user", "entity": "action", "limit": 1}
    page_1 = _ids(client.get("/api/audit", params=params))
    page_2 = _ids(client.get("/api/audit", params=params | {"before_id": page_1[-1]}))

    assert page_1 == [keep_2]
    assert page_2 == [keep_1]


def test_since_keeps_rows_at_or_after_the_instant(client, add):
    add(at=T0)
    boundary = add(at=T0 + timedelta(hours=1))
    newest = add(at=T0 + timedelta(hours=2))

    since = (T0 + timedelta(hours=1)).isoformat()

    assert _ids(client.get("/api/audit", params={"since": since})) == [newest, boundary]


def test_since_honours_a_utc_offset_and_reads_a_naive_value_as_utc(client, add):
    add(at=T0)
    kept = add(at=T0 + timedelta(hours=1))

    # 11:30+02:00 is 09:30 UTC; 10:00:00 with no offset is read as 10:00 UTC.
    assert _ids(
        client.get("/api/audit", params={"since": "2026-12-07T11:30:00+02:00"})
    ) == [kept]
    assert _ids(client.get("/api/audit", params={"since": "2026-12-07T10:00:00"})) == [
        kept
    ]
    assert (
        client.get("/api/audit", params={"since": "2026-12-07T10:00:01"}).json() == []
    )


@pytest.mark.parametrize("bad", ["yesterday", "2026-13-45T00:00:00", "12/07/2026", ""])
def test_an_invalid_since_is_a_422(client, add, bad):
    add()

    response = client.get("/api/audit", params={"since": bad})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


# ------------------------------------------------------------------ q


@pytest.fixture
def searchable(add) -> dict[str, int]:
    return {
        "percent": add(
            event="action.approved",
            entity="action",
            entity_id="a-1",
            payload={"note": "100% sure"},
        ),
        "underscore": add(
            event="hypothesis.reviewed",
            entity="hypothesis",
            entity_id="h_2",
            payload={"x": "plain"},
        ),
        "slash": add(
            event="incident.opened", entity_id="INC-1", payload={"path": "/api/x"}
        ),
    }


def test_q_matches_event_entity_id_or_payload_ignoring_case(client, searchable):
    def hits(q: str) -> list[int]:
        return _ids(client.get("/api/audit", params={"q": q}))

    assert hits("APPROVED") == [searchable["percent"]]  # event
    assert hits("inc-1") == [searchable["slash"]]  # entity_id
    assert hits("SURE") == [searchable["percent"]]  # payload text
    assert hits("nothing like this") == []


def test_q_percent_is_a_literal_not_a_wildcard(client, searchable):
    assert _ids(client.get("/api/audit", params={"q": "%"})) == [searchable["percent"]]


def test_q_underscore_is_a_literal_not_a_wildcard(client, searchable):
    assert _ids(client.get("/api/audit", params={"q": "_"})) == [
        searchable["underscore"]
    ]


def test_q_escape_character_is_a_literal(client, searchable):
    assert _ids(client.get("/api/audit", params={"q": "/"})) == [searchable["slash"]]
    assert client.get("/api/audit", params={"q": "\\"}).json() == []


def test_q_quotes_and_sql_syntax_are_plain_text(client, searchable):
    # Parameterized: a quote does not end the string, and `OR 1=1` is not evaluated.
    for hostile in ("x' OR '1'='1", "') OR (1=1) --", '"; SELECT 1; --'):
        response = client.get("/api/audit", params={"q": hostile})

        assert response.status_code == 200, hostile
        assert response.json() == [], hostile


def test_q_combines_with_the_other_filters(client, searchable):
    response = client.get("/api/audit", params={"q": "o", "entity": "incident"})

    assert _ids(response) == [searchable["slash"]]


# ------------------------------------------------------------------ GET /api/audit/verify


@pytest.fixture
def tamper(sessions):
    """tamper(sql, **params): a raw UPDATE on the test database, outside the writer."""

    def _tamper(sql: str, **params) -> None:
        with sessions.begin() as session:
            result = session.execute(text(sql), params)
            assert result.rowcount == 1

    return _tamper


def _verify(client) -> dict:
    response = client.get("/api/audit/verify")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"valid", "checked_entries", "broken_at_id"}
    return body


def test_verify_of_an_empty_table_is_valid_with_nothing_checked(client):
    assert _verify(client) == {
        "valid": True,
        "checked_entries": 0,
        "broken_at_id": None,
    }


def test_verify_accepts_an_intact_chain(client, add):
    for _ in range(5):
        add()

    assert _verify(client) == {
        "valid": True,
        "checked_entries": 5,
        "broken_at_id": None,
    }


def test_verify_finds_a_tampered_payload(client, add, tamper):
    ids = [add(payload={"new_status": "approved"}) for _ in range(5)]
    tamper(
        "UPDATE audit_log SET payload = CAST(:p AS jsonb) WHERE id = :id",
        p='{"new_status": "rejected"}',
        id=ids[2],
    )

    body = _verify(client)

    assert body["valid"] is False
    assert body["broken_at_id"] == ids[2]
    assert body["checked_entries"] == 3  # stopped at the break: ids[0], ids[1], ids[2]


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("actor", "gemini"),
        ("event", "action.executed"),
        ("entity", "hypothesis"),
        ("entity_id", "INC-9999"),
        ("at", "2026-01-01T00:00:00Z"),
    ],
)
def test_verify_finds_any_changed_field(client, add, tamper, column, value):
    ids = [add() for _ in range(3)]
    # column names come from the parametrize list above, never from input
    tamper(f"UPDATE audit_log SET {column} = :v WHERE id = :id", v=value, id=ids[1])

    body = _verify(client)

    assert body["valid"] is False
    assert body["broken_at_id"] == ids[1]


def test_verify_finds_a_changed_prev_hash(client, add, tamper):
    ids = [add() for _ in range(4)]
    tamper("UPDATE audit_log SET prev_hash = :h WHERE id = :id", h="f" * 64, id=ids[2])

    body = _verify(client)

    assert body["valid"] is False
    assert body["broken_at_id"] == ids[2]


def test_verify_requires_the_first_row_to_start_at_the_genesis_hash(
    client, add, tamper
):
    ids = [add() for _ in range(2)]
    tamper("UPDATE audit_log SET prev_hash = :h WHERE id = :id", h="1" * 64, id=ids[0])

    body = _verify(client)

    assert body == {"valid": False, "checked_entries": 1, "broken_at_id": ids[0]}


def test_verify_reports_the_first_break_only(client, add, tamper):
    ids = [add() for _ in range(5)]
    tamper("UPDATE audit_log SET event = 'x' WHERE id = :id", id=ids[3])
    tamper("UPDATE audit_log SET event = 'y' WHERE id = :id", id=ids[1])

    assert _verify(client)["broken_at_id"] == ids[1]


def _add_many(sessions, count: int) -> list[int]:
    with sessions.begin() as session:
        return [
            audit.record(
                session,
                actor="system",
                event="tick",
                entity="job",
                entity_id=str(n),
                payload={"n": n},
                at=T0 + timedelta(seconds=n),
            ).id
            for n in range(count)
        ]


def test_verify_walks_past_the_first_batch(client, sessions, tamper):
    ids = _add_many(sessions, 1200)  # more than one batch of 500
    assert _verify(client) == {
        "valid": True,
        "checked_entries": 1200,
        "broken_at_id": None,
    }

    tamper("UPDATE audit_log SET entity_id = 'x' WHERE id = :id", id=ids[900])

    body = _verify(client)

    assert body["valid"] is False
    assert body["broken_at_id"] == ids[900]


def test_verify_ignores_a_row_appended_while_it_walks(client, sessions, add):
    _add_many(sessions, 1200)
    appended: list[int] = []

    def append_once(conn, cursor, statement, parameters, context, executemany):
        # After the first batch has been read, another writer appends a (valid) row.
        if not appended and "ORDER BY audit_log.id" in statement:
            appended.append(add())

    engine = client.app.state.engine
    event.listen(engine, "after_cursor_execute", append_once)
    try:
        body = _verify(client)
    finally:
        event.remove(engine, "after_cursor_execute", append_once)

    assert appended, "the writer never ran: the test did not exercise the walk"
    assert body == {"valid": True, "checked_entries": 1200, "broken_at_id": None}
    assert _verify(client)["checked_entries"] == 1201  # the next walk includes it


def test_verify_writes_nothing(client, add, sessions):
    for _ in range(3):
        add()

    def snapshot():
        with sessions() as session:
            return session.execute(
                text("SELECT id, hash, prev_hash, payload FROM audit_log ORDER BY id")
            ).all()

    before = snapshot()
    _verify(client)

    assert snapshot() == before
