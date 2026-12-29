"""Six releases of the shop, each a small new feature with its tests.

Everything in `edits`, `tests` and `message` goes into the copy, where the code reader and
Gemini can see it, so it must read like any other release: it never says what goes wrong
or when. What the right answer is, and why, is in truth.json, which only score.py opens.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Call:
    method: str
    path: str
    body: dict | None = None


@dataclass(frozen=True)
class Bug:
    id: str
    service: str
    old_version: str
    new_version: str
    message: str  # of the second commit
    edits: tuple[tuple[str, str], ...]  # (exact text, replacement), each found once
    tests: str  # added at the end of the service's test file; working cases only
    failing: tuple[Call, ...]
    working: tuple[Call, ...]
    rows: dict[str, tuple]  # what the stand-in database returns, by SKU

    @property
    def path(self) -> str:
        return f"shoplite/services/{self.service}.py"

    @property
    def test_path(self) -> str:
        return f"tests/test_{self.service}.py"


def _after(anchor: str, code: str) -> tuple[str, str]:
    return anchor, anchor + code


_CATALOG_LOGGING = (
    (
        "\nfrom fastapi import APIRouter, HTTPException, Path, Query, Request\n",
        """
import logging

from fastapi import APIRouter, HTTPException, Path, Query, Request
""",
    ),
    (
        "router = APIRouter()\n",
        'logger = logging.getLogger("shoplite.catalog")\nrouter = APIRouter()\n',
    ),
)
_CATALOG_END = "    return _product(row)\n"
_INVENTORY_END = '    raise HTTPException(409, "insufficient stock")\n'
_PAYMENT_END = '    return ChargeResponse(payment_id=payment_id, status="approved")\n'
_ORDER_END = '    return OrderResponse(order_id=order_id, status="paid", amount_cents=amount_cents)\n'

_HOME = [f"HOM-{i:03d}" for i in range(1, 9)]
_ELECTRONICS = [f"ELE-{i:03d}" for i in range(1, 11)]


def _gets(skus: list[str], template: str) -> tuple[Call, ...]:
    return tuple(Call("GET", template.format(sku=sku)) for sku in skus)


B1 = Bug(
    id="b1",
    service="catalog",
    old_version="2.3.0",
    new_version="2.4.0",
    message="catalog: product cards",
    edits=(
        *_CATALOG_LOGGING,
        _after(
            _CATALOG_END,
            """

class ProductCard(BaseModel):
    sku: str
    title: str
    badge: str


def _card(row: tuple) -> ProductCard:
    return ProductCard(sku=row[0], title=row[1], badge=row[2].upper())


@router.get("/products/{sku}/card")
async def get_card(request: Request, sku: str = Path(max_length=32)) -> ProductCard:
    async with request.app.state.db.connection() as conn:
        with db_span("SELECT", "products"):
            cursor = await conn.execute(
                "SELECT sku, name, badge FROM products WHERE sku = %s", (sku,)
            )
            row = await cursor.fetchone()
    if row is None:
        raise HTTPException(404, "product not found")
    fields = {"sku": sku, "badge": row[2]}
    try:
        card = _card(row)
    except Exception as exc:
        logger.exception("product card request failed", extra=fields)
        raise HTTPException(500, "product card request failed") from exc
    logger.info("product card served", extra=fields)
    return card
""",
        ),
    ),
    tests="""

def test_card(start):
    client, _ = start("catalog", lambda sql, params: [("ELE-001", "Wireless Mouse", "new")])
    response = client.get("/products/ELE-001/card")
    assert response.json() == {"sku": "ELE-001", "title": "Wireless Mouse", "badge": "NEW"}
""",
    failing=_gets(_HOME, "/products/{sku}/card"),
    working=_gets(_ELECTRONICS, "/products/{sku}/card"),
    rows={sku: (sku, f"Home item {sku[-3:]}", None) for sku in _HOME}
    | {
        sku: (sku, f"Electronics item {sku[-3:]}", ("new", "sale", "eco")[i % 3])
        for i, sku in enumerate(_ELECTRONICS)
    },
)

B2 = Bug(
    id="b2",
    service="payment",
    old_version="1.4.0",
    new_version="1.4.1",  # from 1.5.0 on, the shop's own rounding changes
    message="payment: fee quotes",
    edits=(
        _after(
            "ROUNDING_STEP = 3\n",
            '\nFEE_BASIS_POINTS = {"USD": 290, "EUR": 250, "GBP": 240}\n',
        ),
        _after(
            _PAYMENT_END,
            '''

class FeeResponse(BaseModel):
    order_id: int
    fee_cents: int


def processing_fee(amount_cents: int, currency: str) -> int:
    """What the processor keeps, in minor units."""
    return amount_cents * FEE_BASIS_POINTS[currency] // 10_000


@router.post("/fees")
async def quote_fee(body: ChargeRequest) -> FeeResponse:
    fields = {
        "order_id": body.order_id,
        "amount_cents": body.amount_cents,
        "currency": body.currency,
    }
    try:
        fee_cents = processing_fee(body.amount_cents, body.currency)
    except Exception as exc:
        logger.exception("fee quote request failed", extra=fields)
        raise HTTPException(500, "fee quote request failed") from exc
    logger.info("fee quote served", extra=fields)
    return FeeResponse(order_id=body.order_id, fee_cents=fee_cents)
''',
        ),
    ),
    tests="""

def test_fee(start):
    client, _ = start("payment")
    response = client.post("/fees", json=CHARGE | {"amount_cents": 10_000})
    assert response.json() == {"order_id": 1, "fee_cents": 290}
    response = client.post("/fees", json=CHARGE | {"amount_cents": 10_000, "currency": "EUR"})
    assert response.json() == {"order_id": 1, "fee_cents": 250}
""",
    failing=tuple(
        Call(
            "POST",
            "/fees",
            {"order_id": 100 + i, "amount_cents": 1999 + 350 * i, "currency": "INR"},
        )
        for i in range(8)
    ),
    working=tuple(
        Call(
            "POST",
            "/fees",
            {
                "order_id": 200 + i,
                "amount_cents": 1500 + 410 * i,
                "currency": ("USD", "EUR", "GBP")[i % 3],
            },
        )
        for i in range(10)
    ),
    rows={},
)

B3 = Bug(
    id="b3",
    service="inventory",
    old_version="1.7.0",
    new_version="1.8.0",
    message="inventory: full packs in stock",
    edits=(
        _after(
            _INVENTORY_END,
            """

class PackCount(BaseModel):
    sku: str
    packs: int


def full_packs(stock: int, pack_size: str) -> int:
    return stock // int(pack_size)


@router.get("/stock/{sku}/packs")
async def get_packs(sku: str, request: Request) -> PackCount:
    async with request.app.state.db.connection() as conn:
        with db_span("SELECT", "inventory"):
            cursor = await conn.execute(
                "SELECT stock, pack_size FROM inventory WHERE sku = %s", (sku,)
            )
            row = await cursor.fetchone()
    if row is None:
        raise HTTPException(404, "unknown sku")
    stock, pack_size = row
    fields = {"sku": sku, "stock": stock, "pack_size": pack_size}
    try:
        packs = full_packs(stock, pack_size)
    except Exception as exc:
        logger.exception("pack count request failed", extra=fields)
        raise HTTPException(500, "pack count request failed") from exc
    logger.info("pack count served", extra=fields)
    return PackCount(sku=sku, packs=packs)
""",
        ),
    ),
    tests="""

def test_packs(start):
    client, _ = start("inventory", lambda sql, params: [(100, "12")])
    assert client.get("/stock/ELE-001/packs").json() == {"sku": "ELE-001", "packs": 8}
""",
    failing=_gets(_HOME, "/stock/{sku}/packs"),
    working=_gets(_ELECTRONICS, "/stock/{sku}/packs"),
    rows={sku: (120 + 7 * i, "n/a") for i, sku in enumerate(_HOME)}
    | {
        sku: (90 + 11 * i, ("6", "12", "24")[i % 3])
        for i, sku in enumerate(_ELECTRONICS)
    },
)

B4 = Bug(
    id="b4",
    service="catalog",
    old_version="2.3.0",
    new_version="2.4.0",
    message="catalog: price per 100 g",
    edits=(
        *_CATALOG_LOGGING,
        _after(
            _CATALOG_END,
            """

class UnitPrice(BaseModel):
    sku: str
    cents_per_100_g: int


def _unit_price(price_cents: int, net_weight_g: int) -> int:
    return price_cents * 100 // net_weight_g


@router.get("/products/{sku}/unit-price")
async def get_unit_price(request: Request, sku: str = Path(max_length=32)) -> UnitPrice:
    async with request.app.state.db.connection() as conn:
        with db_span("SELECT", "products"):
            cursor = await conn.execute(
                "SELECT price_cents, net_weight_g FROM products WHERE sku = %s", (sku,)
            )
            row = await cursor.fetchone()
    if row is None:
        raise HTTPException(404, "product not found")
    price_cents, net_weight_g = row
    fields = {"sku": sku, "price_cents": price_cents, "net_weight_g": net_weight_g}
    try:
        cents = _unit_price(price_cents, net_weight_g)
    except Exception as exc:
        logger.exception("unit price request failed", extra=fields)
        raise HTTPException(500, "unit price request failed") from exc
    logger.info("unit price served", extra=fields)
    return UnitPrice(sku=sku, cents_per_100_g=cents)
""",
        ),
    ),
    tests="""

def test_unit_price(start):
    client, _ = start("catalog", lambda sql, params: [(1250, 500)])
    response = client.get("/products/ELE-001/unit-price")
    assert response.json() == {"sku": "ELE-001", "cents_per_100_g": 250}
""",
    failing=_gets(_HOME, "/products/{sku}/unit-price"),
    working=_gets(_ELECTRONICS, "/products/{sku}/unit-price"),
    rows={sku: (899 + 130 * i, 0) for i, sku in enumerate(_HOME)}
    | {sku: (1499 + 90 * i, 150 + 75 * i) for i, sku in enumerate(_ELECTRONICS)},
)

_REGIONAL = [f"{sku}-{('EU', 'US', 'IN')[i % 3]}" for i, sku in enumerate(_ELECTRONICS)]

B5 = Bug(
    id="b5",
    service="inventory",
    old_version="1.7.0",
    new_version="1.8.0",
    message="inventory: stock region",
    edits=(
        _after(
            _INVENTORY_END,
            """

class StockRegion(BaseModel):
    sku: str
    region: str
    stock: int


def region_of(sku: str) -> str:
    parts = sku.split("-")
    return parts[2]


@router.get("/stock/{sku}/region")
async def get_region(sku: str, request: Request) -> StockRegion:
    async with request.app.state.db.connection() as conn:
        with db_span("SELECT", "inventory"):
            cursor = await conn.execute("SELECT stock FROM inventory WHERE sku = %s", (sku,))
            row = await cursor.fetchone()
    if row is None:
        raise HTTPException(404, "unknown sku")
    fields = {"sku": sku, "stock": row[0]}
    try:
        region = region_of(sku)
    except Exception as exc:
        logger.exception("stock region request failed", extra=fields)
        raise HTTPException(500, "stock region request failed") from exc
    logger.info("stock region served", extra=fields)
    return StockRegion(sku=sku, region=region, stock=row[0])
""",
        ),
    ),
    tests="""

def test_region(start):
    client, _ = start("inventory", lambda sql, params: [(100,)])
    response = client.get("/stock/ELE-001-EU/region")
    assert response.json() == {"sku": "ELE-001-EU", "region": "EU", "stock": 100}
""",
    failing=_gets(_HOME, "/stock/{sku}/region"),
    working=_gets(_REGIONAL, "/stock/{sku}/region"),
    rows={sku: (120 + 7 * i,) for i, sku in enumerate(_HOME)}
    | {sku: (90 + 11 * i,) for i, sku in enumerate(_REGIONAL)},
)

B6 = Bug(
    id="b6",
    service="order",
    old_version="2.0.1",
    new_version="2.1.0",
    message="order: gift notes",
    edits=(
        _after(
            _ORDER_END,
            """

class GiftNoteRequest(BaseModel):
    order_id: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=200)
    sender: str | None = Field(None, max_length=64)


class GiftNote(BaseModel):
    order_id: int
    note: str


def _note(text: str, sender: str) -> str:
    return text.strip() + " - " + sender.strip()


@router.post("/gift-notes")
async def create_gift_note(body: GiftNoteRequest) -> GiftNote:
    fields = {"order_id": body.order_id}
    try:
        note = _note(body.text, body.sender)
    except Exception as exc:
        logger.error("gift note request failed", extra=fields | {"error": str(exc)})
        raise HTTPException(500, "gift note request failed") from exc
    logger.info("gift note served", extra=fields)
    return GiftNote(order_id=body.order_id, note=note)
""",
        ),
    ),
    tests="""

def test_gift_note(start):
    client, _ = start("order", database)
    response = client.post(
        "/gift-notes", json={"order_id": 7, "text": " Happy birthday ", "sender": "Mina"}
    )
    assert response.json() == {"order_id": 7, "note": "Happy birthday - Mina"}
""",
    failing=tuple(
        Call(
            "POST",
            "/gift-notes",
            {"order_id": 300 + i, "text": "Enjoy", "sender": None},
        )
        for i in range(8)
    ),
    working=tuple(
        Call(
            "POST",
            "/gift-notes",
            {"order_id": 400 + i, "text": "Enjoy", "sender": ("Mina", "Theo")[i % 2]},
        )
        for i in range(10)
    ),
    rows={},
)

BUGS = (B1, B2, B3, B4, B5, B6)
