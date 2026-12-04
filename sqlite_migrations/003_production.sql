PRAGMA foreign_keys=ON;
BEGIN IMMEDIATE;
CREATE TABLE production_batch_updates (
    id INTEGER PRIMARY KEY,
    allocation_id INTEGER NOT NULL REFERENCES work_allocations(id),
    batch_ref TEXT NOT NULL CHECK(length(trim(batch_ref)) BETWEEN 1 AND 80),
    stage TEXT NOT NULL CHECK(stage IN ('report','receive','inspect','rework','reinspect','confirm','reverse')),
    quantity INTEGER NOT NULL CHECK(quantity>=0),
    accepted INTEGER NOT NULL DEFAULT 0 CHECK(accepted>=0),
    rejected INTEGER NOT NULL DEFAULT 0 CHECK(rejected>=0),
    rework INTEGER NOT NULL DEFAULT 0 CHECK(rework>=0),
    reason TEXT,
    actor_id INTEGER NOT NULL REFERENCES users(id),
    at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    reverses_id INTEGER UNIQUE REFERENCES production_batch_updates(id),
    CHECK ((stage='reverse')=(reverses_id IS NOT NULL)),
    CHECK ((stage IN ('confirm','reverse') AND quantity=0) OR (stage NOT IN ('confirm','reverse') AND quantity>0)),
    CHECK ((stage IN ('inspect','reinspect') AND accepted+rejected+rework=quantity)
        OR (stage NOT IN ('inspect','reinspect') AND accepted+rejected+rework=0)),
    CHECK ((rejected+rework=0 AND stage<>'reverse') OR COALESCE(length(trim(reason)),0)>0)
);
CREATE INDEX ix_batch_updates ON production_batch_updates(allocation_id,batch_ref,id);
CREATE TRIGGER batch_updates_immutable_update BEFORE UPDATE ON production_batch_updates
BEGIN SELECT RAISE(ABORT,'Batch updates are immutable'); END;
CREATE TRIGGER batch_updates_immutable_delete BEFORE DELETE ON production_batch_updates
BEGIN SELECT RAISE(ABORT,'Batch updates are immutable'); END;
CREATE VIEW v_live_batch_updates AS
SELECT p.* FROM production_batch_updates p WHERE p.stage<>'reverse'
AND NOT EXISTS (SELECT 1 FROM production_batch_updates r WHERE r.reverses_id=p.id);
DROP VIEW v_order_accepted;
CREATE VIEW v_order_accepted AS
SELECT a.order_id,SUM(p.accepted_qty) AS accepted_qty
FROM work_allocations a JOIN product_tasks t ON t.id=a.task_id AND t.is_final
JOIN (
    SELECT allocation_id,accepted_qty FROM production_events WHERE voided_at IS NULL
    UNION ALL
    SELECT allocation_id,accepted AS accepted_qty FROM v_live_batch_updates WHERE stage IN ('inspect','reinspect')
) p ON p.allocation_id=a.id
GROUP BY a.order_id;
PRAGMA user_version=3;
COMMIT;
