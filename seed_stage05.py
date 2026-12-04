"""Prepare an explicitly priced synthetic manufacturing version for Stage 05."""
import sqlite3

from sqlite_database import configure_connection, immediate_write

FIXTURE_NOTE = "SYNTHETIC Stage 05 priced profile"


def prepare(db):
    with immediate_write(db):
        shg = db.execute("SELECT id FROM shgs WHERE registration_no='SYNTHETIC-V2-DEMO'").fetchone()
        if not shg:
            raise ValueError("Synthetic demo SHG required")
        if db.execute("SELECT 1 FROM product_versions WHERE shg_id=? AND change_note=?", (*shg, FIXTURE_NOTE)).fetchone():
            return
        profile = db.execute("""
            SELECT pv.product_id,pv.variant_id,pv.finished_unit,pv.target_margin
            FROM product_versions pv JOIN product_variants v ON v.id=pv.variant_id
            WHERE pv.shg_id=? AND v.name='Small Blue' AND pv.status='published' ORDER BY pv.id LIMIT 1
        """, shg).fetchone()
        if not profile:
            raise ValueError("Synthetic Small Blue tote profile required")
        product, variant, unit, margin = profile
        actor = db.execute("SELECT id FROM users WHERE shg_id=? AND email='demo@synthetic.invalid'", shg).fetchone()[0]
        material = db.execute("SELECT id FROM materials WHERE shg_id=? AND name='SYNTHETIC Cloth'", shg).fetchone()[0]
        db.execute("""
            INSERT INTO material_lots(material_id,supplier_name,qty_expected,qty_received,unit_cost,status,
              available_at,received_at,verified_at,verified_by)
            VALUES(?,'SYNTHETIC Stage 05 stock',30,30,50,'verified',
              strftime('%Y-%m-%dT%H:%M:%fZ','now'),strftime('%Y-%m-%dT%H:%M:%fZ','now'),
              strftime('%Y-%m-%dT%H:%M:%fZ','now'),?)
        """, (material, actor))
        version = db.execute("""
            INSERT INTO product_versions(product_id,shg_id,variant_id,version_no,finished_unit,target_margin,change_note)
            SELECT ?,?,?,COALESCE(MAX(version_no),0)+1,?,?,? FROM product_versions WHERE product_id=?
        """, (product, shg[0], variant, unit, margin, FIXTURE_NOTE, product)).lastrowid
        db.execute("INSERT INTO bom_items(shg_id,product_version_id,material_id,qty_per_basis,unit_cost) VALUES(?,?,?,0.5,50)",
                   (shg[0], version, material))
        db.execute("""
            INSERT INTO product_tasks(product_version_id,name,seq,duration_basis,hours_per_unit,is_final,default_pay_method,default_pay_rate)
            VALUES(?,'SYNTHETIC Finish',1,'per_unit',0.25,1,'unit',12)
        """, (version,))
        db.execute("""
            UPDATE product_versions SET status='published',published_at='2026-12-04T08:00:00Z',published_by=? WHERE id=?
        """, (actor, version))
        member = db.execute("SELECT id FROM members WHERE shg_id=? AND name='SYNTHETIC Member 2'", shg).fetchone()[0]
        db.execute("""
            INSERT INTO member_availability(member_id,start_at,end_at,hours,status,confirmed_by,confirmed_at)
            VALUES(?,'2026-12-05T09:00:00Z','2026-12-05T17:00:00Z',8,'confirmed',?,'2026-12-04T08:00:00Z')
        """, (member, actor))


if __name__ == "__main__":
    from pathlib import Path

    path = Path(__file__).with_name("yuktiflow-demo.db")
    with sqlite3.connect(path.as_uri() + "?mode=rw", uri=True) as connection:
        configure_connection(connection)
        prepare(connection)
