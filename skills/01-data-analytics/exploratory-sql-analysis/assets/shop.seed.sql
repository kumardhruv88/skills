-- Small shop dataset for practising EDA in SQL. Load it without committing a binary database:
--   python scripts/sql_guard.py grain --seed assets/shop.seed.sql --table orders --key order_id
--   sqlite3 shop.db < assets/shop.seed.sql      (or: duckdb shop.duckdb < assets/shop.seed.sql)
-- Planted problems: one order loaded twice (order_id 1007), an order with no customer, a customer with
-- two addresses (joining orders to addresses fans out), a refund with a negative amount, a zero-quantity
-- line, and a test order dated 1900-01-01.

CREATE TABLE customers (
  customer_id INTEGER NOT NULL,
  signup_date TEXT NOT NULL,
  country     TEXT NOT NULL
);

CREATE TABLE customer_addresses (
  customer_id INTEGER NOT NULL,
  address_type TEXT NOT NULL,
  city        TEXT NOT NULL
);

CREATE TABLE orders (
  order_id    INTEGER NOT NULL,
  customer_id INTEGER,
  order_date  TEXT NOT NULL,
  status      TEXT NOT NULL,
  amount      NUMERIC NOT NULL
);

CREATE TABLE order_items (
  order_id INTEGER NOT NULL,
  sku      TEXT NOT NULL,
  qty      INTEGER NOT NULL,
  price    NUMERIC NOT NULL
);

INSERT INTO customers VALUES
  (1, '2026-01-04', 'DE'), (2, '2026-01-09', 'FR'), (3, '2026-02-11', 'DE'),
  (4, '2026-03-02', 'IN'), (5, '2026-03-15', 'US'), (6, '2026-04-20', 'US');

INSERT INTO customer_addresses VALUES
  (1, 'billing', 'Berlin'), (2, 'billing', 'Lyon'), (3, 'billing', 'Munich'),
  (3, 'shipping', 'Hamburg'), (4, 'billing', 'Pune'), (5, 'billing', 'Austin');

INSERT INTO orders VALUES
  (1001, 1, '2026-05-01', 'paid', 40.00),
  (1002, 2, '2026-05-01', 'paid', 15.50),
  (1003, 3, '2026-05-02', 'paid', 99.00),
  (1004, 3, '2026-05-03', 'paid', 20.00),
  (1005, 4, '2026-05-03', 'cancelled', 0.00),
  (1006, 5, '2026-05-04', 'paid', 60.00),
  (1007, 1, '2026-05-05', 'paid', 35.00),
  (1007, 1, '2026-05-05', 'paid', 35.00),
  (1008, NULL, '2026-05-05', 'paid', 12.00),
  (1009, 2, '2026-05-06', 'refunded', -15.50),
  (1010, 6, '2026-05-07', 'paid', 80.00),
  (1011, 4, '1900-01-01', 'paid', 1.00);

INSERT INTO order_items VALUES
  (1001, 'A-1', 2, 20.00), (1002, 'B-7', 1, 15.50), (1003, 'A-1', 1, 20.00),
  (1003, 'C-3', 1, 79.00), (1004, 'A-1', 1, 20.00), (1006, 'B-7', 2, 15.50),
  (1006, 'D-2', 1, 29.00), (1007, 'C-3', 0, 79.00), (1007, 'A-1', 1, 35.00),
  (1008, 'D-2', 1, 12.00), (1010, 'C-3', 1, 80.00), (1011, 'A-1', 1, 1.00);
