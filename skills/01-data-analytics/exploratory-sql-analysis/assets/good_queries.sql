-- The same questions as bad_queries.sql, written defensively. Lints clean:
--   python scripts/sql_guard.py lint assets/good_queries.sql --require-filter events=event_date

-- 1. Revenue per billing city: pick one address per customer before joining.
SELECT a.city, SUM(o.amount) AS revenue
FROM orders AS o
JOIN customer_addresses AS a
  ON a.customer_id = o.customer_id AND a.address_type = 'billing'
GROUP BY a.city
ORDER BY revenue DESC;

-- 2. Customers who never ordered: NOT EXISTS is NULL-safe.
SELECT c.customer_id
FROM customers AS c
WHERE NOT EXISTS (SELECT 1 FROM orders AS o WHERE o.customer_id = c.customer_id);

-- 3. Orders without a customer.
SELECT COUNT(*) AS orphan_orders FROM orders WHERE customer_id IS NULL;

-- 4. Average item price, guarded against qty = 0.
SELECT sku, SUM(price * qty) / NULLIF(SUM(qty), 0) AS avg_price FROM order_items GROUP BY sku;

-- 5. Five largest orders, named columns, explicit join.
SELECT o.order_id, o.amount, c.country
FROM orders AS o
JOIN customers AS c ON c.customer_id = o.customer_id
ORDER BY o.amount DESC
LIMIT 5;

-- 6. Partitioned table read for one week only.
SELECT user_id, COUNT(*) AS n
FROM events
WHERE event_date >= '2026-12-01' AND event_date < '2026-12-08' AND event_name = 'login'
GROUP BY user_id;
