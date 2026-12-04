PRAGMA foreign_keys=ON;
BEGIN IMMEDIATE;
CREATE TABLE settlement_revisions (
  id INTEGER PRIMARY KEY,
  order_id INTEGER NOT NULL,
  shg_id INTEGER NOT NULL,
  revision INTEGER NOT NULL CHECK(revision>0),
  source_version INTEGER NOT NULL,
  fingerprint TEXT NOT NULL,
  statements TEXT NOT NULL CHECK(json_valid(statements) AND json_type(statements)='array'),
  created_by INTEGER NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  approved_by INTEGER,
  approved_at TEXT,
  approval TEXT CHECK(approval IS NULL OR json_valid(approval)),
  UNIQUE(order_id,revision),
  FOREIGN KEY(order_id,shg_id) REFERENCES orders(id,shg_id),
  FOREIGN KEY(created_by,shg_id) REFERENCES users(id,shg_id),
  FOREIGN KEY(approved_by,shg_id) REFERENCES users(id,shg_id),
  CHECK ((approved_by IS NULL AND approved_at IS NULL AND approval IS NULL)
      OR (approved_by IS NOT NULL AND approved_at IS NOT NULL AND approval IS NOT NULL))
);

CREATE TABLE settlement_reviews (
  id INTEGER PRIMARY KEY,
  settlement_id INTEGER NOT NULL REFERENCES settlement_revisions(id),
  member_id INTEGER NOT NULL,
  shg_id INTEGER NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('reviewed','agreed','objected','resolved')),
  source TEXT NOT NULL CHECK(source IN ('verbal','written')),
  note TEXT NOT NULL CHECK(length(trim(note))>0),
  recorded_by INTEGER NOT NULL,
  recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  FOREIGN KEY(member_id,shg_id) REFERENCES members(id,shg_id),
  FOREIGN KEY(recorded_by,shg_id) REFERENCES users(id,shg_id)
);
CREATE INDEX ix_settlement_reviews ON settlement_reviews(settlement_id,member_id,id);
ALTER TABLE payments ADD COLUMN settlement_id INTEGER REFERENCES settlement_revisions(id);
CREATE UNIQUE INDEX uq_settlement_payment_reference ON payments(shg_id,lower(trim(reference)))
WHERE settlement_id IS NOT NULL;
CREATE TRIGGER settlement_snapshot_immutable BEFORE UPDATE ON settlement_revisions
WHEN OLD.approved_at IS NOT NULL OR NEW.id IS NOT OLD.id OR NEW.order_id IS NOT OLD.order_id
  OR NEW.shg_id IS NOT OLD.shg_id OR NEW.revision IS NOT OLD.revision
  OR NEW.fingerprint IS NOT OLD.fingerprint OR NEW.statements IS NOT OLD.statements
  OR NEW.source_version IS NOT OLD.source_version OR NEW.created_by IS NOT OLD.created_by
  OR NEW.created_at IS NOT OLD.created_at
BEGIN SELECT RAISE(ABORT,'Settlement snapshot is immutable'); END;
CREATE TRIGGER settlement_no_delete BEFORE DELETE ON settlement_revisions
BEGIN SELECT RAISE(ABORT,'Preserve settlement revision history'); END;
CREATE TRIGGER settlement_review_tenant BEFORE INSERT ON settlement_reviews
WHEN NOT EXISTS (SELECT 1 FROM settlement_revisions WHERE id=NEW.settlement_id AND shg_id=NEW.shg_id AND approved_at IS NULL)
BEGIN SELECT RAISE(ABORT,'Invalid settlement review context'); END;
CREATE TRIGGER settlement_review_no_update BEFORE UPDATE ON settlement_reviews
BEGIN SELECT RAISE(ABORT,'Settlement reviews are append-only'); END;
CREATE TRIGGER settlement_review_no_delete BEFORE DELETE ON settlement_reviews
BEGIN SELECT RAISE(ABORT,'Settlement reviews are append-only'); END;
CREATE TRIGGER settlement_payment_approval BEFORE INSERT ON payments
WHEN NEW.settlement_id IS NOT NULL AND (
  NEW.party <> 'member' OR NOT EXISTS (
    SELECT 1 FROM settlement_revisions s JOIN json_each(s.statements) line
    WHERE s.id=NEW.settlement_id AND s.order_id=NEW.order_id AND s.shg_id=NEW.shg_id AND s.approved_at IS NOT NULL
      AND json_extract(line.value,'$.memberId')=NEW.member_id
  )
)
BEGIN SELECT RAISE(ABORT,'Payment requires the approved member settlement'); END;

PRAGMA user_version=4;
COMMIT;
