"""Catalog: product listing and lookup. Reads the products table."""

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel

from shoplite.telemetry import db_span

router = APIRouter()

PAGE_SIZE = 50
_SELECT = "SELECT sku, name, category, price_cents FROM products"


class Product(BaseModel):
    sku: str
    name: str
    category: str
    price_cents: int


class ProductList(BaseModel):
    products: list[Product]


def _product(row: tuple) -> Product:
    return Product(sku=row[0], name=row[1], category=row[2], price_cents=row[3])


@router.get("/products")
async def list_products(
    request: Request, category: str | None = Query(None, max_length=40)
) -> ProductList:
    if category:
        query = f"{_SELECT} WHERE category = %s ORDER BY sku LIMIT %s"
        params = (category, PAGE_SIZE)
    else:
        query = f"{_SELECT} ORDER BY sku LIMIT %s"
        params = (PAGE_SIZE,)
    async with request.app.state.db.connection() as conn:
        with db_span("SELECT", "products"):
            cursor = await conn.execute(query, params)
            rows = await cursor.fetchall()
    return ProductList(products=[_product(row) for row in rows])


@router.get("/products/{sku}")
async def get_product(request: Request, sku: str = Path(max_length=32)) -> Product:
    async with request.app.state.db.connection() as conn:
        with db_span("SELECT", "products"):
            cursor = await conn.execute(f"{_SELECT} WHERE sku = %s", (sku,))
            row = await cursor.fetchone()
    if row is None:
        raise HTTPException(404, "product not found")
    return _product(row)
