-- YuktiFlow schema v3.1 | PostgreSQL 14+ | 23 tables
-- Conventions: BIGINT identity PKs, NUMERIC money/qty, timestamptz, text+CHECK instead of enums (easy to migrate),
-- ON DELETE NO ACTION everywhere (archive via archived_at, never hard-delete), tenant-safe composite FKs (id, shg_id).
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;

-- ===== 1. ORGANISATION =====
CREATE TABLE shgs (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name text NOT NULL, registration_no text, village text, district text, state text,
  preferred_language text NOT NULL DEFAULT 'en', timezone text NOT NULL DEFAULT 'Asia/Kolkata',
  currency char(3) NOT NULL DEFAULT 'INR',
  working_hours_per_day numeric(4,2) NOT NULL DEFAULT 8 CHECK (working_hours_per_day > 0 AND working_hours_per_day <= 24),
  settings jsonb NOT NULL DEFAULT '{"schema_version":1}',
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ck_shgs_settings CHECK (jsonb_typeof(settings)='object' AND settings ? 'schema_version')
);
CREATE TABLE users (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL REFERENCES shgs(id), full_name text NOT NULL, email text NOT NULL, phone text,
  password_hash text NOT NULL, role text NOT NULL DEFAULT 'coordinator' CHECK (role IN ('coordinator','viewer')),
  last_login_at timestamptz, archived_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, shg_id)
);
CREATE UNIQUE INDEX uq_users_email ON users (lower(email));
CREATE TABLE members (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL REFERENCES shgs(id), name text NOT NULL, phone text, joined_on date, notes text,
  archived_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, shg_id)
);
CREATE TABLE member_skills (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  member_id bigint NOT NULL REFERENCES members(id), skill_name text NOT NULL,
  proficiency text CHECK (proficiency IN ('basic','skilled','expert')),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_member_skill ON member_skills (member_id, lower(skill_name));
CREATE TABLE member_availability (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  member_id bigint NOT NULL REFERENCES members(id),
  start_at timestamptz NOT NULL, end_at timestamptz NOT NULL, hours numeric(5,2) NOT NULL,
  status text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','confirmed','cancelled')),
  confirmed_by bigint REFERENCES users(id), confirmed_at timestamptz, note text,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, member_id),
  CONSTRAINT ck_av_window CHECK (end_at > start_at),
  CONSTRAINT ck_av_hours CHECK (hours > 0 AND hours <= extract(epoch FROM (end_at - start_at))/3600.0),
  CONSTRAINT ck_av_confirmed CHECK (status <> 'confirmed' OR (confirmed_by IS NOT NULL AND confirmed_at IS NOT NULL)),
  CONSTRAINT ex_av_no_overlap EXCLUDE USING gist (member_id WITH =, tstzrange(start_at, end_at, '[)') WITH &&) WHERE (status <> 'cancelled')
);

-- ===== 2. PRODUCT CONFIGURATION (immutable once published) =====
CREATE TABLE products (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL REFERENCES shgs(id), name text NOT NULL, category text, description text,
  archived_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, shg_id)
);
CREATE UNIQUE INDEX uq_products_name ON products (shg_id, lower(name));
CREATE TABLE product_versions (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  product_id bigint NOT NULL, shg_id bigint NOT NULL, version_no int NOT NULL CHECK (version_no >= 1),
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published')),
  finished_unit text NOT NULL, batch_size numeric(14,3) CHECK (batch_size > 0),
  packaging_per_unit numeric(12,4) NOT NULL DEFAULT 0 CHECK (packaging_per_unit >= 0),
  overhead_per_unit numeric(12,4) NOT NULL DEFAULT 0 CHECK (overhead_per_unit >= 0),
  overhead_per_order numeric(12,2) NOT NULL DEFAULT 0 CHECK (overhead_per_order >= 0),
  target_margin numeric(6,4) NOT NULL CHECK (target_margin >= 0),
  pricing_method text NOT NULL DEFAULT 'margin' CHECK (pricing_method IN ('margin','markup')),
  change_note text, published_at timestamptz, published_by bigint REFERENCES users(id), archived_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (product_id, shg_id) REFERENCES products(id, shg_id),
  UNIQUE (product_id, version_no), UNIQUE (id, shg_id),
  CONSTRAINT ck_pv_margin CHECK (pricing_method = 'markup' OR target_margin < 1),
  CONSTRAINT ck_pv_published CHECK (status = 'draft' OR published_at IS NOT NULL)
);
CREATE TABLE materials (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL REFERENCES shgs(id), name text NOT NULL, category text, stock_unit text NOT NULL,
  archived_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, shg_id)
);
CREATE UNIQUE INDEX uq_materials_name ON materials (shg_id, lower(name));
CREATE TABLE bom_items (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL, product_version_id bigint NOT NULL, material_id bigint NOT NULL,
  qty_per_basis numeric(14,4) NOT NULL CHECK (qty_per_basis > 0),
  basis text NOT NULL DEFAULT 'unit' CHECK (basis IN ('unit','batch')),
  waste_factor numeric(6,4) NOT NULL DEFAULT 0 CHECK (waste_factor >= 0),
  unit_cost numeric(12,4) NOT NULL CHECK (unit_cost >= 0),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id),
  FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id),
  UNIQUE (product_version_id, material_id)
);
CREATE TABLE product_tasks (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  product_version_id bigint NOT NULL REFERENCES product_versions(id), name text NOT NULL, seq int NOT NULL CHECK (seq > 0),
  predecessor_id bigint, kind text NOT NULL DEFAULT 'active' CHECK (kind IN ('active','passive')),
  duration_basis text NOT NULL CHECK (duration_basis IN ('per_unit','per_batch','fixed')),
  setup_hours numeric(8,2) NOT NULL DEFAULT 0 CHECK (setup_hours >= 0),
  hours_per_unit numeric(10,4), hours_per_batch numeric(10,4), fixed_duration_hours numeric(8,2),
  min_lag_hours numeric(8,2) NOT NULL DEFAULT 0 CHECK (min_lag_hours >= 0),
  required_skill text, is_final boolean NOT NULL DEFAULT false,
  default_pay_method text CHECK (default_pay_method IN ('unit','hour','task','agreed')),
  default_pay_rate numeric(12,4) CHECK (default_pay_rate >= 0), default_fixed_amount numeric(12,2) CHECK (default_fixed_amount >= 0),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, product_version_id), UNIQUE (product_version_id, seq),
  FOREIGN KEY (predecessor_id, product_version_id) REFERENCES product_tasks(id, product_version_id),
  CONSTRAINT ck_task_not_self CHECK (predecessor_id IS DISTINCT FROM id),
  CONSTRAINT ck_task_duration CHECK (
    (duration_basis='per_unit'  AND hours_per_unit  IS NOT NULL AND hours_per_unit  >= 0 AND hours_per_batch IS NULL AND fixed_duration_hours IS NULL) OR
    (duration_basis='per_batch' AND hours_per_batch IS NOT NULL AND hours_per_batch >= 0 AND hours_per_unit  IS NULL AND fixed_duration_hours IS NULL) OR
    (duration_basis='fixed'     AND fixed_duration_hours IS NOT NULL AND fixed_duration_hours >= 0 AND hours_per_unit IS NULL AND hours_per_batch IS NULL)),
  CONSTRAINT ck_task_passive CHECK (kind='active' OR (duration_basis='fixed' AND default_pay_method IS NULL AND required_skill IS NULL)),
  CONSTRAINT ck_task_pay CHECK (default_pay_method IS NULL OR default_pay_method='agreed'
    OR (default_pay_method IN ('unit','hour') AND default_pay_rate IS NOT NULL)
    OR (default_pay_method='task' AND default_fixed_amount IS NOT NULL))
);
CREATE UNIQUE INDEX uq_one_final_task ON product_tasks (product_version_id) WHERE is_final;
CREATE TABLE quality_checks (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  product_version_id bigint NOT NULL REFERENCES product_versions(id), name text NOT NULL, rule_text text NOT NULL,
  rework_task_id bigint,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (product_version_id, name),
  FOREIGN KEY (rework_task_id, product_version_id) REFERENCES product_tasks(id, product_version_id)
);

-- ===== 3. ORDERS =====
CREATE TABLE orders (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL REFERENCES shgs(id), product_version_id bigint NOT NULL,
  order_no text NOT NULL, customer_name text NOT NULL, customer_contact text, delivery_terms text, delivery_location text,
  quantity numeric(14,3) NOT NULL CHECK (quantity > 0), offered_unit_price numeric(12,2) NOT NULL CHECK (offered_unit_price >= 0),
  due_at timestamptz NOT NULL,
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','checked','confirmed','in_production','ready','delivered','closed','cancelled')),
  price_override_reason text, confirmed_at timestamptz, confirmed_by bigint REFERENCES users(id),
  current_version int NOT NULL DEFAULT 1 CHECK (current_version >= 1),
  cost_snapshot jsonb, settled_at timestamptz, settled_by bigint REFERENCES users(id), settlement jsonb,
  settlement_revision int NOT NULL DEFAULT 0, notes text,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id),
  UNIQUE (shg_id, order_no), UNIQUE (id, shg_id),
  CONSTRAINT ck_order_cost_json CHECK (cost_snapshot IS NULL OR (jsonb_typeof(cost_snapshot)='object' AND cost_snapshot ? 'schema_version')),
  CONSTRAINT ck_order_settle_json CHECK (settlement IS NULL OR (jsonb_typeof(settlement)='object' AND settlement ? 'schema_version')),
  CONSTRAINT ck_order_settled CHECK (settled_at IS NULL OR (settlement IS NOT NULL AND settled_by IS NOT NULL)),
  CONSTRAINT ck_order_confirmed CHECK (status IN ('draft','checked','cancelled') OR confirmed_at IS NOT NULL)
);

-- ===== 4. INVENTORY =====
CREATE TABLE material_lots (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  material_id bigint NOT NULL REFERENCES materials(id), supplier_name text,
  qty_expected numeric(14,4) NOT NULL CHECK (qty_expected >= 0), qty_received numeric(14,4) CHECK (qty_received >= 0),
  unit_cost numeric(12,4) NOT NULL CHECK (unit_cost >= 0),
  status text NOT NULL DEFAULT 'expected' CHECK (status IN ('expected','received','verified','cancelled')),
  available_at timestamptz NOT NULL, eta_source text CHECK (eta_source IN ('supplier','coordinator')), eta_confirmed boolean NOT NULL DEFAULT false,
  received_at timestamptz, verified_at timestamptz, verified_by bigint REFERENCES users(id), notes text,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, material_id),
  CONSTRAINT ck_lot_status CHECK (
    (status IN ('expected','cancelled') AND qty_received IS NULL) OR
    (status = 'received' AND qty_received IS NOT NULL AND received_at IS NOT NULL) OR
    (status = 'verified' AND qty_received IS NOT NULL AND received_at IS NOT NULL AND verified_at IS NOT NULL AND verified_by IS NOT NULL))
);
CREATE TABLE material_reservations (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL, order_id bigint NOT NULL, material_id bigint NOT NULL, lot_id bigint,
  qty_reserved numeric(14,4) NOT NULL CHECK (qty_reserved > 0), qty_released numeric(14,4) NOT NULL DEFAULT 0 CHECK (qty_released >= 0),
  needed_from timestamptz NOT NULL, needed_until timestamptz, is_conditional boolean NOT NULL DEFAULT false,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','fulfilled','released','cancelled')),
  reason text, created_by bigint REFERENCES users(id),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id),
  FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id),
  FOREIGN KEY (lot_id, material_id) REFERENCES material_lots(id, material_id),
  UNIQUE (id, material_id),
  CONSTRAINT ck_res_released CHECK (qty_released <= qty_reserved),
  CONSTRAINT ck_res_window CHECK (needed_until IS NULL OR needed_until > needed_from)
);
CREATE INDEX ix_res_material ON material_reservations (material_id, status, needed_from);

-- ===== 5. WORK =====
CREATE TABLE work_allocations (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL, order_id bigint NOT NULL, member_id bigint NOT NULL, task_id bigint NOT NULL REFERENCES product_tasks(id),
  availability_id bigint NOT NULL, starts_at timestamptz NOT NULL, ends_at timestamptz NOT NULL,
  assigned_qty numeric(14,3) NOT NULL DEFAULT 0 CHECK (assigned_qty >= 0), assigned_hours numeric(5,2) NOT NULL CHECK (assigned_hours > 0),
  pay_method text NOT NULL CHECK (pay_method IN ('unit','hour','task','agreed')),
  pay_rate numeric(12,4) CHECK (pay_rate >= 0), fixed_amount numeric(12,2) CHECK (fixed_amount >= 0),
  pay_agreed_at timestamptz NOT NULL DEFAULT now(), pay_agreed_note text,
  status text NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','active','completed','cancelled')),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id),
  FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id),
  FOREIGN KEY (availability_id, member_id) REFERENCES member_availability(id, member_id),
  CONSTRAINT ck_wa_window CHECK (ends_at > starts_at AND assigned_hours <= extract(epoch FROM (ends_at - starts_at))/3600.0),
  CONSTRAINT ck_wa_pay CHECK ((pay_method IN ('unit','hour') AND pay_rate IS NOT NULL AND fixed_amount IS NULL)
    OR (pay_method IN ('task','agreed') AND fixed_amount IS NOT NULL AND pay_rate IS NULL)),
  CONSTRAINT ex_wa_no_overlap EXCLUDE USING gist (member_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&) WHERE (status <> 'cancelled')
);
CREATE INDEX ix_wa_order ON work_allocations (order_id);
CREATE INDEX ix_wa_avail ON work_allocations (availability_id);

-- ===== 6. PRODUCTION (append-only; void instead of edit) =====
CREATE TABLE production_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  allocation_id bigint NOT NULL REFERENCES work_allocations(id), rework_of_id bigint REFERENCES production_events(id),
  reported_qty numeric(14,3) NOT NULL CHECK (reported_qty >= 0), accepted_qty numeric(14,3) NOT NULL CHECK (accepted_qty >= 0),
  rejected_qty numeric(14,3) NOT NULL CHECK (rejected_qty >= 0), rework_qty numeric(14,3) NOT NULL CHECK (rework_qty >= 0),
  hours_worked numeric(5,2) NOT NULL DEFAULT 0 CHECK (hours_worked >= 0), defect_note text,
  recorded_at timestamptz NOT NULL DEFAULT now(), recorded_by bigint REFERENCES users(id),
  voided_at timestamptz, voided_by bigint REFERENCES users(id), void_reason text,
  CONSTRAINT ck_pe_outcome CHECK (reported_qty = accepted_qty + rejected_qty + rework_qty),
  CONSTRAINT ck_pe_void CHECK ((voided_at IS NULL AND voided_by IS NULL AND void_reason IS NULL)
    OR (voided_at IS NOT NULL AND voided_by IS NOT NULL AND length(btrim(void_reason)) > 0))
);
CREATE INDEX ix_pe_alloc ON production_events (allocation_id);
CREATE INDEX ix_pe_parent ON production_events (rework_of_id);
CREATE TABLE inventory_movements (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lot_id bigint NOT NULL REFERENCES material_lots(id), reservation_id bigint REFERENCES material_reservations(id),
  production_event_id bigint REFERENCES production_events(id),
  type text NOT NULL CHECK (type IN ('consume','waste','adjust','reversal')), qty_delta numeric(14,4) NOT NULL CHECK (qty_delta <> 0),
  reverses_id bigint UNIQUE REFERENCES inventory_movements(id), reason text,
  moved_at timestamptz NOT NULL DEFAULT now(), created_by bigint REFERENCES users(id),
  CONSTRAINT ck_mv_sign CHECK ((type IN ('consume','waste') AND qty_delta < 0) OR (type='reversal' AND qty_delta > 0) OR type='adjust'),
  CONSTRAINT ck_mv_rev CHECK ((type='reversal') = (reverses_id IS NOT NULL))
);
CREATE INDEX ix_mv_lot ON inventory_movements (lot_id);
CREATE INDEX ix_mv_res ON inventory_movements (reservation_id);

-- ===== 7. DISRUPTION, RECOVERY, AI =====
CREATE TABLE disruption_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  order_id bigint NOT NULL REFERENCES orders(id),
  type text NOT NULL CHECK (type IN ('material_delay','material_shortage','member_unavailable','quality_failure','deadline_change','quantity_change','other')),
  source text NOT NULL DEFAULT 'form' CHECK (source IN ('form','ai_extracted')), raw_message text,
  extracted jsonb NOT NULL DEFAULT '{"schema_version":1}', confidence numeric(3,2) CHECK (confidence BETWEEN 0 AND 1),
  affected_member_id bigint REFERENCES members(id), affected_material_id bigint REFERENCES materials(id), affected_lot_id bigint REFERENCES material_lots(id),
  effective_from timestamptz, effective_to timestamptz,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','confirmed','rejected','applied')),
  entered_by bigint REFERENCES users(id), confirmed_by bigint REFERENCES users(id), confirmed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, order_id),
  CONSTRAINT ck_dis_json CHECK (jsonb_typeof(extracted)='object' AND extracted ? 'schema_version'),
  CONSTRAINT ck_dis_conf CHECK (status IN ('pending','rejected') OR (confirmed_by IS NOT NULL AND confirmed_at IS NOT NULL)),
  CONSTRAINT ck_dis_ai CHECK (source <> 'ai_extracted' OR status <> 'applied' OR confirmed_by IS NOT NULL)
);
CREATE TABLE recovery_plans (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  order_id bigint NOT NULL REFERENCES orders(id), disruption_id bigint, label text,
  source_order_version int NOT NULL, input_fingerprint text NOT NULL,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','approved','stale','rejected')),
  created_by bigint REFERENCES users(id), approved_by bigint REFERENCES users(id), approved_at timestamptz,
  idempotency_key text UNIQUE, stale_reason text, reject_reason text,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, order_id),
  FOREIGN KEY (disruption_id, order_id) REFERENCES disruption_events(id, order_id),
  CONSTRAINT ck_plan_approved CHECK (status <> 'approved' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL AND idempotency_key IS NOT NULL))
);
CREATE UNIQUE INDEX uq_one_approved_plan ON recovery_plans (order_id, source_order_version) WHERE status = 'approved';
CREATE TABLE recovery_candidates (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  plan_id bigint NOT NULL REFERENCES recovery_plans(id), label text NOT NULL, rank int,
  scenario_inputs jsonb NOT NULL, assumptions jsonb NOT NULL DEFAULT '{"schema_version":1}', earnings_impact jsonb,
  required_confirmations jsonb NOT NULL DEFAULT '[]',
  max_on_time_qty numeric(14,3) CHECK (max_on_time_qty >= 0), limiting_constraint text, extra_cost numeric(12,2),
  feasibility text NOT NULL CHECK (feasibility IN ('feasible','conditional','infeasible')),
  is_approved boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (plan_id, label),
  CONSTRAINT ck_cand_json CHECK (jsonb_typeof(scenario_inputs)='object' AND scenario_inputs ? 'schema_version' AND assumptions ? 'schema_version'),
  CONSTRAINT ck_cand_approved CHECK (NOT is_approved OR feasibility <> 'infeasible')
);
CREATE UNIQUE INDEX uq_one_approved_candidate ON recovery_candidates (plan_id) WHERE is_approved;
CREATE TABLE ai_tool_calls (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL, order_id bigint, request_id text, tool_name text NOT NULL,
  args jsonb NOT NULL DEFAULT '{}', result_summary jsonb, ok boolean NOT NULL, error text, duration_ms int,
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)
);

-- ===== 8. MONEY & AUDIT =====
CREATE TABLE payments (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL, order_id bigint NOT NULL, party text NOT NULL CHECK (party IN ('member','customer')), member_id bigint,
  kind text NOT NULL CHECK (kind IN ('advance','payment')), amount numeric(12,2) NOT NULL CHECK (amount > 0),
  method text CHECK (method IN ('cash','bank','upi','other')), reference text, paid_at timestamptz NOT NULL,
  recorded_by bigint REFERENCES users(id), notes text, voided_at timestamptz, voided_by bigint REFERENCES users(id), void_reason text,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id),
  FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id),
  CONSTRAINT ck_pay_party CHECK ((party = 'member') = (member_id IS NOT NULL)),
  CONSTRAINT ck_pay_void CHECK ((voided_at IS NULL) = (voided_by IS NULL))
);
CREATE TABLE audit_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  shg_id bigint NOT NULL REFERENCES shgs(id), order_id bigint, actor_id bigint REFERENCES users(id),
  action text NOT NULL, entity_type text, entity_id bigint, resulting_order_version int, reason text,
  old_values jsonb, new_values jsonb, created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)
);
CREATE INDEX ix_audit_order ON audit_events (order_id, created_at);

-- ===== VIEWS (derived, not tables) =====
CREATE VIEW v_lot_balance AS
SELECT l.id, l.material_id, l.status, l.available_at,
       COALESCE(l.qty_received,0) + COALESCE((SELECT SUM(qty_delta) FROM inventory_movements m WHERE m.lot_id = l.id),0) AS balance
FROM material_lots l;
CREATE VIEW v_reservation_balance AS
SELECT r.id, r.order_id, r.material_id, r.status, r.needed_from, r.is_conditional, r.qty_reserved, r.qty_released,
       COALESCE(-(SELECT SUM(qty_delta) FROM inventory_movements m WHERE m.reservation_id = r.id),0) AS qty_consumed,
       r.qty_reserved - r.qty_released - COALESCE(-(SELECT SUM(qty_delta) FROM inventory_movements m WHERE m.reservation_id = r.id),0) AS remaining
FROM material_reservations r;
CREATE VIEW v_order_accepted AS   -- finished-unit output = accepted qty on the FINAL task only, non-voided
SELECT a.order_id, COALESCE(SUM(p.accepted_qty),0) AS accepted_qty
FROM work_allocations a JOIN product_tasks t ON t.id = a.task_id AND t.is_final
JOIN production_events p ON p.allocation_id = a.id AND p.voided_at IS NULL
GROUP BY a.order_id;

-- ===== TRIGGERS & FUNCTIONS =====
CREATE FUNCTION log_audit(p_shg bigint, p_order bigint, p_actor bigint, p_action text, p_type text, p_id bigint,
                          p_ver int, p_reason text, p_old jsonb, p_new jsonb) RETURNS void LANGUAGE sql AS $$
  INSERT INTO audit_events(shg_id, order_id, actor_id, action, entity_type, entity_id, resulting_order_version, reason, old_values, new_values)
  VALUES (p_shg, p_order, p_actor, p_action, p_type, p_id, p_ver, p_reason, p_old, p_new) $$;

CREATE FUNCTION trg_audit_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'audit_events is append-only'; END $$;
CREATE TRIGGER trg_audit_ro BEFORE UPDATE OR DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only();

-- 11. published product config is immutable (version row + all children)
CREATE FUNCTION trg_pv_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.status = 'published' THEN RAISE EXCEPTION 'published product version % cannot be deleted; archive it', OLD.id; END IF;
    RETURN OLD;
  END IF;
  IF OLD.status = 'published' THEN
    IF NEW.status <> 'published' OR (to_jsonb(NEW) - 'archived_at' - 'updated_at') IS DISTINCT FROM (to_jsonb(OLD) - 'archived_at' - 'updated_at') THEN
      RAISE EXCEPTION 'published product version % is immutable (only archived_at may change); create a new version', OLD.id;
    END IF;
  ELSIF NEW.status = 'published' THEN
    IF NOT EXISTS (SELECT 1 FROM product_tasks WHERE product_version_id = NEW.id) THEN RAISE EXCEPTION 'cannot publish: no tasks'; END IF;
    IF (SELECT count(*) FROM product_tasks WHERE product_version_id = NEW.id AND is_final) <> 1 THEN RAISE EXCEPTION 'cannot publish: exactly one final task required'; END IF;
    IF NEW.batch_size IS NULL AND (EXISTS (SELECT 1 FROM bom_items WHERE product_version_id = NEW.id AND basis='batch')
       OR EXISTS (SELECT 1 FROM product_tasks WHERE product_version_id = NEW.id AND duration_basis='per_batch')) THEN
      RAISE EXCEPTION 'cannot publish: batch_size required for batch-based BOM/tasks'; END IF;
    NEW.published_at := COALESCE(NEW.published_at, now());
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_pv_guard BEFORE UPDATE OR DELETE ON product_versions FOR EACH ROW EXECUTE FUNCTION trg_pv_guard();

CREATE FUNCTION trg_children_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE vid bigint;
BEGIN
  FOREACH vid IN ARRAY ARRAY[CASE WHEN TG_OP <> 'INSERT' THEN OLD.product_version_id END, CASE WHEN TG_OP <> 'DELETE' THEN NEW.product_version_id END] LOOP
    IF vid IS NOT NULL AND EXISTS (SELECT 1 FROM product_versions WHERE id = vid AND status = 'published') THEN
      RAISE EXCEPTION '% of published product version % is immutable', TG_TABLE_NAME, vid;
    END IF;
  END LOOP;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER trg_bom_guard BEFORE INSERT OR UPDATE OR DELETE ON bom_items FOR EACH ROW EXECUTE FUNCTION trg_children_guard();
CREATE TRIGGER trg_task_guard BEFORE INSERT OR UPDATE OR DELETE ON product_tasks FOR EACH ROW EXECUTE FUNCTION trg_children_guard();
CREATE TRIGGER trg_qc_guard BEFORE INSERT OR UPDATE OR DELETE ON quality_checks FOR EACH ROW EXECUTE FUNCTION trg_children_guard();

CREATE FUNCTION trg_task_seq() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.predecessor_id IS NOT NULL AND (SELECT seq FROM product_tasks WHERE id = NEW.predecessor_id) >= NEW.seq THEN
    RAISE EXCEPTION 'predecessor must have a lower seq (prevents cycles)'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_task_seq BEFORE INSERT OR UPDATE ON product_tasks FOR EACH ROW EXECUTE FUNCTION trg_task_seq();

CREATE FUNCTION trg_material_unit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.stock_unit <> OLD.stock_unit AND (EXISTS (SELECT 1 FROM bom_items WHERE material_id = OLD.id) OR EXISTS (SELECT 1 FROM material_lots WHERE material_id = OLD.id)) THEN
    RAISE EXCEPTION 'stock_unit is immutable once the material is used'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_material_unit BEFORE UPDATE ON materials FOR EACH ROW EXECUTE FUNCTION trg_material_unit();

CREATE FUNCTION trg_order_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NOT EXISTS (SELECT 1 FROM product_versions WHERE id = NEW.product_version_id AND status='published') THEN
      RAISE EXCEPTION 'orders must reference a published product version'; END IF;
  ELSIF NEW.product_version_id <> OLD.product_version_id AND OLD.status <> 'draft' THEN
    RAISE EXCEPTION 'product version of a non-draft order cannot change';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_order_guard BEFORE INSERT OR UPDATE ON orders FOR EACH ROW EXECUTE FUNCTION trg_order_guard();

-- 3. allocation: task consistency, confirmed window, containment, capacity (locks the availability row)
CREATE FUNCTION trg_alloc_checks() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE o orders%ROWTYPE; t product_tasks%ROWTYPE; a member_availability%ROWTYPE; used numeric;
BEGIN
  SELECT * INTO o FROM orders WHERE id = NEW.order_id;
  IF o.settled_at IS NOT NULL THEN RAISE EXCEPTION 'order % is settled; reopen settlement first', o.id; END IF;
  SELECT * INTO t FROM product_tasks WHERE id = NEW.task_id;
  IF t.product_version_id <> o.product_version_id THEN RAISE EXCEPTION 'task does not belong to the order''s product version'; END IF;
  IF t.kind = 'passive' THEN RAISE EXCEPTION 'passive tasks take no labour allocation'; END IF;
  IF NEW.status = 'cancelled' THEN RETURN NEW; END IF;
  SELECT * INTO a FROM member_availability WHERE id = NEW.availability_id FOR UPDATE;
  IF a.status <> 'confirmed' THEN RAISE EXCEPTION 'availability window % is not confirmed', a.id; END IF;
  IF NEW.starts_at < a.start_at OR NEW.ends_at > a.end_at THEN RAISE EXCEPTION 'allocation lies outside its availability window'; END IF;
  SELECT COALESCE(SUM(assigned_hours),0) INTO used FROM work_allocations
   WHERE availability_id = NEW.availability_id AND status <> 'cancelled' AND id <> NEW.id;
  IF used + NEW.assigned_hours > a.hours THEN
    RAISE EXCEPTION 'capacity exceeded: window has % h, already % h, requested % h', a.hours, used, NEW.assigned_hours; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_alloc_checks BEFORE INSERT OR UPDATE ON work_allocations FOR EACH ROW EXECUTE FUNCTION trg_alloc_checks();

-- 7. production events: rework backlog, append-only, void reverses inventory
CREATE FUNCTION trg_pe_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE al work_allocations%ROWTYPE; o orders%ROWTYPE; par production_events%ROWTYPE; par_order bigint; used numeric;
BEGIN
  IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'production_events is append-only; void instead'; END IF;
  SELECT * INTO al FROM work_allocations WHERE id = NEW.allocation_id;
  SELECT * INTO o FROM orders WHERE id = al.order_id;
  IF o.settled_at IS NOT NULL THEN RAISE EXCEPTION 'order % is settled; reopen settlement first', o.id; END IF;
  IF TG_OP = 'INSERT' THEN
    IF NEW.rework_of_id IS NOT NULL THEN
      SELECT * INTO par FROM production_events WHERE id = NEW.rework_of_id FOR UPDATE;
      IF par.voided_at IS NOT NULL THEN RAISE EXCEPTION 'cannot rework a voided event'; END IF;
      SELECT order_id INTO par_order FROM work_allocations WHERE id = par.allocation_id;
      IF par_order <> al.order_id THEN RAISE EXCEPTION 'rework must belong to the same order'; END IF;
      SELECT COALESCE(SUM(reported_qty),0) INTO used FROM production_events WHERE rework_of_id = par.id AND voided_at IS NULL;
      IF used + NEW.reported_qty > par.rework_qty THEN
        RAISE EXCEPTION 'rework exceeds backlog: parent rework_qty %, already reworked %, now %', par.rework_qty, used, NEW.reported_qty; END IF;
    END IF;
    IF NEW.voided_at IS NOT NULL THEN RAISE EXCEPTION 'insert events un-voided'; END IF;
    RETURN NEW;
  END IF;
  IF (to_jsonb(NEW) - 'voided_at' - 'voided_by' - 'void_reason') IS DISTINCT FROM (to_jsonb(OLD) - 'voided_at' - 'voided_by' - 'void_reason') THEN
    RAISE EXCEPTION 'production_events is append-only; only voiding is allowed'; END IF;
  IF OLD.voided_at IS NOT NULL THEN RAISE EXCEPTION 'event already voided'; END IF;
  IF NEW.voided_at IS NOT NULL THEN
    IF EXISTS (SELECT 1 FROM production_events WHERE rework_of_id = NEW.id AND voided_at IS NULL) THEN
      RAISE EXCEPTION 'void rework events of % first', NEW.id; END IF;
    INSERT INTO inventory_movements(lot_id, reservation_id, production_event_id, type, qty_delta, reverses_id, reason, created_by)
    SELECT m.lot_id, m.reservation_id, m.production_event_id, 'reversal', -m.qty_delta, m.id, 'void of production event ' || NEW.id, NEW.voided_by
      FROM inventory_movements m
     WHERE m.production_event_id = NEW.id AND m.type IN ('consume','waste')
       AND NOT EXISTS (SELECT 1 FROM inventory_movements r WHERE r.reverses_id = m.id);
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_pe_guard BEFORE INSERT OR UPDATE OR DELETE ON production_events FOR EACH ROW EXECUTE FUNCTION trg_pe_guard();

-- inventory ledger guard: append-only, verified lots only, balance >= 0, reservation cap, reversal integrity
CREATE FUNCTION trg_mv_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE l material_lots%ROWTYPE; r material_reservations%ROWTYPE; orig inventory_movements%ROWTYPE; bal numeric; consumed numeric;
BEGIN
  IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'inventory_movements is append-only'; END IF;
  SELECT * INTO l FROM material_lots WHERE id = NEW.lot_id FOR UPDATE;
  IF l.status <> 'verified' THEN RAISE EXCEPTION 'only verified lots can have movements (lot % is %)', l.id, l.status; END IF;
  bal := l.qty_received + COALESCE((SELECT SUM(qty_delta) FROM inventory_movements WHERE lot_id = l.id),0) + NEW.qty_delta;
  IF bal < 0 THEN RAISE EXCEPTION 'lot % would go negative (%)', l.id, bal; END IF;
  IF NEW.type = 'reversal' THEN
    SELECT * INTO orig FROM inventory_movements WHERE id = NEW.reverses_id;
    IF orig.lot_id <> NEW.lot_id OR orig.qty_delta <> -NEW.qty_delta OR orig.type NOT IN ('consume','waste') THEN
      RAISE EXCEPTION 'reversal must exactly negate a consume/waste movement on the same lot'; END IF;
  END IF;
  IF NEW.reservation_id IS NOT NULL THEN
    SELECT * INTO r FROM material_reservations WHERE id = NEW.reservation_id FOR UPDATE;
    IF r.material_id <> l.material_id THEN RAISE EXCEPTION 'reservation and lot are for different materials'; END IF;
    consumed := -(COALESCE((SELECT SUM(qty_delta) FROM inventory_movements WHERE reservation_id = r.id),0) + NEW.qty_delta);
    IF consumed + r.qty_released > r.qty_reserved THEN
      RAISE EXCEPTION 'reservation % exceeded: reserved %, released %, consumed would be %', r.id, r.qty_reserved, r.qty_released, consumed; END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_mv_guard BEFORE INSERT OR UPDATE OR DELETE ON inventory_movements FOR EACH ROW EXECUTE FUNCTION trg_mv_guard();

CREATE FUNCTION trg_res_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE consumed numeric;
BEGIN
  SELECT COALESCE(-SUM(qty_delta),0) INTO consumed FROM inventory_movements WHERE reservation_id = NEW.id;
  IF consumed + NEW.qty_released > NEW.qty_reserved THEN
    RAISE EXCEPTION 'reservation % over-released: consumed % + released % > reserved %', NEW.id, consumed, NEW.qty_released, NEW.qty_reserved; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_res_guard BEFORE UPDATE ON material_reservations FOR EACH ROW EXECUTE FUNCTION trg_res_guard();

-- 1/2. time-aware reservation. Serialises per material; firm reservations count verified stock only,
-- conditional ones may also count expected (unverified) lots. Checks every demand checkpoint >= needed_from.
CREATE FUNCTION material_supply_at(p_material bigint, p_t timestamptz, p_incl_expected boolean) RETURNS numeric LANGUAGE sql STABLE AS $$
  SELECT COALESCE(SUM(CASE WHEN l.status = 'verified' THEN b.balance WHEN l.status = 'expected' AND p_incl_expected THEN l.qty_expected ELSE 0 END),0)
    FROM material_lots l JOIN v_lot_balance b ON b.id = l.id
   WHERE l.material_id = p_material AND l.available_at <= p_t AND l.status IN ('verified','expected') $$;
CREATE FUNCTION material_demand_at(p_material bigint, p_t timestamptz, p_firm_only boolean) RETURNS numeric LANGUAGE sql STABLE AS $$
  SELECT COALESCE(SUM(remaining),0) FROM v_reservation_balance
   WHERE material_id = p_material AND status = 'active' AND needed_from <= p_t AND (NOT p_firm_only OR NOT is_conditional) $$;
CREATE FUNCTION reserve_material(p_order bigint, p_material bigint, p_qty numeric, p_from timestamptz, p_until timestamptz,
                                 p_conditional boolean, p_user bigint) RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE o orders%ROWTYPE; m materials%ROWTYPE; chk timestamptz; rid bigint;
BEGIN
  SELECT * INTO m FROM materials WHERE id = p_material FOR UPDATE;           -- per-material mutex
  SELECT * INTO o FROM orders WHERE id = p_order;
  IF m.shg_id <> o.shg_id THEN RAISE EXCEPTION 'material and order belong to different SHGs'; END IF;
  INSERT INTO material_reservations(shg_id, order_id, material_id, qty_reserved, needed_from, needed_until, is_conditional, created_by)
  VALUES (o.shg_id, p_order, p_material, p_qty, p_from, p_until, p_conditional, p_user) RETURNING id INTO rid;
  FOR chk IN SELECT DISTINCT needed_from FROM material_reservations
              WHERE material_id = p_material AND status = 'active' AND needed_from >= p_from ORDER BY 1 LOOP
    IF material_demand_at(p_material, chk, NOT p_conditional) > material_supply_at(p_material, chk, p_conditional) THEN
      RAISE EXCEPTION 'insufficient % stock at %: demand % > supply %', m.name, chk,
        material_demand_at(p_material, chk, NOT p_conditional), material_supply_at(p_material, chk, p_conditional);
    END IF;
  END LOOP;
  RETURN rid;
END $$;

-- 8. atomic approval. CALLER MUST, in the same transaction: lock the affected availability rows / lots / reservations
-- (ORDER BY id, FOR UPDATE), recompute the canonical fingerprint, and pass it as p_fingerprint.
-- This function locks the order row (serialises approvals per order) and does the state transition atomically.
-- Returns 'approved' | 'stale' (stale = plan marked stale and COMMITTED so the UI can ask to recalculate).
CREATE FUNCTION approve_recovery_plan(p_plan bigint, p_candidate bigint, p_user bigint, p_key text,
                                      p_fingerprint text, p_confirmed boolean DEFAULT false) RETURNS text LANGUAGE plpgsql AS $$
DECLARE pl recovery_plans%ROWTYPE; o orders%ROWTYPE; c recovery_candidates%ROWTYPE; oid bigint;
BEGIN
  SELECT order_id INTO oid FROM recovery_plans WHERE id = p_plan;
  IF oid IS NULL THEN RAISE EXCEPTION 'plan % not found', p_plan; END IF;
  SELECT * INTO o FROM orders WHERE id = oid FOR UPDATE;
  SELECT * INTO pl FROM recovery_plans WHERE id = p_plan FOR UPDATE;
  IF pl.status = 'approved' AND pl.idempotency_key = p_key THEN RETURN 'approved'; END IF;   -- idempotent replay
  IF pl.status <> 'open' THEN RAISE EXCEPTION 'plan % is %, cannot approve', p_plan, pl.status; END IF;
  IF pl.source_order_version <> o.current_version OR pl.input_fingerprint <> p_fingerprint THEN
    UPDATE recovery_plans SET status = 'stale', stale_reason = CASE WHEN pl.source_order_version <> o.current_version
      THEN 'order version changed' ELSE 'shared resources changed' END WHERE id = p_plan;
    RETURN 'stale';
  END IF;
  SELECT * INTO c FROM recovery_candidates WHERE id = p_candidate AND plan_id = p_plan;
  IF NOT FOUND THEN RAISE EXCEPTION 'candidate % is not part of plan %', p_candidate, p_plan; END IF;
  IF c.feasibility = 'infeasible' THEN RAISE EXCEPTION 'infeasible candidates cannot be approved'; END IF;
  IF c.feasibility = 'conditional' AND NOT p_confirmed THEN RAISE EXCEPTION 'conditional candidate requires explicit confirmation of: %', c.required_confirmations; END IF;
  UPDATE recovery_candidates SET is_approved = true WHERE id = p_candidate;
  UPDATE recovery_plans SET status = 'approved', approved_by = p_user, approved_at = now(), idempotency_key = p_key WHERE id = p_plan;
  UPDATE recovery_plans SET status = 'stale', stale_reason = 'superseded by approved plan ' || p_plan WHERE order_id = oid AND status = 'open' AND id <> p_plan;
  UPDATE orders SET current_version = current_version + 1 WHERE id = oid;
  PERFORM log_audit(o.shg_id, oid, p_user, 'recovery_plan.approved', 'recovery_plan', p_plan, o.current_version + 1, NULL,
                    jsonb_build_object('order_version', o.current_version), jsonb_build_object('candidate_id', p_candidate, 'confirmed', p_confirmed));
  RETURN 'approved';
END $$;

-- 6. finalised reconciliation + authorised correction (live earnings stay computed)
CREATE FUNCTION settle_order(p_order bigint, p_settlement jsonb, p_user bigint) RETURNS void LANGUAGE plpgsql AS $$
DECLARE o orders%ROWTYPE;
BEGIN
  SELECT * INTO o FROM orders WHERE id = p_order FOR UPDATE;
  IF o.settled_at IS NOT NULL THEN RAISE EXCEPTION 'order already settled; reopen first'; END IF;
  UPDATE orders SET settlement = p_settlement, settled_at = now(), settled_by = p_user, settlement_revision = settlement_revision + 1 WHERE id = p_order;
  PERFORM log_audit(o.shg_id, p_order, p_user, 'order.settled', 'order', p_order, NULL, NULL, o.settlement, p_settlement);
END $$;
CREATE FUNCTION reopen_settlement(p_order bigint, p_reason text, p_user bigint) RETURNS void LANGUAGE plpgsql AS $$
DECLARE o orders%ROWTYPE;
BEGIN
  IF p_reason IS NULL OR length(btrim(p_reason)) = 0 THEN RAISE EXCEPTION 'a reason is required to reopen a settlement'; END IF;
  SELECT * INTO o FROM orders WHERE id = p_order FOR UPDATE;
  IF o.settled_at IS NULL THEN RAISE EXCEPTION 'order is not settled'; END IF;
  UPDATE orders SET settled_at = NULL, settled_by = NULL WHERE id = p_order;   -- last settlement JSON kept until re-settled
  PERFORM log_audit(o.shg_id, p_order, p_user, 'order.settlement_reopened', 'order', p_order, NULL, p_reason, o.settlement, NULL);
END $$;

-- updated_at triggers
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['shgs','users','members','member_availability','products','product_versions','materials','bom_items','product_tasks',
    'quality_checks','orders','material_lots','material_reservations','work_allocations','disruption_events','recovery_plans','recovery_candidates','payments'] LOOP
    EXECUTE format('CREATE TRIGGER trg_%s_upd BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t, t);
  END LOOP; END $$;
