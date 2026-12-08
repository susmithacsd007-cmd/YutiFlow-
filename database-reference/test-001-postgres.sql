-- Run against a disposable database only. Requires the v3.1 baseline.
\set ON_ERROR_STOP on
INSERT INTO shgs(name) VALUES ('Sample SHG'), ('Other SHG');
INSERT INTO products(shg_id,name) VALUES (1,'Bag'), (2,'Cup');
INSERT INTO product_versions(product_id,shg_id,version_no,finished_unit,target_margin)
VALUES (1,1,1,'piece',0.2);
INSERT INTO product_tasks(product_version_id,name,seq,duration_basis,fixed_duration_hours,is_final)
VALUES (1,'Finish',1,'fixed',1,true);
UPDATE product_versions SET status='published' WHERE id=1;
INSERT INTO orders(shg_id,product_version_id,order_no,customer_name,quantity,offered_unit_price,due_at)
VALUES (1,1,'TEST-1','Sample customer',10,50,now());
INSERT INTO users(shg_id,full_name,email,password_hash) VALUES (1,'Test user','test@example.invalid','fixture');
INSERT INTO members(shg_id,name) VALUES (1,'Test member');
INSERT INTO member_availability(member_id,start_at,end_at,hours,status,confirmed_by,confirmed_at)
VALUES (1,'2026-12-05 08:00Z','2026-12-05 10:00Z',2,'confirmed',1,now());
INSERT INTO work_allocations(shg_id,order_id,member_id,task_id,availability_id,starts_at,ends_at,assigned_hours,pay_method,pay_rate)
VALUES (1,1,1,1,1,'2026-12-05 08:00Z','2026-12-05 09:00Z',1,'hour',100);
INSERT INTO materials(shg_id,name,stock_unit) VALUES (1,'Cloth','m');
INSERT INTO material_reservations(shg_id,order_id,material_id,qty_reserved,needed_from)
VALUES (1,1,1,2,now());
INSERT INTO production_events(allocation_id,reported_qty,accepted_qty,rejected_qty,rework_qty)
VALUES (1,2,2,0,0);
\ir 001-product-variants-order-items.sql

BEGIN;
DO $$
DECLARE variant bigint;
BEGIN
  IF (SELECT count(*) FROM product_variants WHERE is_default) <> 2 OR NOT EXISTS (
    SELECT 1 FROM order_items WHERE order_id=1 AND product_version_id=1
      AND quantity=10 AND offered_unit_price=50 AND is_legacy_line
  ) THEN RAISE EXCEPTION 'Backfill failed'; END IF;

  IF NOT EXISTS (
    SELECT 1 FROM work_allocations w
    JOIN material_reservations r ON r.order_item_id=w.order_item_id
    JOIN v_order_item_accepted v ON v.order_item_id=w.order_item_id
    WHERE w.id=1 AND r.id=1 AND v.accepted_qty=2
  ) THEN RAISE EXCEPTION 'Historical item linkage or progress changed'; END IF;

  INSERT INTO product_variants(shg_id,product_id,variant_name,sku)
    VALUES (1,1,'Large','BAG-L') RETURNING id INTO variant;
  INSERT INTO product_versions(product_id,shg_id,variant_id,version_no,finished_unit,target_margin)
    VALUES (1,1,variant,1,'piece',0.2);
  BEGIN
    UPDATE product_versions SET target_margin=0.25 WHERE id=1;
    RAISE EXCEPTION 'Published version unexpectedly editable' USING ERRCODE='XX000';
  EXCEPTION WHEN raise_exception THEN NULL;
  END;
  BEGIN
    INSERT INTO product_variants(shg_id,product_id,variant_name,sku) VALUES (1,1,'Duplicate','bag-l');
    RAISE EXCEPTION 'Duplicate SKU accepted';
  EXCEPTION WHEN unique_violation THEN NULL;
  END;
  BEGIN
    INSERT INTO product_variants(shg_id,product_id,variant_name) VALUES (2,1,'Wrong tenant');
    RAISE EXCEPTION 'Cross-tenant variant accepted';
  EXCEPTION WHEN foreign_key_violation THEN NULL;
  END;

  UPDATE orders SET quantity=11 WHERE id=1;
  IF (SELECT quantity FROM order_items WHERE order_id=1 AND is_legacy_line) <> 11 THEN
    RAISE EXCEPTION 'Legacy item was not synchronised';
  END IF;
  INSERT INTO order_items(shg_id,order_id,product_version_id,quantity,offered_unit_price)
    VALUES (1,1,1,3,50);
  IF (SELECT count(*) FROM v_order_item_accepted WHERE order_id=1 AND accepted_qty IN (0,2)) <> 2 THEN
    RAISE EXCEPTION 'Draft lines missing from item progress';
  END IF;
  BEGIN
    UPDATE orders SET status='checked' WHERE id=1;
    RAISE EXCEPTION 'Multi-item order left draft' USING ERRCODE='XX000';
  EXCEPTION WHEN raise_exception THEN NULL;
  END;
END $$;
ROLLBACK;
