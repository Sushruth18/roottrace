import pytest

ROW = ("ELE-001", "Wireless Mouse", "electronics", 2499)
PRODUCT = {"sku": "ELE-001", "name": "Wireless Mouse", "category": "electronics",
           "price_cents": 2499}  # fmt: skip


def test_list_is_limited_and_filterable(start):
    client, pool = start("catalog", lambda sql, params: [ROW])
    assert client.get("/products").json() == {"products": [PRODUCT]}
    assert client.get("/products?category=electronics").status_code == 200
    (_, unfiltered), (sql, filtered) = pool.statements
    assert unfiltered == (50,)
    assert "WHERE category = %s" in sql and filtered == ("electronics", 50)
    assert client.get("/products?category=" + "x" * 41).status_code == 422


def test_single_product_and_404(start):
    client, _ = start("catalog", lambda sql, params: [ROW] if params == ("ELE-001",) else [])
    assert client.get("/products/ELE-001").json() == PRODUCT
    assert client.get("/products/NOPE").status_code == 404


@pytest.mark.parametrize("version", ["2.3.0", "2.3.1"])
def test_behaves_the_same_in_every_release(monkeypatch, start, version):
    monkeypatch.setenv("SERVICE_VERSION", version)
    client, pool = start("catalog", lambda sql, params: [ROW])
    assert client.app.state.settings.service_version == version
    assert client.get("/products").json() == {"products": [PRODUCT]}
    assert client.get("/products/ELE-001").json() == PRODUCT
    assert [sql for sql, _ in pool.statements][0].startswith("SELECT sku, name")
