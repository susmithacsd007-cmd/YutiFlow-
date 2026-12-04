"""Seed a dedicated SQLite v2 demo copy. Refuses databases with existing SHGs."""
import sqlite3
from pathlib import Path

from sqlite_database import configure_connection, immediate_write, recovery_fingerprint


def seed(connection):
    with immediate_write(connection):
        if connection.execute("PRAGMA user_version").fetchone()[0] != 2:
            raise ValueError("prototype_migration_required")
        if connection.execute("SELECT 1 FROM shgs WHERE registration_no='SYNTHETIC-V2-DEMO'").fetchone():
            return
        if connection.execute("SELECT 1 FROM shgs").fetchone():
            raise ValueError("empty_demo_database_required")
        connection.execute("""INSERT INTO shgs(id,name,registration_no) VALUES
            (1,'SYNTHETIC Demo SHG','SYNTHETIC-V2-DEMO'),(2,'SYNTHETIC Isolation SHG','SYNTHETIC-V2-OTHER')""")
        connection.execute("""INSERT INTO users(id,shg_id,full_name,email,password_hash)
            VALUES(1,1,'SYNTHETIC Coordinator','demo@synthetic.invalid','disabled-fixture')""")
        connection.executemany(
            "INSERT INTO members(id,shg_id,name,phone,work_mode) VALUES(?,1,?,?,?)",
            [(n, f"SYNTHETIC Member {n}", None if n < 5 else "+12025550100", "home" if n < 7 else "centre")
             for n in range(1, 13)],
        )
        connection.execute("INSERT INTO member_skills(member_id,skill_name) VALUES(1,'sewing'),(7,'packing')")
        connection.execute("""INSERT INTO products(id,shg_id,name,category) VALUES
            (1,1,'SYNTHETIC Tote','Cloth bags'),(2,1,'SYNTHETIC Pickle','Pickles')""")
        for product_id, name, attrs in (
            (1, "Small Blue", '{"size":"small","colour":"blue"}'),
            (2, "250g Mild", '{"jar_size":"250 g","spice":"mild"}'),
        ):
            connection.execute("UPDATE product_variants SET name=?,attributes=? WHERE product_id=?", (name, attrs, product_id))
        connection.execute("""INSERT INTO product_variants(shg_id,product_id,name,sku,attributes)
            VALUES(1,1,'Large Red','DEMO-TOTE-L','{"size":"large","colour":"red"}'),
                  (1,2,'500g Hot','DEMO-PICKLE-L','{"jar_size":"500 g","spice":"hot"}')""")
        connection.execute("""INSERT INTO product_versions(id,shg_id,product_id,variant_id,version_no,finished_unit,target_margin)
            SELECT id,shg_id,product_id,id,CASE is_default WHEN 1 THEN 1 ELSE 2 END,
                   CASE product_id WHEN 1 THEN 'piece' ELSE 'jar' END,0.2 FROM product_variants""")
        connection.execute("""INSERT INTO product_tasks(id,product_version_id,name,seq,duration_basis,hours_per_unit,is_final)
            SELECT id,id,'SYNTHETIC finish',1,'per_unit',0.25,1 FROM product_versions""")
        connection.execute("""INSERT INTO materials(id,shg_id,name,stock_unit)
            VALUES(1,1,'SYNTHETIC Cloth','m'),(2,1,'SYNTHETIC Mango','kg')""")
        connection.execute("""INSERT INTO bom_items(shg_id,product_version_id,material_id,qty_per_basis,unit_cost)
            SELECT shg_id,id,product_id,CASE version_no WHEN 1 THEN 0.5 ELSE 0.75 END,50 FROM product_versions""")
        connection.execute("UPDATE product_versions SET status='published',published_at='2026-12-04T08:00:00Z'")
        connection.execute("""INSERT INTO orders(id,shg_id,product_version_id,order_no,customer_name,quantity,
            offered_unit_price,due_at,status,confirmed_at,confirmed_by)
            VALUES(1,1,1,'DEMO-1','SYNTHETIC Customer A',12,80,'2026-12-09T17:00:00Z','confirmed','2026-12-04T08:00:00Z',1),
                  (2,1,1,'DEMO-2','SYNTHETIC Customer B',16,82,'2026-12-10T17:00:00Z','confirmed','2026-12-04T08:00:00Z',1)""")
        connection.execute("""INSERT INTO orders(id,shg_id,product_version_id,order_no,customer_name,quantity,offered_unit_price,due_at)
            VALUES(3,1,1,'DEMO-3','SYNTHETIC Draft',4,80,'2026-12-10T17:00:00Z')""")
        connection.execute("INSERT INTO order_items(shg_id,order_id,product_version_id,quantity,offered_unit_price) VALUES(1,3,2,5,60)")
        connection.execute("""INSERT INTO member_availability(id,member_id,start_at,end_at,hours,status,confirmed_by,confirmed_at)
            VALUES(1,1,'2026-12-05T09:00:00Z','2026-12-05T17:00:00Z',4,'confirmed',1,'2026-12-04T08:00:00Z')""")
        connection.execute("""INSERT INTO work_allocations(shg_id,order_id,member_id,task_id,availability_id,starts_at,ends_at,
            assigned_hours,assigned_qty,pay_method,pay_rate)
            VALUES(1,1,1,1,1,'2026-12-05T09:00:00Z','2026-12-05T12:00:00Z',3,12,'unit',12)""")
        connection.execute("""INSERT INTO material_lots(material_id,qty_expected,qty_received,unit_cost,status,
            available_at,received_at,verified_at,verified_by)
            VALUES(1,30,30,50,'verified','2026-12-04T08:00:00Z','2026-12-04T08:00:00Z','2026-12-04T08:00:00Z',1)""")
        connection.execute("""INSERT INTO material_lots(material_id,qty_expected,unit_cost,available_at)
            VALUES(1,20,55,'2026-12-08T08:00:00Z')""")
        connection.execute("""INSERT INTO disruption_events(id,order_id,type,affected_material_id,raw_message,entered_by)
            VALUES(1,1,'material_delay',1,'SYNTHETIC material delay',1)""")
        connection.execute("""INSERT INTO disruption_events(id,order_id,type,affected_member_id,raw_message,entered_by)
            VALUES(2,2,'member_unavailable',1,'SYNTHETIC member absence',1)""")
        connection.execute("""INSERT INTO recovery_plans(id,order_id,disruption_id,source_order_version,input_fingerprint,created_by)
            VALUES(1,1,1,1,?,1)""", (recovery_fingerprint(connection, 1),))
        connection.execute("""INSERT INTO recovery_candidates(id,plan_id,label,scenario_inputs,feasibility)
            VALUES(1,1,'SYNTHETIC deadline extension',
                   '{"schema_version":1,"action":"extend_deadline","due_at":"2026-12-11T17:00:00Z"}','feasible')""")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("demo", type=Path)
    args = parser.parse_args()
    if args.demo.name != "yuktiflow-demo.db":
        parser.error("destination must be a separate yuktiflow-demo.db")
    with sqlite3.connect(args.demo.resolve().as_uri() + "?mode=rw", uri=True) as connection:
        configure_connection(connection)
        seed(connection)
