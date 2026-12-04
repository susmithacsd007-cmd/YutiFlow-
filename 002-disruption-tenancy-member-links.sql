-- Apply after 001, on a verification copy first.
BEGIN;
SET LOCAL lock_timeout = '5s';

ALTER TABLE members ADD COLUMN work_mode text
  CHECK (work_mode IN ('home', 'centre', 'hybrid'));
ALTER TABLE members ADD COLUMN user_id bigint,
  ADD CONSTRAINT fk_member_user_tenant FOREIGN KEY (user_id, shg_id)
    REFERENCES users(id, shg_id),
  ADD CONSTRAINT uq_member_user UNIQUE (user_id);

-- Use composite references so later changes on either side also preserve tenancy.
ALTER TABLE material_lots ADD COLUMN shg_id bigint;
ALTER TABLE material_lots DISABLE TRIGGER trg_material_lots_upd;
UPDATE material_lots l SET shg_id=m.shg_id FROM materials m WHERE m.id=l.material_id;
ALTER TABLE material_lots ENABLE TRIGGER trg_material_lots_upd;
ALTER TABLE material_lots ALTER COLUMN shg_id SET NOT NULL,
  ADD CONSTRAINT fk_lot_material_tenant FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id),
  ADD CONSTRAINT uq_lot_tenant UNIQUE (id, shg_id);

CREATE FUNCTION yuktiflow_lot_shg() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.shg_id IS NULL THEN
    SELECT shg_id INTO NEW.shg_id FROM materials WHERE id=NEW.material_id;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_lot_tenant BEFORE INSERT ON material_lots
  FOR EACH ROW EXECUTE FUNCTION yuktiflow_lot_shg();

ALTER TABLE disruption_events ADD COLUMN shg_id bigint;
ALTER TABLE disruption_events DISABLE TRIGGER trg_disruption_events_upd;
UPDATE disruption_events d SET shg_id=o.shg_id FROM orders o WHERE o.id=d.order_id;
ALTER TABLE disruption_events ENABLE TRIGGER trg_disruption_events_upd;
ALTER TABLE disruption_events ALTER COLUMN shg_id SET NOT NULL,
  ADD CONSTRAINT fk_disruption_order_tenant FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id),
  ADD CONSTRAINT fk_disruption_member_tenant FOREIGN KEY (affected_member_id, shg_id) REFERENCES members(id, shg_id),
  ADD CONSTRAINT fk_disruption_material_tenant FOREIGN KEY (affected_material_id, shg_id) REFERENCES materials(id, shg_id),
  ADD CONSTRAINT fk_disruption_lot_tenant FOREIGN KEY (affected_lot_id, shg_id) REFERENCES material_lots(id, shg_id),
  ADD CONSTRAINT fk_disruption_lot_material FOREIGN KEY (affected_lot_id, affected_material_id) REFERENCES material_lots(id, material_id),
  ADD CONSTRAINT fk_disruption_entered_by_tenant FOREIGN KEY (entered_by, shg_id) REFERENCES users(id, shg_id),
  ADD CONSTRAINT fk_disruption_confirmed_by_tenant FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id);

CREATE FUNCTION yuktiflow_disruption_shg() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.shg_id IS NULL THEN
    SELECT shg_id INTO NEW.shg_id FROM orders WHERE id=NEW.order_id;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_disruption_tenant BEFORE INSERT ON disruption_events
  FOR EACH ROW EXECUTE FUNCTION yuktiflow_disruption_shg();
COMMIT;
