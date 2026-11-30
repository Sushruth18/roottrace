import pytest
from psycopg_pool import PoolTimeout

from shoplite.services.inventory import replenish_stock

RESERVE = {"sku": "ELE-001", "quantity": 2}


def database(*, updated, exists):
    def respond(sql, params):
        return updated if sql.startswith("UPDATE inventory") else exists

    return respond


def test_reserve_returns_the_unit_price(start):
    client, pool = start("inventory", database(updated=[(2499,)], exists=[]))
    response = client.post("/reserve", json=RESERVE)
    assert response.json() == {"sku": "ELE-001", "quantity": 2, "unit_price_cents": 2499}
    assert len(pool.statements) == 1


@pytest.mark.parametrize(
    ("exists", "status", "detail"),
    [([], 404, "unknown sku"), ([(1,)], 409, "insufficient stock")],
)
def test_rejections(start, exists, status, detail):
    client, _ = start("inventory", database(updated=[], exists=exists))
    response = client.post("/reserve", json=RESERVE)
    assert (response.status_code, response.json()) == (status, {"detail": detail})


def test_pool_timeout_is_503(start, errors):
    def exhausted(sql, params):
        raise PoolTimeout("couldn't get a connection after 1.00 sec")

    client, _ = start("inventory", exhausted)
    response = client.post("/reserve", json=RESERVE)
    assert response.status_code == 503
    assert response.json() == {"detail": "database connection pool exhausted"}
    (record,) = errors()
    assert (record.operation, record.timeout_ms, record.pool_max) == ("POST /reserve", 1000, 3)


async def test_replenish_tops_up_low_stock(start):
    _, pool = start("inventory", lambda sql, params: [(), ()])
    assert await replenish_stock(pool) == 2
    sql, params = pool.statements[-1]
    assert "WHERE stock < %s" in sql and params == (1000, 100)
