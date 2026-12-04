-- Synthetic fixtures only. Run after migrations 001 and 002 in yuktiflow_demo.
BEGIN;
DO $$
DECLARE
  demo bigint; other bigint; coordinator bigint; outsider bigint;
  bag bigint; pickle bigint; bag_version bigint; pickle_version bigint;
  bag_task bigint; cloth bigint; pickle_material bigint; cloth_lot bigint;
  first_order bigint; second_order bigint; home_member bigint; slot bigint; allocation bigint;
BEGIN
  IF current_database() <> 'yuktiflow_demo' AND (current_database() <> 'yuktiflow'
     OR current_setting('yuktiflow.synthetic_seed', true) IS DISTINCT FROM 'on') THEN
    RAISE EXCEPTION 'Seed requires a dedicated yuktiflow_demo database';
  END IF;
  PERFORM pg_advisory_xact_lock(hashtext('yuktiflow-demo-v1'));
  IF EXISTS (SELECT 1 FROM shgs WHERE registration_no = 'SYNTHETIC-DEMO-V1') THEN
    RETURN;
  END IF;
  IF EXISTS (SELECT 1 FROM shgs) THEN
    RAISE EXCEPTION 'Start with an empty synthetic demonstration database';
  END IF;

  INSERT INTO shgs(name,registration_no) VALUES ('SYNTHETIC Demo SHG','SYNTHETIC-DEMO-V1') RETURNING id INTO demo;
  INSERT INTO shgs(name,registration_no) VALUES ('SYNTHETIC Isolation SHG','SYNTHETIC-ISOLATION-V1') RETURNING id INTO other;
  INSERT INTO users(shg_id,full_name,email,password_hash,archived_at)
  VALUES (demo,'SYNTHETIC Coordinator','coordinator@synthetic.invalid',
    CASE WHEN current_database()='yuktiflow' THEN 'stage07-pbkdf2$b6702a9e33a4a0c1a59f05d522a44916$b8fc73e8b9a002f8be97061db2f22b5a4e9cc259e48c80e6da1abcaaf2705149' ELSE 'disabled-fixture' END,
    CASE WHEN current_database()='yuktiflow' THEN NULL ELSE now() END) RETURNING id INTO coordinator;
  INSERT INTO users(shg_id,full_name,email,password_hash,archived_at)
  VALUES (other,'SYNTHETIC Isolation User','isolation@synthetic.invalid','disabled-fixture',now()) RETURNING id INTO outsider;
  INSERT INTO members(shg_id,name,phone,work_mode,notes)
  SELECT demo,'SYNTHETIC Member ' || n,
    CASE WHEN n <= 4 THEN NULL WHEN n <= 7 THEN '+12025550100' ELSE '+120255501' || lpad(n::text,2,'0') END,
    CASE WHEN n <= 6 THEN 'home' WHEN n <= 10 THEN 'centre' ELSE 'hybrid' END,
    CASE WHEN n <= 4 THEN 'No phone' WHEN n <= 7 THEN 'Shared phone' ELSE 'Synthetic smartphone access' END
  FROM generate_series(1,12) AS n;
  SELECT id INTO home_member FROM members WHERE shg_id=demo AND name='SYNTHETIC Member 1';
  INSERT INTO member_skills(member_id,skill_name,proficiency) VALUES (home_member,'sewing','skilled');

  INSERT INTO products(shg_id,name,category) VALUES (demo,'SYNTHETIC Cloth Bag','Cloth bags') RETURNING id INTO bag;
  INSERT INTO products(shg_id,name,category) VALUES (demo,'SYNTHETIC Pickles','Pickles') RETURNING id INTO pickle;
  UPDATE product_variants SET variant_name='Medium cotton',sku='DEMO-BAG-M',attributes='{"size":"medium","colour":"blue"}' WHERE product_id=bag;
  UPDATE product_variants SET variant_name='250 g mild',sku='DEMO-PICKLE-250',attributes='{"weight":{"value":250,"unit":"g"},"spice":"mild"}' WHERE product_id=pickle;
  INSERT INTO product_versions(product_id,shg_id,version_no,finished_unit,target_margin)
  VALUES (bag,demo,1,'bag',0.2) RETURNING id INTO bag_version;
  INSERT INTO product_versions(product_id,shg_id,version_no,finished_unit,target_margin)
  VALUES (pickle,demo,1,'jar',0.2) RETURNING id INTO pickle_version;
  INSERT INTO product_tasks(product_version_id,name,seq,duration_basis,hours_per_unit,is_final,default_pay_method,default_pay_rate)
  VALUES (bag_version,'Sew',1,'per_unit',0.25,true,'unit',12) RETURNING id INTO bag_task;
  INSERT INTO product_tasks(product_version_id,name,seq,duration_basis,hours_per_unit,is_final,default_pay_method,default_pay_rate)
  VALUES (pickle_version,'Pack',1,'per_unit',0.10,true,'unit',5);
  INSERT INTO materials(shg_id,name,stock_unit) VALUES (demo,'SYNTHETIC Cloth','m') RETURNING id INTO cloth;
  INSERT INTO materials(shg_id,name,stock_unit) VALUES (demo,'SYNTHETIC Mango','kg') RETURNING id INTO pickle_material;
  INSERT INTO bom_items(shg_id,product_version_id,material_id,qty_per_basis,unit_cost)
  VALUES (demo,bag_version,cloth,0.5,50),(demo,pickle_version,pickle_material,0.25,60);
  UPDATE product_versions SET status='published' WHERE id IN (bag_version,pickle_version);
  INSERT INTO material_lots(material_id,qty_expected,qty_received,unit_cost,status,available_at,received_at,verified_at,verified_by)
  VALUES (cloth,30,30,50,'verified','2026-12-04 08:00+05:30',now(),now(),coordinator) RETURNING id INTO cloth_lot;
  INSERT INTO material_lots(material_id,qty_expected,unit_cost,status,available_at)
  VALUES (cloth,20,55,'expected','2026-12-08 09:00+05:30');
  INSERT INTO orders(shg_id,product_version_id,order_no,customer_name,quantity,offered_unit_price,due_at,status,confirmed_at,confirmed_by)
  VALUES (demo,bag_version,'DEMO-1','SYNTHETIC Customer A',20,80,'2026-12-10 17:00+05:30','confirmed',now(),coordinator)
  RETURNING id INTO first_order;
  INSERT INTO orders(shg_id,product_version_id,order_no,customer_name,quantity,offered_unit_price,due_at,status,confirmed_at,confirmed_by)
  VALUES (demo,bag_version,'DEMO-2','SYNTHETIC Customer B',24,82,'2026-12-11 17:00+05:30','confirmed',now(),coordinator)
  RETURNING id INTO second_order;
  PERFORM reserve_material(first_order,cloth,10,'2026-12-05 09:00+05:30',NULL,false,coordinator);
  PERFORM reserve_material(second_order,cloth,12,'2026-12-05 09:00+05:30',NULL,false,coordinator);
  INSERT INTO member_availability(member_id,start_at,end_at,hours,status,confirmed_by,confirmed_at)
  VALUES (home_member,'2026-12-05 09:00+05:30','2026-12-05 17:00+05:30',6,'confirmed',coordinator,now()) RETURNING id INTO slot;
  INSERT INTO work_allocations(shg_id,order_id,member_id,task_id,availability_id,starts_at,ends_at,assigned_hours,assigned_qty,pay_method,pay_rate)
  VALUES (demo,first_order,home_member,bag_task,slot,'2026-12-05 09:00+05:30','2026-12-05 12:00+05:30',3,12,'unit',12) RETURNING id INTO allocation;
  INSERT INTO production_events(allocation_id,reported_qty,accepted_qty,rejected_qty,rework_qty,recorded_by)
  VALUES (allocation,8,7,1,0,coordinator);
  INSERT INTO disruption_events(order_id,type,affected_member_id,raw_message,entered_by)
  VALUES (first_order,'member_unavailable',home_member,'SYNTHETIC member absence',coordinator);
  INSERT INTO disruption_events(order_id,type,affected_material_id,raw_message,entered_by)
  VALUES (second_order,'material_delay',cloth,'SYNTHETIC supplier delay',coordinator);
END $$;
COMMIT;
