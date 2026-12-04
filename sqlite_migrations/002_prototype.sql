PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;

ALTER TABLE members ADD COLUMN work_mode TEXT
  CHECK (work_mode IN ('home','centre','hybrid'));
ALTER TABLE work_allocations ADD COLUMN handover_due_at TEXT
  CHECK (handover_due_at IS NULL OR unixepoch(handover_due_at) >= unixepoch(ends_at));

CREATE TABLE product_attribute_sets (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id),
  name TEXT NOT NULL,
  definitions TEXT NOT NULL CHECK (json_valid(definitions) AND json_type(definitions)='object'),
  UNIQUE(shg_id,name), UNIQUE(id,shg_id)
);
CREATE TABLE product_variants (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL,
  product_id INTEGER NOT NULL,
  attribute_set_id INTEGER,
  name TEXT NOT NULL,
  sku TEXT COLLATE NOCASE CHECK (sku IS NULL OR length(trim(sku))>0),
  attributes TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(attributes) AND json_type(attributes)='object'),
  is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0,1)),
  FOREIGN KEY(product_id,shg_id) REFERENCES products(id,shg_id),
  FOREIGN KEY(attribute_set_id,shg_id) REFERENCES product_attribute_sets(id,shg_id),
  UNIQUE(shg_id,sku), UNIQUE(id,product_id,shg_id)
);
CREATE UNIQUE INDEX one_default_variant ON product_variants(product_id) WHERE is_default=1;
INSERT INTO product_variants(shg_id,product_id,name,is_default)
SELECT shg_id,id,'Default',1 FROM products;
CREATE TRIGGER product_default_variant AFTER INSERT ON products BEGIN
  INSERT INTO product_variants(shg_id,product_id,name,is_default) VALUES(NEW.shg_id,NEW.id,'Default',1);
END;

ALTER TABLE product_versions ADD COLUMN variant_id INTEGER REFERENCES product_variants(id);
UPDATE product_versions SET variant_id=(
  SELECT id FROM product_variants v WHERE v.product_id=product_versions.product_id AND v.is_default=1
);
CREATE TRIGGER product_version_variant_insert BEFORE INSERT ON product_versions
WHEN NEW.variant_id IS NOT NULL AND NOT EXISTS(
  SELECT 1 FROM product_variants WHERE id=NEW.variant_id AND product_id=NEW.product_id AND shg_id=NEW.shg_id
) BEGIN SELECT RAISE(ABORT,'variant_tenant_mismatch'); END;
CREATE TRIGGER product_version_variant_update BEFORE UPDATE ON product_versions
WHEN (OLD.status='published' AND NEW.variant_id IS NOT OLD.variant_id)
 OR (NEW.variant_id IS NOT NULL AND NOT EXISTS(
  SELECT 1 FROM product_variants WHERE id=NEW.variant_id AND product_id=NEW.product_id AND shg_id=NEW.shg_id
)) BEGIN SELECT RAISE(ABORT,'variant_version_conflict'); END;
CREATE VIEW v_product_version_variant AS
SELECT pv.id AS product_version_id, COALESCE(pv.variant_id,v.id) AS variant_id
FROM product_versions pv LEFT JOIN product_variants v ON v.product_id=pv.product_id AND v.is_default=1;

CREATE TABLE order_items (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL,
  order_id INTEGER NOT NULL,
  product_version_id INTEGER NOT NULL,
  quantity NUMERIC NOT NULL CHECK (typeof(quantity) IN ('real','integer') AND quantity>0),
  offered_unit_price NUMERIC NOT NULL CHECK (typeof(offered_unit_price) IN ('real','integer') AND offered_unit_price>=0),
  customisation_details TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(customisation_details) AND json_type(customisation_details)='object'),
  is_legacy INTEGER NOT NULL DEFAULT 0 CHECK(is_legacy IN(0,1)),
  FOREIGN KEY(order_id,shg_id) REFERENCES orders(id,shg_id),
  FOREIGN KEY(product_version_id,shg_id) REFERENCES product_versions(id,shg_id)
);
CREATE UNIQUE INDEX one_legacy_line ON order_items(order_id) WHERE is_legacy=1;
INSERT INTO order_items(shg_id,order_id,product_version_id,quantity,offered_unit_price,is_legacy)
SELECT shg_id,id,product_version_id,quantity,offered_unit_price,1 FROM orders;
CREATE TRIGGER order_primary_line AFTER INSERT ON orders BEGIN
  INSERT INTO order_items(shg_id,order_id,product_version_id,quantity,offered_unit_price,is_legacy)
  VALUES(NEW.shg_id,NEW.id,NEW.product_version_id,NEW.quantity,NEW.offered_unit_price,1);
END;
CREATE TRIGGER order_primary_line_update AFTER UPDATE OF quantity,offered_unit_price,product_version_id ON orders BEGIN
  UPDATE order_items SET quantity=NEW.quantity,offered_unit_price=NEW.offered_unit_price,
    product_version_id=NEW.product_version_id WHERE order_id=NEW.id AND is_legacy=1;
END;
CREATE TRIGGER extra_items_draft BEFORE INSERT ON order_items
WHEN NEW.is_legacy=0 AND NOT EXISTS(SELECT 1 FROM orders WHERE id=NEW.order_id AND status='draft')
BEGIN SELECT RAISE(ABORT,'additional_items_require_draft'); END;
CREATE TRIGGER extra_items_confirmation BEFORE UPDATE OF status ON orders
WHEN NEW.status NOT IN ('draft','cancelled') AND EXISTS(SELECT 1 FROM order_items WHERE order_id=NEW.id AND is_legacy=0)
BEGIN SELECT RAISE(ABORT,'multi_item_confirmation_pending'); END;

CREATE TABLE operation_requests (
  shg_id INTEGER NOT NULL REFERENCES shgs(id),
  operation TEXT NOT NULL,
  request_key TEXT NOT NULL CHECK(length(trim(request_key))>0),
  payload_hash TEXT NOT NULL,
  response TEXT NOT NULL CHECK(json_valid(response)),
  PRIMARY KEY(shg_id,operation,request_key)
);

CREATE TRIGGER allocation_capacity_insert BEFORE INSERT ON work_allocations
WHEN NEW.status<>'cancelled' AND NOT EXISTS (
  SELECT 1 FROM member_availability a JOIN orders o ON o.id=NEW.order_id
  JOIN product_tasks t ON t.id=NEW.task_id AND t.product_version_id=o.product_version_id AND t.kind='active'
  JOIN members m ON m.id=NEW.member_id AND m.archived_at IS NULL
  WHERE a.id=NEW.availability_id AND a.member_id=NEW.member_id AND a.status='confirmed'
    AND o.settled_at IS NULL
    AND unixepoch(a.start_at,'subsec')<=unixepoch(NEW.starts_at,'subsec')
    AND unixepoch(a.end_at,'subsec')>=unixepoch(NEW.ends_at,'subsec')
    AND round(NEW.assigned_hours+COALESCE((SELECT sum(assigned_hours) FROM work_allocations
      WHERE availability_id=a.id AND status<>'cancelled'),0),8)<=a.hours
)
BEGIN SELECT RAISE(ABORT,'allocation_capacity_or_context'); END;

CREATE TRIGGER allocation_capacity_update BEFORE UPDATE ON work_allocations
WHEN NEW.status<>'cancelled' AND NOT EXISTS (
  SELECT 1 FROM member_availability a JOIN orders o ON o.id=NEW.order_id
  JOIN product_tasks t ON t.id=NEW.task_id AND t.product_version_id=o.product_version_id AND t.kind='active'
  WHERE a.id=NEW.availability_id AND a.member_id=NEW.member_id AND a.status='confirmed'
    AND o.settled_at IS NULL
    AND unixepoch(a.start_at,'subsec')<=unixepoch(NEW.starts_at,'subsec')
    AND unixepoch(a.end_at,'subsec')>=unixepoch(NEW.ends_at,'subsec')
    AND round(NEW.assigned_hours+COALESCE((SELECT sum(assigned_hours) FROM work_allocations
      WHERE availability_id=a.id AND status<>'cancelled' AND id<>OLD.id),0),8)<=a.hours
)
BEGIN SELECT RAISE(ABORT,'allocation_capacity_or_context'); END;

CREATE TRIGGER availability_existing_allocations BEFORE UPDATE OF start_at,end_at,hours,status ON member_availability
WHEN EXISTS(SELECT 1 FROM work_allocations w WHERE w.availability_id=OLD.id AND w.status<>'cancelled'
  AND (NEW.status<>'confirmed' OR unixepoch(NEW.start_at,'subsec')>unixepoch(w.starts_at,'subsec')
       OR unixepoch(NEW.end_at,'subsec')<unixepoch(w.ends_at,'subsec')))
 OR round(COALESCE((SELECT sum(assigned_hours) FROM work_allocations WHERE availability_id=OLD.id AND status<>'cancelled'),0),8)>NEW.hours
BEGIN SELECT RAISE(ABORT,'availability_has_commitments'); END;

PRAGMA user_version=2;
COMMIT;
