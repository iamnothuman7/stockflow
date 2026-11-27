import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest

from app.database import Database
from app.errors import InventoryError
from app.schemas import MovementCreate, ProductCreate
from app.seed import seed
from app.service import InventoryService, MAX_STOCK


def product(client, **changes):
    body = {"sku": "KIT-01", "name": "Kit fictício", "unit_price_cents": 1299, "min_stock": 3}
    body.update(changes)
    response = client.post("/api/products", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def movement(product_id, kind="in", quantity=10, **changes):
    body = {
        "request_id": str(uuid4()), "product_id": product_id,
        "kind": kind, "quantity": quantity, "note": "Teste fictício.",
    }
    body.update(changes)
    return body


def test_sku_is_normalized_and_unique(client):
    item = product(client, sku="  kit-01  ")
    assert item["sku"] == "KIT-01"
    assert item["stock"] == 0
    duplicate = client.post("/api/products", json={
        "sku": "kit-01", "name": "Outro nome", "unit_price_cents": 100,
    })
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "sku_exists"
    assert client.get("/api/summary").json()["product_count"] == 1


def test_integer_cents_reject_floats_booleans_strings_and_out_of_range_values(client):
    for invalid in (12.99, True, "1299", -1, 100_000_001, None):
        response = client.post("/api/products", json={
            "sku": "BAD-01", "name": "Preço inválido", "unit_price_cents": invalid,
        })
        assert response.status_code == 422
    assert client.get("/api/summary").json()["product_count"] == 0


def test_server_rejects_invalid_names_skus_and_thresholds(client):
    for changes in (
        {"sku": "x"}, {"sku": "A B"}, {"sku": "A" * 33},
        {"name": " "}, {"name": "x" * 101},
        {"min_stock": -1}, {"min_stock": True}, {"min_stock": 1_000_001},
    ):
        data = {"sku": "VALID", "name": "Produto válido", "unit_price_cents": 0, **changes}
        assert client.post("/api/products", json=data).status_code == 422
    assert client.get("/api/summary").json()["product_count"] == 0


def test_stock_cannot_be_set_or_edited_directly_and_sku_is_immutable(client):
    response = client.post("/api/products", json={
        "sku": "BAD", "name": "Produto", "unit_price_cents": 100, "stock": 50,
    })
    assert response.status_code == 422
    item = product(client)
    for body in ({"stock": 50}, {"sku": "NEW"}, {}, {"name": None}):
        assert client.patch(f"/api/products/{item['id']}", json=body).status_code == 422
    assert client.get(f"/api/products/{item['id']}").json() == item


def test_entry_exit_and_ledger_balances(client):
    item = product(client)
    incoming = client.post("/api/movements", json=movement(item["id"], quantity=10))
    outgoing = client.post("/api/movements", json=movement(item["id"], "out", 3))
    assert incoming.status_code == outgoing.status_code == 201
    assert incoming.json()["movement"]["balance_after"] == 10
    assert outgoing.json()["movement"]["balance_after"] == 7
    assert client.get(f"/api/products/{item['id']}").json()["stock"] == 7
    history = client.get("/api/movements").json()
    assert history["total"] == 2
    signed_total = sum(x["quantity"] * (1 if x["kind"] == "in" else -1) for x in history["items"])
    assert signed_total == 7
    assert all(x["unit_price_cents"] == 1299 for x in history["items"])


def test_insufficient_stock_changes_neither_balance_nor_ledger(client):
    item = product(client)
    client.post("/api/movements", json=movement(item["id"], quantity=4))
    rejected = client.post("/api/movements", json=movement(item["id"], "out", 5))
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "insufficient_stock"
    assert client.get(f"/api/products/{item['id']}").json()["stock"] == 4
    assert client.get("/api/movements").json()["total"] == 1


def test_invalid_movements_are_not_recorded(client):
    item = product(client)
    for changes in (
        {"quantity": 0}, {"quantity": -1}, {"quantity": 1.5},
        {"quantity": True}, {"quantity": 1_000_001},
        {"kind": "adjustment"}, {"request_id": "invalid"},
        {"note": "x" * 501}, {"product_id": True}, {"extra": 1},
    ):
        response = client.post("/api/movements", json={**movement(item["id"]), **changes})
        assert response.status_code == 422
    assert client.get("/api/movements").json()["total"] == 0
    assert client.get(f"/api/products/{item['id']}").json()["stock"] == 0


def test_missing_product_returns_404(client):
    assert client.get("/api/products/999").status_code == 404
    assert client.patch("/api/products/999", json={"name": "Novo nome"}).status_code == 404
    assert client.post("/api/movements", json=movement(999)).status_code == 404
    assert client.get("/api/movements?product_id=999").status_code == 404


def test_oversized_product_ids_return_422_instead_of_sqlite_overflow(client):
    huge_id = 2**63
    assert client.get(f"/api/products/{huge_id}").status_code == 422
    assert client.patch(f"/api/products/{huge_id}", json={"name": "Produto"}).status_code == 422
    assert client.get("/api/movements", params={"product_id": huge_id}).status_code == 422
    assert client.post("/api/movements", json=movement(huge_id)).status_code == 422


def test_repeated_request_is_idempotent_and_changed_payload_conflicts(client):
    item = product(client)
    body = movement(item["id"], quantity=5)
    first = client.post("/api/movements", json=body)
    repeated = client.post("/api/movements", json=body)
    assert first.status_code == 201
    assert repeated.status_code == 200
    assert repeated.json()["replayed"] is True
    assert first.json()["movement"] == repeated.json()["movement"]
    for changed in ({"quantity": 6}, {"note": "Outro contexto"}, {"kind": "out"}):
        conflict = client.post("/api/movements", json={**body, **changed})
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "idempotency_conflict"
    assert client.get(f"/api/products/{item['id']}").json()["stock"] == 5
    assert client.get("/api/movements").json()["total"] == 1


def test_price_updates_preserve_history_and_original_replay_result(client):
    item = product(client)
    body = movement(item["id"], quantity=2)
    original = client.post("/api/movements", json=body).json()["movement"]
    updated = client.patch(f"/api/products/{item['id']}", json={
        "name": "Kit revisado", "unit_price_cents": 2500, "min_stock": 5,
    })
    assert updated.status_code == 200
    assert updated.json()["stock"] == 2
    second = client.post("/api/movements", json=movement(item["id"], quantity=1)).json()["movement"]
    assert second["unit_price_cents"] == 2500
    replay = client.post("/api/movements", json=body).json()["movement"]
    assert replay["unit_price_cents"] == original["unit_price_cents"] == 1299
    assert replay["balance_after"] == original["balance_after"] == 2
    assert client.get(f"/api/products/{item['id']}").json()["stock"] == 3
    assert client.get("/api/summary").json()["inventory_value_cents"] == "7500"


def test_search_is_parameterized_and_wildcards_are_literal(client):
    first = product(client, sku="PCT-01", name="Kit 100% fictício")
    product(client, sku="OTHER-01", name="Outro produto")
    assert client.get("/api/products", params={"q": "%"}).json()["items"][0]["id"] == first["id"]
    assert client.get("/api/products", params={"q": "%"}).json()["total"] == 1
    assert client.get("/api/products", params={"q": "%' OR 1=1 --"}).json()["total"] == 0
    assert client.get("/api/products", params={"q": "pct-01"}).json()["total"] == 1


def test_low_zero_filters_pagination_and_summary(client):
    empty = product(client)
    low = product(client, sku="LOW", min_stock=2)
    good = product(client, sku="GOOD", min_stock=2)
    client.post("/api/movements", json=movement(low["id"], quantity=1))
    client.post("/api/movements", json=movement(good["id"], quantity=8))
    assert client.get("/api/products?stock=zero").json()["total"] == 1
    assert client.get("/api/products?stock=low").json()["total"] == 2
    first_page = client.get("/api/products?page_size=2").json()
    second_page = client.get("/api/products?page_size=2&page=2").json()
    assert first_page["pages"] == 2 and len(first_page["items"]) == 2
    assert len(second_page["items"]) == 1 and second_page["items"][0]["id"] == empty["id"]
    assert client.get("/api/products?page_size=2&page=99").json()["page"] == 2
    summary = client.get("/api/summary").json()
    assert summary["total_units"] == 9
    assert summary["low_stock_count"] == 2
    assert summary["inventory_value_cents"] == str(9 * 1299)


def test_movement_filters_and_pagination(client):
    one = product(client)
    two = product(client, sku="SECOND")
    client.post("/api/movements", json=movement(one["id"], quantity=10))
    client.post("/api/movements", json=movement(one["id"], "out", 2))
    client.post("/api/movements", json=movement(two["id"], quantity=3))
    result = client.get("/api/movements", params={"product_id": one["id"], "kind": "out"}).json()
    assert result["total"] == 1 and result["items"][0]["balance_after"] == 8
    assert client.get("/api/movements?page_size=2&page=2").json()["total"] == 3


def test_invalid_filters_and_pagination_are_rejected(client):
    for query in ("stock=unknown", "page=0", "page_size=101", "q=" + "a" * 81):
        assert client.get("/api/products?" + query).status_code == 422
    for query in ("kind=unknown", "product_id=-1", "page_size=0"):
        assert client.get("/api/movements?" + query).status_code == 422


def test_aggregate_cents_remain_exact_beyond_javascript_safe_integer(inventory, client):
    for index in range(91):
        item = inventory.create_product(ProductCreate(
            sku=f"BIG-{index}", name="Precisão numérica fictícia", unit_price_cents=100_000_000
        ))
        inventory.move(MovementCreate(
            request_id=uuid4(), product_id=item["id"], kind="in", quantity=1_000_000
        ))
    value = client.get("/api/summary").json()["inventory_value_cents"]
    assert value == "9100000000000000"
    assert isinstance(value, str) and int(value) > 2**53 - 1


def test_two_simultaneous_withdrawals_do_not_overdraw(database, inventory):
    item = inventory.create_product(ProductCreate(sku="RACE", name="Concorrência", unit_price_cents=100))
    inventory.move(MovementCreate(request_id=uuid4(), product_id=item["id"], kind="in", quantity=5))
    barrier = Barrier(2)

    def withdraw():
        independent_service = InventoryService(Database(database.path))
        barrier.wait(timeout=3)
        try:
            independent_service.move(MovementCreate(
                request_id=uuid4(), product_id=item["id"], kind="out", quantity=4
            ))
            return "accepted"
        except InventoryError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: withdraw(), range(2)))
    assert sorted(results) == ["accepted", "insufficient_stock"]
    assert inventory.get_product(item["id"])["stock"] == 1
    assert inventory.list_movements()["total"] == 2


def test_two_simultaneous_identical_requests_write_once(database, inventory):
    item = inventory.create_product(ProductCreate(sku="IDEMP", name="Reenvio simultâneo", unit_price_cents=100))
    request = MovementCreate(request_id=uuid4(), product_id=item["id"], kind="in", quantity=7)
    barrier = Barrier(2)

    def submit():
        independent_service = InventoryService(Database(database.path))
        barrier.wait(timeout=3)
        return independent_service.move(request)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: submit(), range(2)))
    assert sorted(result["replayed"] for result in results) == [False, True]
    assert results[0]["movement"]["id"] == results[1]["movement"]["id"]
    assert inventory.get_product(item["id"])["stock"] == 7
    assert inventory.list_movements()["total"] == 1


def test_failure_recording_ledger_rolls_back_stock(database, inventory):
    item = inventory.create_product(ProductCreate(sku="ROLL", name="Rollback", unit_price_cents=100))
    with database.transaction(write=True) as connection:
        connection.execute("""
            CREATE TRIGGER reject_test_movement BEFORE INSERT ON movements
            BEGIN SELECT RAISE(ABORT, 'forced test failure'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="forced test failure"):
        inventory.move(MovementCreate(request_id=uuid4(), product_id=item["id"], kind="in", quantity=5))
    assert inventory.get_product(item["id"])["stock"] == 0
    assert inventory.list_movements()["total"] == 0


def test_database_constraint_rejects_negative_balance(database, inventory):
    item = inventory.create_product(ProductCreate(sku="CHECK", name="Restrição", unit_price_cents=100))
    with pytest.raises(sqlite3.IntegrityError):
        with database.transaction(write=True) as connection:
            connection.execute("UPDATE products SET stock = -1 WHERE id = ?", (item["id"],))
    assert inventory.get_product(item["id"])["stock"] == 0


def test_stock_upper_bound_rejects_additional_entry(database, inventory):
    item = inventory.create_product(ProductCreate(sku="LIMIT", name="Limite", unit_price_cents=100))
    # Isolated boundary fixture; no claim that this bypasses the normal movement API.
    with database.transaction(write=True) as connection:
        connection.execute("UPDATE products SET stock = ? WHERE id = ?", (MAX_STOCK, item["id"]))
    with pytest.raises(InventoryError, match="limite de saldo"):
        inventory.move(MovementCreate(request_id=uuid4(), product_id=item["id"], kind="in", quantity=1))
    assert inventory.get_product(item["id"])["stock"] == MAX_STOCK
    assert inventory.list_movements()["total"] == 0


def test_busy_database_returns_retryable_error_without_changes(database, client):
    item = product(client)
    client.app.state.database.timeout = .02
    lock = database.connect()
    lock.execute("BEGIN IMMEDIATE")
    try:
        response = client.post("/api/movements", json=movement(item["id"]))
    finally:
        lock.rollback()
        lock.close()
    assert response.status_code == 503
    assert response.headers["retry-after"] == "1"
    assert response.json()["error"]["code"] == "database_busy"
    assert client.get(f"/api/products/{item['id']}").json()["stock"] == 0
    assert client.get("/api/movements").json()["total"] == 0


def test_demo_seed_only_populates_an_empty_database(database, inventory):
    assert seed(database.path) == 6
    before = inventory.summary()
    assert before["product_count"] == 6 and before["movement_count"] == 12
    assert seed(database.path) == 0
    assert inventory.summary() == before


def test_cross_origin_and_non_json_writes_are_rejected(client):
    body = {"sku": "SAFE", "name": "Produto", "unit_price_cents": 100}
    assert client.post("/api/products", json=body, headers={"Origin": "https://example.invalid"}).status_code == 403
    assert client.post("/api/products", json=body, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post("/api/products", data=body).status_code == 415
    assert client.post("/api/products", json=body, headers={"Origin": "http://localhost"}).status_code == 201


def test_untrusted_host_and_security_headers(client):
    assert client.get("/api/health", headers={"Host": "example.invalid"}).status_code == 400
    response = client.get("/api/health")
    assert response.json()["status"] == "ok"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "no-store" in response.headers["cache-control"]
    assert "'unsafe-inline'" not in response.headers["content-security-policy"]


def test_api_contract_documents_operations_and_aggregate_precision(client):
    document = client.get("/api/openapi.json").json()
    assert document["info"]["title"] == "StockFlow API"
    assert "/api/products/{product_id}" in document["paths"]
    assert "post" in document["paths"]["/api/movements"]
    assert document["components"]["schemas"]["Summary"]["properties"]["inventory_value_cents"]["type"] == "string"
    assert document["components"]["schemas"]["ProductCreate"]["additionalProperties"] is False
    assert "200" in document["paths"]["/api/movements"]["post"]["responses"]
