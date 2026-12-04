PRAGMA foreign_keys=ON;
BEGIN IMMEDIATE;
CREATE TABLE allocation_material_events (
    id INTEGER PRIMARY KEY,
    shg_id INTEGER NOT NULL REFERENCES shgs(id),
    allocation_id INTEGER NOT NULL REFERENCES work_allocations(id),
    reservation_id INTEGER NOT NULL REFERENCES material_reservations(id),
    lot_id INTEGER NOT NULL REFERENCES material_lots(id),
    action TEXT NOT NULL CHECK(action IN ('issue','return','consume')),
    quantity NUMERIC NOT NULL CHECK(quantity>0),
    inventory_movement_id INTEGER UNIQUE REFERENCES inventory_movements(id),
    actor_id INTEGER NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    FOREIGN KEY(actor_id,shg_id) REFERENCES users(id,shg_id),
    CHECK((action='consume')=(inventory_movement_id IS NOT NULL))
);
CREATE INDEX ix_custody_lot ON allocation_material_events(lot_id);
CREATE INDEX ix_custody_reservation ON allocation_material_events(reservation_id);
CREATE INDEX ix_custody_allocation ON allocation_material_events(allocation_id);
CREATE TRIGGER material_custody_no_update BEFORE UPDATE ON allocation_material_events
BEGIN SELECT RAISE(ABORT,'Custody events are append-only'); END;
CREATE TRIGGER material_custody_no_delete BEFORE DELETE ON allocation_material_events
BEGIN SELECT RAISE(ABORT,'Custody events are append-only'); END;

CREATE TABLE order_dispatches (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL,
    shg_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity>0),
    dispatched_on TEXT NOT NULL,
    reference TEXT NOT NULL CHECK(length(trim(reference))>0),
    actor_id INTEGER NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    FOREIGN KEY(order_id,shg_id) REFERENCES orders(id,shg_id),
    FOREIGN KEY(actor_id,shg_id) REFERENCES users(id,shg_id),
    UNIQUE(shg_id,reference COLLATE NOCASE)
);
CREATE INDEX ix_dispatch_order ON order_dispatches(order_id);
CREATE TRIGGER dispatch_no_update BEFORE UPDATE ON order_dispatches
BEGIN SELECT RAISE(ABORT,'Dispatch records are append-only'); END;
CREATE TRIGGER dispatch_no_delete BEFORE DELETE ON order_dispatches
BEGIN SELECT RAISE(ABORT,'Dispatch records are append-only'); END;
PRAGMA user_version=5;
COMMIT;
