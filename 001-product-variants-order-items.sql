-- Stage 1, based on YuktiFlow PostgreSQL v3.1.
-- Run with psql -X -v ON_ERROR_STOP=1 -f <file>.
-- Deploy the item-aware backend before enabling multi-item confirmation.
BEGIN;
SET LOCAL lock_timeout = '5s';

-- Block legacy writes while copying product/order state.
LOCK TABLE products, product_versions, orders, work_allocations, material_reservations
  IN SHARE ROW EXCLUSIVE MODE;

CREATE TABLE product_attribute_sets (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL REFERENCES shgs(id),
  name text NOT NULL CHECK (btrim(name) <> ''),
  definitions jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(definitions) = 'object'),
  allowed_combinations jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(allowed_combinations) = 'array'),
  UNIQUE (id, shg_id),
  UNIQUE (shg_id, name)
);

CREATE TABLE product_variants (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL,
  product_id bigint NOT NULL,
  attribute_set_id bigint,
  variant_name text NOT NULL CHECK (btrim(variant_name) <> ''),
  sku text CHECK (btrim(sku) <> ''),
  attributes jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(attributes) = 'object'),
  is_active boolean NOT NULL DEFAULT true,
  is_default boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (product_id, shg_id) REFERENCES products(id, shg_id),
  FOREIGN KEY (attribute_set_id, shg_id) REFERENCES product_attribute_sets(id, shg_id),
  UNIQUE (id, product_id, shg_id)
);

CREATE UNIQUE INDEX uq_variant_default ON product_variants(product_id) WHERE is_default;
CREATE UNIQUE INDEX uq_variant_sku ON product_variants(shg_id, lower(btrim(sku)));
CREATE TRIGGER trg_product_variants_upd BEFORE UPDATE ON product_variants
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();

INSERT INTO product_variants (shg_id, product_id, variant_name, is_default)
SELECT shg_id, id, 'Default', true FROM products;

CREATE FUNCTION yuktiflow_create_default_variant() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO product_variants (shg_id, product_id, variant_name, is_default)
  VALUES (NEW.shg_id, NEW.id, 'Default', true);
  RETURN NEW;
END $$;

CREATE TRIGGER trg_products_default_variant AFTER INSERT ON products
  FOR EACH ROW EXECUTE FUNCTION yuktiflow_create_default_variant();

ALTER TABLE product_versions ADD COLUMN variant_id bigint;

-- Preserve published content and timestamps while adding its variant link.
ALTER TABLE product_versions DISABLE TRIGGER trg_pv_guard;
ALTER TABLE product_versions DISABLE TRIGGER trg_product_versions_upd;
UPDATE product_versions pv SET variant_id = v.id
FROM product_variants v WHERE v.product_id = pv.product_id AND v.is_default;
ALTER TABLE product_versions ENABLE TRIGGER trg_product_versions_upd;
ALTER TABLE product_versions ENABLE TRIGGER trg_pv_guard;

ALTER TABLE product_versions
  ALTER COLUMN variant_id SET NOT NULL,
  ADD CONSTRAINT fk_pv_variant FOREIGN KEY (variant_id, product_id, shg_id)
    REFERENCES product_variants(id, product_id, shg_id),
  ADD CONSTRAINT uq_pv_variant_version UNIQUE (variant_id, version_no),
  DROP CONSTRAINT product_versions_product_id_version_no_key;

CREATE FUNCTION yuktiflow_assign_default_variant() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.variant_id IS NULL THEN
    SELECT id INTO NEW.variant_id FROM product_variants
    WHERE product_id = NEW.product_id AND shg_id = NEW.shg_id AND is_default;
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_pv_default_variant BEFORE INSERT ON product_versions
  FOR EACH ROW EXECUTE FUNCTION yuktiflow_assign_default_variant();

CREATE TABLE order_items (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL,
  order_id bigint NOT NULL,
  product_version_id bigint NOT NULL,
  quantity numeric(14,3) NOT NULL CHECK (quantity > 0),
  offered_unit_price numeric(12,2) NOT NULL CHECK (offered_unit_price >= 0),
  customisation_details jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(customisation_details) = 'object'),
  cost_snapshot jsonb CHECK (jsonb_typeof(cost_snapshot) = 'object' AND cost_snapshot ? 'schema_version'),
  price_override_reason text,
  is_legacy_line boolean NOT NULL DEFAULT false,
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id),
  FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id),
  UNIQUE (id, order_id, shg_id)
);

CREATE INDEX ix_order_items_order ON order_items(order_id);
CREATE UNIQUE INDEX uq_order_items_legacy ON order_items(order_id) WHERE is_legacy_line;

INSERT INTO order_items
  (shg_id, order_id, product_version_id, quantity, offered_unit_price, cost_snapshot, price_override_reason, is_legacy_line)
SELECT shg_id, id, product_version_id, quantity, offered_unit_price, cost_snapshot, price_override_reason, true
FROM orders;

CREATE FUNCTION yuktiflow_sync_legacy_line() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO order_items
    (shg_id, order_id, product_version_id, quantity, offered_unit_price, cost_snapshot, price_override_reason, is_legacy_line)
  VALUES (NEW.shg_id, NEW.id, NEW.product_version_id, NEW.quantity, NEW.offered_unit_price,
          NEW.cost_snapshot, NEW.price_override_reason, true)
  ON CONFLICT (order_id) WHERE is_legacy_line DO UPDATE SET
    product_version_id = EXCLUDED.product_version_id,
    quantity = EXCLUDED.quantity,
    offered_unit_price = EXCLUDED.offered_unit_price,
    cost_snapshot = EXCLUDED.cost_snapshot,
    price_override_reason = EXCLUDED.price_override_reason;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_orders_legacy_line
  AFTER INSERT OR UPDATE OF product_version_id, quantity, offered_unit_price, cost_snapshot, price_override_reason
  ON orders FOR EACH ROW EXECUTE FUNCTION yuktiflow_sync_legacy_line();

ALTER TABLE work_allocations ADD COLUMN order_item_id bigint;
ALTER TABLE material_reservations ADD COLUMN order_item_id bigint;

ALTER TABLE work_allocations DISABLE TRIGGER trg_alloc_checks;
ALTER TABLE work_allocations DISABLE TRIGGER trg_work_allocations_upd;
UPDATE work_allocations w SET order_item_id = i.id
FROM order_items i WHERE i.order_id = w.order_id AND i.is_legacy_line;
ALTER TABLE work_allocations ENABLE TRIGGER trg_work_allocations_upd;
ALTER TABLE work_allocations ENABLE TRIGGER trg_alloc_checks;

ALTER TABLE material_reservations DISABLE TRIGGER trg_res_guard;
ALTER TABLE material_reservations DISABLE TRIGGER trg_material_reservations_upd;
UPDATE material_reservations r SET order_item_id = i.id
FROM order_items i WHERE i.order_id = r.order_id AND i.is_legacy_line;
ALTER TABLE material_reservations ENABLE TRIGGER trg_material_reservations_upd;
ALTER TABLE material_reservations ENABLE TRIGGER trg_res_guard;

ALTER TABLE work_allocations ADD CONSTRAINT fk_allocation_order_item
  FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES order_items(id, order_id, shg_id);
ALTER TABLE material_reservations ADD CONSTRAINT fk_reservation_order_item
  FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES order_items(id, order_id, shg_id);
CREATE INDEX ix_allocation_order_item ON work_allocations(order_item_id);
CREATE INDEX ix_reservation_order_item ON material_reservations(order_item_id);

CREATE FUNCTION yuktiflow_assign_legacy_item() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.order_item_id IS NULL THEN
    SELECT id INTO NEW.order_item_id FROM order_items
    WHERE order_id = NEW.order_id AND shg_id = NEW.shg_id AND is_legacy_line;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM order_items WHERE id = NEW.order_item_id AND is_legacy_line) THEN
    RAISE EXCEPTION 'Additional order items cannot be allocated or reserved before backend cutover';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_wa_legacy_item BEFORE INSERT OR UPDATE OF order_item_id, order_id ON work_allocations
  FOR EACH ROW EXECUTE FUNCTION yuktiflow_assign_legacy_item();
CREATE TRIGGER trg_res_legacy_item BEFORE INSERT OR UPDATE OF order_item_id, order_id ON material_reservations
  FOR EACH ROW EXECUTE FUNCTION yuktiflow_assign_legacy_item();
ALTER TABLE work_allocations ALTER COLUMN order_item_id SET NOT NULL;
ALTER TABLE material_reservations ALTER COLUMN order_item_id SET NOT NULL;

CREATE FUNCTION yuktiflow_draft_additional_items() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent orders%ROWTYPE;
BEGIN
  IF TG_OP = 'UPDATE' AND (OLD.order_id, OLD.shg_id, OLD.is_legacy_line)
     IS DISTINCT FROM (NEW.order_id, NEW.shg_id, NEW.is_legacy_line) THEN
    RAISE EXCEPTION 'An item cannot change its order or legacy designation';
  END IF;
  SELECT * INTO parent FROM orders WHERE id = NEW.order_id AND shg_id = NEW.shg_id FOR UPDATE;
  IF NOT NEW.is_legacy_line AND (parent.status <> 'draft' OR parent.settled_at IS NOT NULL) THEN
    RAISE EXCEPTION 'Additional items are draft-only before backend cutover';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM product_versions WHERE id = NEW.product_version_id AND status = 'published') THEN
    RAISE EXCEPTION 'Order items require a published manufacturing version';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_order_items_draft_guard BEFORE INSERT OR UPDATE ON order_items
  FOR EACH ROW EXECUTE FUNCTION yuktiflow_draft_additional_items();

CREATE FUNCTION yuktiflow_require_legacy_order() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.status <> 'draft' AND EXISTS (
    SELECT 1 FROM order_items WHERE order_id = NEW.id AND NOT is_legacy_line
  ) THEN
    RAISE EXCEPTION 'Multi-item orders must stay in draft before backend cutover';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_orders_require_legacy BEFORE UPDATE OF status ON orders
  FOR EACH ROW EXECUTE FUNCTION yuktiflow_require_legacy_order();

CREATE VIEW v_order_item_accepted AS
SELECT i.id AS order_item_id, i.order_id, i.shg_id, COALESCE(SUM(p.accepted_qty), 0) AS accepted_qty
FROM order_items i
LEFT JOIN work_allocations w ON w.order_item_id = i.id
LEFT JOIN product_tasks t ON t.id = w.task_id AND t.is_final
LEFT JOIN production_events p ON p.allocation_id = w.id AND t.id IS NOT NULL AND p.voided_at IS NULL
GROUP BY i.id, i.order_id, i.shg_id;

COMMIT;
