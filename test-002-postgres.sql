-- Run after seed-postgres-demo.sql, on yuktiflow_demo only.
\set ON_ERROR_STOP on
BEGIN;
DO $$
DECLARE oid bigint; demo bigint; other bigint; mid bigint; mat bigint; uid bigint; lot bigint;
BEGIN
  IF current_database() <> 'yuktiflow_demo' THEN RAISE EXCEPTION 'Synthetic test database required'; END IF;
  SELECT id,shg_id INTO oid,demo FROM orders WHERE order_no='DEMO-1';
  SELECT id INTO other FROM shgs WHERE registration_no='SYNTHETIC-ISOLATION-V1';
  IF oid IS NULL OR other IS NULL THEN RAISE EXCEPTION 'Seed missing'; END IF;
  IF NOT EXISTS (SELECT 1 FROM members m JOIN work_allocations w ON w.member_id=m.id
    WHERE m.shg_id=demo AND m.phone IS NULL AND m.user_id IS NULL AND m.work_mode='home') THEN
    RAISE EXCEPTION 'No-phone member allocation missing';
  END IF;
  SELECT id INTO uid FROM users WHERE shg_id=other;
  BEGIN
    UPDATE members SET user_id=uid WHERE id=(SELECT min(id) FROM members WHERE shg_id=demo AND phone IS NULL);
    RAISE EXCEPTION 'Cross-SHG member account accepted';
  EXCEPTION WHEN foreign_key_violation THEN NULL;
  END;
  INSERT INTO members(shg_id,name,work_mode) VALUES (other,'SYNTHETIC Outsider','centre') RETURNING id INTO mid;
  INSERT INTO materials(shg_id,name,stock_unit) VALUES (other,'SYNTHETIC Test Material','kg') RETURNING id INTO mat;
  INSERT INTO material_lots(material_id,qty_expected,unit_cost,available_at) VALUES (mat,1,0,now()) RETURNING id INTO lot;
  BEGIN
    INSERT INTO disruption_events(order_id,type,affected_member_id) VALUES (oid,'member_unavailable',mid);
    RAISE EXCEPTION 'Cross-SHG disruption member accepted';
  EXCEPTION WHEN foreign_key_violation THEN NULL;
  END;
  BEGIN
    INSERT INTO disruption_events(order_id,type,affected_material_id) VALUES (oid,'material_delay',mat);
    RAISE EXCEPTION 'Cross-SHG disruption material accepted';
  EXCEPTION WHEN foreign_key_violation THEN NULL;
  END;
  BEGIN
    INSERT INTO disruption_events(order_id,type,affected_lot_id) VALUES (oid,'material_delay',lot);
    RAISE EXCEPTION 'Cross-SHG disruption lot accepted';
  EXCEPTION WHEN foreign_key_violation THEN NULL;
  END;
  IF (SELECT count(*) FROM disruption_events) <> 2 THEN
    RAISE EXCEPTION 'Failed changes were not rolled back';
  END IF;
END $$;
ROLLBACK;
