"""Regras de estoque e persistência atômica, sem dependência de HTTP."""
import sqlite3
from datetime import datetime, timezone
from math import ceil

from .database import Database
from .errors import InventoryError
from .schemas import MovementCreate, ProductCreate, ProductUpdate

MAX_STOCK = 1_000_000_000
MOVEMENT_SELECT = """
SELECT m.*, p.sku, p.name AS product_name
FROM movements m JOIN products p ON p.id = m.product_id
"""


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def product_dict(row):
    product = dict(row)
    product["stock_status"] = (
        "zero" if product["stock"] == 0
        else "low" if product["stock"] <= product["min_stock"]
        else "ok"
    )
    return product


def get_product_row(connection, product_id):
    row = connection.execute(
        "SELECT * FROM products WHERE id = ?", (product_id,)
    ).fetchone()
    if row is None:
        raise InventoryError("product_not_found", "Produto não encontrado.", 404)
    return row


def page_info(total, page, page_size):
    pages = max(1, ceil(total / page_size))
    return {"total": total, "page": min(page, pages), "page_size": page_size, "pages": pages}


class InventoryService:
    def __init__(self, database: Database):
        self.database = database

    def create_product(self, data: ProductCreate):
        now = timestamp()
        try:
            with self.database.transaction(write=True) as connection:
                cursor = connection.execute(
                    """INSERT INTO products
                    (sku, name, unit_price_cents, min_stock, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                    (data.sku, data.name, data.unit_price_cents, data.min_stock, now, now),
                )
                return product_dict(get_product_row(connection, cursor.lastrowid))
        except sqlite3.IntegrityError as exc:
            if "products.sku" in str(exc):
                raise InventoryError("sku_exists", "Já existe um produto com este SKU.") from exc
            raise

    def get_product(self, product_id: int):
        with self.database.transaction() as connection:
            return product_dict(get_product_row(connection, product_id))

    def update_product(self, product_id: int, data: ProductUpdate):
        updates = data.model_dump(exclude_unset=True)
        # Only schema-approved metadata can be changed; stock and SKU are immutable here.
        allowed = {"name", "unit_price_cents", "min_stock"}
        if not updates or not set(updates).issubset(allowed):
            raise InventoryError("invalid_update", "Atualização inválida.", 422)
        with self.database.transaction(write=True) as connection:
            get_product_row(connection, product_id)
            assignments = ", ".join(f"{field} = ?" for field in updates)
            connection.execute(
                f"UPDATE products SET {assignments}, updated_at = ? WHERE id = ?",
                (*updates.values(), timestamp(), product_id),
            )
            return product_dict(get_product_row(connection, product_id))

    def list_products(self, *, q="", stock="all", page=1, page_size=12):
        clauses, parameters = [], []
        if q.strip():
            literal = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append("(sku LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\')")
            parameters.extend([f"%{literal}%", f"%{literal}%"])
        if stock == "low":
            clauses.append("stock <= min_stock")
        elif stock == "zero":
            clauses.append("stock = 0")
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        with self.database.transaction() as connection:
            total = connection.execute(
                f"SELECT COUNT(*) FROM products {where}", parameters
            ).fetchone()[0]
            paging = page_info(total, page, page_size)
            rows = connection.execute(
                f"SELECT * FROM products {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                (*parameters, page_size, (paging["page"] - 1) * page_size),
            ).fetchall()
            return {**paging, "items": [product_dict(row) for row in rows]}

    def move(self, data: MovementCreate):
        request_id = str(data.request_id)
        with self.database.transaction(write=True) as connection:
            existing = connection.execute(
                MOVEMENT_SELECT + " WHERE m.request_id = ?", (request_id,)
            ).fetchone()
            if existing:
                same_request = all(
                    existing[field] == getattr(data, field)
                    for field in ("product_id", "kind", "quantity", "note")
                )
                if not same_request:
                    raise InventoryError(
                        "idempotency_conflict",
                        "Este identificador já foi usado com outros dados.",
                    )
                return {"movement": dict(existing), "replayed": True}

            product = get_product_row(connection, data.product_id)
            delta = data.quantity if data.kind == "in" else -data.quantity
            new_balance = product["stock"] + delta
            if new_balance < 0:
                raise InventoryError(
                    "insufficient_stock",
                    f"Saldo insuficiente. Disponível: {product['stock']} unidade(s).",
                )
            if new_balance > MAX_STOCK:
                raise InventoryError("stock_limit", "A operação ultrapassa o limite de saldo.")
            now = timestamp()
            connection.execute(
                "UPDATE products SET stock = ?, updated_at = ? WHERE id = ?",
                (new_balance, now, data.product_id),
            )
            cursor = connection.execute(
                """INSERT INTO movements
                (request_id, product_id, kind, quantity, unit_price_cents, balance_after, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    request_id, data.product_id, data.kind, data.quantity,
                    product["unit_price_cents"], new_balance, data.note, now,
                ),
            )
            movement = connection.execute(
                MOVEMENT_SELECT + " WHERE m.id = ?", (cursor.lastrowid,)
            ).fetchone()
            return {"movement": dict(movement), "replayed": False}

    def list_movements(self, *, product_id=None, kind=None, page=1, page_size=8):
        clauses, parameters = [], []
        if product_id is not None:
            clauses.append("m.product_id = ?")
            parameters.append(product_id)
        if kind:
            clauses.append("m.kind = ?")
            parameters.append(kind)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.database.transaction() as connection:
            if product_id is not None:
                get_product_row(connection, product_id)
            total = connection.execute(
                "SELECT COUNT(*) FROM movements m" + where, parameters
            ).fetchone()[0]
            paging = page_info(total, page, page_size)
            rows = connection.execute(
                MOVEMENT_SELECT + where + " ORDER BY m.id DESC LIMIT ? OFFSET ?",
                (*parameters, page_size, (paging["page"] - 1) * page_size),
            ).fetchall()
            return {**paging, "items": [dict(row) for row in rows]}

    def summary(self):
        with self.database.transaction() as connection:
            # Python integers preserve precision beyond SQLite SUM/JavaScript Number.
            count, units, low, value = 0, 0, 0, 0
            for row in connection.execute("SELECT stock, min_stock, unit_price_cents FROM products"):
                count += 1
                units += row["stock"]
                low += row["stock"] <= row["min_stock"]
                value += row["stock"] * row["unit_price_cents"]
            movement_count = connection.execute("SELECT COUNT(*) FROM movements").fetchone()[0]
            return {
                "product_count": count,
                "total_units": units,
                "low_stock_count": low,
                "inventory_value_cents": str(value),
                "movement_count": movement_count,
            }
