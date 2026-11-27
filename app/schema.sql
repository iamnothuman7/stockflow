CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL COLLATE NOCASE UNIQUE,
    name TEXT NOT NULL,
    unit_price_cents INTEGER NOT NULL,
    min_stock INTEGER NOT NULL DEFAULT 0,
    stock INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (length(sku) BETWEEN 2 AND 32),
    CHECK (sku NOT GLOB '*[^A-Z0-9._-]*'),
    CHECK (substr(sku, 1, 1) GLOB '[A-Z0-9]'),
    CHECK (length(trim(name)) BETWEEN 2 AND 100),
    CHECK (unit_price_cents BETWEEN 0 AND 100000000),
    CHECK (min_stock BETWEEN 0 AND 1000000),
    CHECK (stock BETWEEN 0 AND 1000000000)
) STRICT;

CREATE TABLE IF NOT EXISTS movements (
    id INTEGER PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
    kind TEXT NOT NULL CHECK (kind IN ('in', 'out')),
    quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 1000000),
    unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents BETWEEN 0 AND 100000000),
    balance_after INTEGER NOT NULL CHECK (balance_after BETWEEN 0 AND 1000000000),
    note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 500),
    created_at TEXT NOT NULL
) STRICT;

CREATE INDEX IF NOT EXISTS movements_product_id_desc ON movements(product_id, id DESC);
CREATE INDEX IF NOT EXISTS movements_kind_id_desc ON movements(kind, id DESC);
CREATE INDEX IF NOT EXISTS products_name ON products(name COLLATE NOCASE);
