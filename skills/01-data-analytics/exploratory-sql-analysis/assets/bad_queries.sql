-- Each statement hides at least one analysis pitfall. Run:
--   python scripts/sql_guard.py lint assets/bad_queries.sql --require-filter events=event_date

-- 1. Revenue per city: the address table has two rows for customer 3, so revenue is double counted.
--    The JOIN also has no ON clause, which makes it a cross join.
SELECT a.city, SUM(o.amount) AS revenue
FROM orders o
JOIN customer_addresses a
GROUP BY a.city;

-- 2. Customers who never ordered: orders.customer_id contains a NULL, so NOT IN returns nothing.
SELECT customer_id FROM customers
WHERE customer_id NOT IN (SELECT customer_id FROM orders);

-- 3. Orders without a customer: '= NULL' is never true.
SELECT COUNT(customer_id) AS orphan_orders FROM orders WHERE customer_id = NULL;

-- 4. Average item price: qty can be 0.
SELECT sku, SUM(price * qty) / SUM(qty) AS avg_price FROM order_items GROUP BY sku;

-- 5. "Top" orders without an order, plus SELECT * and a comma join.
SELECT * FROM orders, customers LIMIT 5;

-- 6. Scanning a large partitioned table with no date filter.
SELECT user_id, COUNT(*) AS n FROM events WHERE event_name = 'login' GROUP BY user_id;
