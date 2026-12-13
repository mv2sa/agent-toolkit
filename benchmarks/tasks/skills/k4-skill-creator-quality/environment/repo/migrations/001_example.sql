-- Sample SQL migration for testing
CREATE INDEX idx_orders_created_at ON orders (created_at);
ALTER TABLE orders ADD COLUMN notes TEXT NOT NULL DEFAULT '';
