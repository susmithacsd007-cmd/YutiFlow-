-- SQLite Stage 10 schema extracted from sqlite_schema. Contains schema only.
-- Read this alongside the original migration scripts before using it to rebuild a database.
PRAGMA foreign_keys = ON;

CREATE TABLE shgs (
  id INTEGER PRIMARY KEY,
  name text NOT NULL, registration_no text, village text, district text, state text,
  preferred_language text NOT NULL DEFAULT 'en', timezone text NOT NULL DEFAULT 'Asia/Kolkata',
  currency TEXT NOT NULL DEFAULT 'INR',
  working_hours_per_day NUMERIC NOT NULL DEFAULT 8 CHECK (working_hours_per_day > 0 AND working_hours_per_day <= 24),
  settings TEXT NOT NULL DEFAULT '{"schema_version":1}' CHECK (settings IS NULL OR json_valid(settings)),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  CONSTRAINT ck_shgs_settings CHECK (json_type(settings)='object' AND json_type(settings, '$.schema_version') IS NOT NULL)
);

CREATE TABLE users (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id), full_name text NOT NULL, email text NOT NULL, phone text,
  password_hash text NOT NULL, role text NOT NULL DEFAULT 'coordinator' CHECK (role IN ('coordinator','viewer')),
  last_login_at TEXT, archived_at TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (id, shg_id)
);

CREATE UNIQUE INDEX uq_users_email ON users (lower(email));

CREATE TABLE members (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id), name text NOT NULL, phone text, joined_on TEXT, notes text,
  archived_at TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), work_mode TEXT
  CHECK (work_mode IN ('home','centre','hybrid')),
  UNIQUE (id, shg_id)
);

CREATE TABLE member_skills (
  id INTEGER PRIMARY KEY,
  member_id INTEGER NOT NULL REFERENCES members(id), skill_name text NOT NULL,
  proficiency text CHECK (proficiency IN ('basic','skilled','expert')),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE UNIQUE INDEX uq_member_skill ON member_skills (member_id, lower(skill_name));

CREATE TABLE member_availability (
  id INTEGER PRIMARY KEY,
  member_id INTEGER NOT NULL REFERENCES members(id),
  start_at TEXT NOT NULL, end_at TEXT NOT NULL, hours NUMERIC NOT NULL,
  status text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','confirmed','cancelled')),
  confirmed_by INTEGER REFERENCES users(id), confirmed_at TEXT, note text,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (id, member_id),
  CONSTRAINT ck_av_window CHECK (COALESCE(unixepoch(end_at,'subsec') > unixepoch(start_at,'subsec'),0)),
  CONSTRAINT ck_av_hours CHECK (hours > 0 AND hours <= (unixepoch(end_at,'subsec') - unixepoch(start_at,'subsec'))/3600.0),
  CONSTRAINT ck_av_confirmed CHECK (status <> 'confirmed' OR (confirmed_by IS NOT NULL AND confirmed_at IS NOT NULL))
);

CREATE TABLE products (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id), name text NOT NULL, category text, description text,
  archived_at TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (id, shg_id)
);

CREATE UNIQUE INDEX uq_products_name ON products (shg_id, lower(name));

CREATE TABLE product_versions (
  id INTEGER PRIMARY KEY,
  product_id INTEGER NOT NULL, shg_id INTEGER NOT NULL, version_no INTEGER NOT NULL CHECK (version_no >= 1),
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published')),
  finished_unit text NOT NULL, batch_size NUMERIC CHECK (batch_size > 0),
  packaging_per_unit NUMERIC NOT NULL DEFAULT 0 CHECK (packaging_per_unit >= 0),
  overhead_per_unit NUMERIC NOT NULL DEFAULT 0 CHECK (overhead_per_unit >= 0),
  overhead_per_order NUMERIC NOT NULL DEFAULT 0 CHECK (overhead_per_order >= 0),
  target_margin NUMERIC NOT NULL CHECK (target_margin >= 0),
  pricing_method text NOT NULL DEFAULT 'margin' CHECK (pricing_method IN ('margin','markup')),
  change_note text, published_at TEXT, published_by INTEGER REFERENCES users(id), archived_at TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), variant_id INTEGER REFERENCES product_variants(id),
  FOREIGN KEY (product_id, shg_id) REFERENCES products(id, shg_id),
  UNIQUE (product_id, version_no), UNIQUE (id, shg_id),
  CONSTRAINT ck_pv_margin CHECK (pricing_method = 'markup' OR target_margin < 1),
  CONSTRAINT ck_pv_published CHECK (status = 'draft' OR published_at IS NOT NULL)
);

CREATE TABLE materials (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id), name text NOT NULL, category text, stock_unit text NOT NULL,
  archived_at TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (id, shg_id)
);

CREATE UNIQUE INDEX uq_materials_name ON materials (shg_id, lower(name));

CREATE TABLE bom_items (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL, product_version_id INTEGER NOT NULL, material_id INTEGER NOT NULL,
  qty_per_basis NUMERIC NOT NULL CHECK (qty_per_basis > 0),
  basis text NOT NULL DEFAULT 'unit' CHECK (basis IN ('unit','batch')),
  waste_factor NUMERIC NOT NULL DEFAULT 0 CHECK (waste_factor >= 0),
  unit_cost NUMERIC NOT NULL CHECK (unit_cost >= 0),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id),
  FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id),
  UNIQUE (product_version_id, material_id)
);

CREATE TABLE product_tasks (
  id INTEGER PRIMARY KEY,
  product_version_id INTEGER NOT NULL REFERENCES product_versions(id), name text NOT NULL, seq INTEGER NOT NULL CHECK (seq > 0),
  predecessor_id INTEGER, kind text NOT NULL DEFAULT 'active' CHECK (kind IN ('active','passive')),
  duration_basis text NOT NULL CHECK (duration_basis IN ('per_unit','per_batch','fixed')),
  setup_hours NUMERIC NOT NULL DEFAULT 0 CHECK (setup_hours >= 0),
  hours_per_unit NUMERIC, hours_per_batch NUMERIC, fixed_duration_hours NUMERIC,
  min_lag_hours NUMERIC NOT NULL DEFAULT 0 CHECK (min_lag_hours >= 0),
  required_skill text, is_final INTEGER NOT NULL DEFAULT 0 CHECK (is_final IN (0,1)),
  default_pay_method text CHECK (default_pay_method IN ('unit','hour','task','agreed')),
  default_pay_rate NUMERIC CHECK (default_pay_rate >= 0), default_fixed_amount NUMERIC CHECK (default_fixed_amount >= 0),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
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
  id INTEGER PRIMARY KEY,
  product_version_id INTEGER NOT NULL REFERENCES product_versions(id), name text NOT NULL, rule_text text NOT NULL,
  rework_task_id INTEGER,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (product_version_id, name),
  FOREIGN KEY (rework_task_id, product_version_id) REFERENCES product_tasks(id, product_version_id)
);

CREATE TABLE orders (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id), product_version_id INTEGER NOT NULL,
  order_no text NOT NULL, customer_name text NOT NULL, customer_contact text, delivery_terms text, delivery_location text,
  quantity NUMERIC NOT NULL CHECK (quantity > 0), offered_unit_price NUMERIC NOT NULL CHECK (offered_unit_price >= 0),
  due_at TEXT NOT NULL,
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','checked','confirmed','in_production','ready','delivered','closed','cancelled')),
  price_override_reason text, confirmed_at TEXT, confirmed_by INTEGER REFERENCES users(id),
  current_version INTEGER NOT NULL DEFAULT 1 CHECK (current_version >= 1),
  cost_snapshot TEXT CHECK (cost_snapshot IS NULL OR json_valid(cost_snapshot)), settled_at TEXT, settled_by INTEGER REFERENCES users(id), settlement TEXT CHECK (settlement IS NULL OR json_valid(settlement)),
  settlement_revision INTEGER NOT NULL DEFAULT 0, notes text,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id),
  UNIQUE (shg_id, order_no), UNIQUE (id, shg_id),
  CONSTRAINT ck_order_cost_json CHECK (cost_snapshot IS NULL OR (json_type(cost_snapshot)='object' AND json_type(cost_snapshot, '$.schema_version') IS NOT NULL)),
  CONSTRAINT ck_order_settle_json CHECK (settlement IS NULL OR (json_type(settlement)='object' AND json_type(settlement, '$.schema_version') IS NOT NULL)),
  CONSTRAINT ck_order_settled CHECK (settled_at IS NULL OR (settlement IS NOT NULL AND settled_by IS NOT NULL)),
  CONSTRAINT ck_order_confirmed CHECK (status IN ('draft','checked','cancelled') OR confirmed_at IS NOT NULL)
);

CREATE TABLE material_lots (
  id INTEGER PRIMARY KEY,
  material_id INTEGER NOT NULL REFERENCES materials(id), supplier_name text,
  qty_expected NUMERIC NOT NULL CHECK (qty_expected >= 0), qty_received NUMERIC CHECK (qty_received >= 0),
  unit_cost NUMERIC NOT NULL CHECK (unit_cost >= 0),
  status text NOT NULL DEFAULT 'expected' CHECK (status IN ('expected','received','verified','cancelled')),
  available_at TEXT NOT NULL, eta_source text CHECK (eta_source IN ('supplier','coordinator')), eta_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (eta_confirmed IN (0,1)),
  received_at TEXT, verified_at TEXT, verified_by INTEGER REFERENCES users(id), notes text,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (id, material_id),
  CONSTRAINT ck_lot_status CHECK (
    (status IN ('expected','cancelled') AND qty_received IS NULL) OR
    (status = 'received' AND qty_received IS NOT NULL AND received_at IS NOT NULL) OR
    (status = 'verified' AND qty_received IS NOT NULL AND received_at IS NOT NULL AND verified_at IS NOT NULL AND verified_by IS NOT NULL))
);

CREATE TABLE material_reservations (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL, order_id INTEGER NOT NULL, material_id INTEGER NOT NULL, lot_id INTEGER,
  qty_reserved NUMERIC NOT NULL CHECK (qty_reserved > 0), qty_released NUMERIC NOT NULL DEFAULT 0 CHECK (qty_released >= 0),
  needed_from TEXT NOT NULL, needed_until TEXT, is_conditional INTEGER NOT NULL DEFAULT 0 CHECK (is_conditional IN (0,1)),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','fulfilled','released','cancelled')),
  reason text, created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id),
  FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id),
  FOREIGN KEY (lot_id, material_id) REFERENCES material_lots(id, material_id),
  UNIQUE (id, material_id),
  CONSTRAINT ck_res_released CHECK (qty_released <= qty_reserved),
  CONSTRAINT ck_res_window CHECK (needed_until IS NULL OR COALESCE(unixepoch(needed_until,'subsec') > unixepoch(needed_from,'subsec'),0))
);

CREATE INDEX ix_res_material ON material_reservations (material_id, status, needed_from);

CREATE TABLE work_allocations (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL, order_id INTEGER NOT NULL, member_id INTEGER NOT NULL, task_id INTEGER NOT NULL REFERENCES product_tasks(id),
  availability_id INTEGER NOT NULL, starts_at TEXT NOT NULL, ends_at TEXT NOT NULL,
  assigned_qty NUMERIC NOT NULL DEFAULT 0 CHECK (assigned_qty >= 0), assigned_hours NUMERIC NOT NULL CHECK (assigned_hours > 0),
  pay_method text NOT NULL CHECK (pay_method IN ('unit','hour','task','agreed')),
  pay_rate NUMERIC CHECK (pay_rate >= 0), fixed_amount NUMERIC CHECK (fixed_amount >= 0),
  pay_agreed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), pay_agreed_note text,
  status text NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','active','completed','cancelled')),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), handover_due_at TEXT
  CHECK (handover_due_at IS NULL OR unixepoch(handover_due_at) >= unixepoch(ends_at)),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id),
  FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id),
  FOREIGN KEY (availability_id, member_id) REFERENCES member_availability(id, member_id),
  CONSTRAINT ck_wa_window CHECK (COALESCE(unixepoch(ends_at,'subsec') > unixepoch(starts_at,'subsec'),0) AND assigned_hours <= (unixepoch(ends_at,'subsec') - unixepoch(starts_at,'subsec'))/3600.0),
  CONSTRAINT ck_wa_pay CHECK ((pay_method IN ('unit','hour') AND pay_rate IS NOT NULL AND fixed_amount IS NULL)
    OR (pay_method IN ('task','agreed') AND fixed_amount IS NOT NULL AND pay_rate IS NULL))
);

CREATE INDEX ix_wa_order ON work_allocations (order_id);

CREATE INDEX ix_wa_avail ON work_allocations (availability_id);

CREATE TABLE production_events (
  id INTEGER PRIMARY KEY,
  allocation_id INTEGER NOT NULL REFERENCES work_allocations(id), rework_of_id INTEGER REFERENCES production_events(id),
  reported_qty NUMERIC NOT NULL CHECK (reported_qty >= 0), accepted_qty NUMERIC NOT NULL CHECK (accepted_qty >= 0),
  rejected_qty NUMERIC NOT NULL CHECK (rejected_qty >= 0), rework_qty NUMERIC NOT NULL CHECK (rework_qty >= 0),
  hours_worked NUMERIC NOT NULL DEFAULT 0 CHECK (hours_worked >= 0), defect_note text,
  recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), recorded_by INTEGER REFERENCES users(id),
  voided_at TEXT, voided_by INTEGER REFERENCES users(id), void_reason text,
  CONSTRAINT ck_pe_outcome CHECK (round(reported_qty - accepted_qty - rejected_qty - rework_qty, 9) = 0),
  CONSTRAINT ck_pe_void CHECK ((voided_at IS NULL AND voided_by IS NULL AND void_reason IS NULL)
    OR (voided_at IS NOT NULL AND voided_by IS NOT NULL AND COALESCE(length(trim(void_reason)),0) > 0))
);

CREATE INDEX ix_pe_alloc ON production_events (allocation_id);

CREATE INDEX ix_pe_parent ON production_events (rework_of_id);

CREATE TABLE inventory_movements (
  id INTEGER PRIMARY KEY,
  lot_id INTEGER NOT NULL REFERENCES material_lots(id), reservation_id INTEGER REFERENCES material_reservations(id),
  production_event_id INTEGER REFERENCES production_events(id),
  type text NOT NULL CHECK (type IN ('consume','waste','adjust','reversal')), qty_delta NUMERIC NOT NULL CHECK (qty_delta <> 0),
  reverses_id INTEGER UNIQUE REFERENCES inventory_movements(id), reason text,
  moved_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), created_by INTEGER REFERENCES users(id),
  CONSTRAINT ck_mv_sign CHECK ((type IN ('consume','waste') AND qty_delta < 0) OR (type='reversal' AND qty_delta > 0) OR type='adjust'),
  CONSTRAINT ck_mv_rev CHECK ((type='reversal') = (reverses_id IS NOT NULL))
);

CREATE INDEX ix_mv_lot ON inventory_movements (lot_id);

CREATE INDEX ix_mv_res ON inventory_movements (reservation_id);

CREATE TABLE disruption_events (
  id INTEGER PRIMARY KEY,
  order_id INTEGER NOT NULL REFERENCES orders(id),
  type text NOT NULL CHECK (type IN ('material_delay','material_shortage','member_unavailable','quality_failure','deadline_change','quantity_change','other')),
  source text NOT NULL DEFAULT 'form' CHECK (source IN ('form','ai_extracted')), raw_message text,
  extracted TEXT NOT NULL DEFAULT '{"schema_version":1}' CHECK (extracted IS NULL OR json_valid(extracted)), confidence NUMERIC CHECK (confidence BETWEEN 0 AND 1),
  affected_member_id INTEGER REFERENCES members(id), affected_material_id INTEGER REFERENCES materials(id), affected_lot_id INTEGER REFERENCES material_lots(id),
  effective_from TEXT, effective_to TEXT,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','confirmed','rejected','applied')),
  entered_by INTEGER REFERENCES users(id), confirmed_by INTEGER REFERENCES users(id), confirmed_at TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (id, order_id),
  CONSTRAINT ck_dis_json CHECK (json_type(extracted)='object' AND json_type(extracted, '$.schema_version') IS NOT NULL),
  CONSTRAINT ck_dis_conf CHECK (status IN ('pending','rejected') OR (confirmed_by IS NOT NULL AND confirmed_at IS NOT NULL)),
  CONSTRAINT ck_dis_ai CHECK (source <> 'ai_extracted' OR status <> 'applied' OR confirmed_by IS NOT NULL)
);

CREATE TABLE recovery_plans (
  id INTEGER PRIMARY KEY,
  order_id INTEGER NOT NULL REFERENCES orders(id), disruption_id INTEGER, label text,
  source_order_version INTEGER NOT NULL, input_fingerprint text NOT NULL,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','approved','stale','rejected')),
  created_by INTEGER REFERENCES users(id), approved_by INTEGER REFERENCES users(id), approved_at TEXT,
  idempotency_key text UNIQUE, stale_reason text, reject_reason text,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (id, order_id),
  FOREIGN KEY (disruption_id, order_id) REFERENCES disruption_events(id, order_id),
  CONSTRAINT ck_plan_approved CHECK (status <> 'approved' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL AND idempotency_key IS NOT NULL))
);

CREATE UNIQUE INDEX uq_one_approved_plan ON recovery_plans (order_id, source_order_version) WHERE status = 'approved';

CREATE TABLE recovery_candidates (
  id INTEGER PRIMARY KEY,
  plan_id INTEGER NOT NULL REFERENCES recovery_plans(id), label text NOT NULL, rank INTEGER,
  scenario_inputs TEXT NOT NULL CHECK (scenario_inputs IS NULL OR json_valid(scenario_inputs)), assumptions TEXT NOT NULL DEFAULT '{"schema_version":1}' CHECK (assumptions IS NULL OR json_valid(assumptions)), earnings_impact TEXT CHECK (earnings_impact IS NULL OR json_valid(earnings_impact)),
  required_confirmations TEXT NOT NULL DEFAULT '[]' CHECK (required_confirmations IS NULL OR json_valid(required_confirmations)),
  max_on_time_qty NUMERIC CHECK (max_on_time_qty >= 0), limiting_constraint text, extra_cost NUMERIC,
  feasibility text NOT NULL CHECK (feasibility IN ('feasible','conditional','infeasible')),
  is_approved INTEGER NOT NULL DEFAULT 0 CHECK (is_approved IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (plan_id, label),
  CONSTRAINT ck_cand_json CHECK (json_type(scenario_inputs)='object' AND json_type(scenario_inputs, '$.schema_version') IS NOT NULL AND json_type(assumptions, '$.schema_version') IS NOT NULL),
  CONSTRAINT ck_cand_approved CHECK (NOT is_approved OR feasibility <> 'infeasible')
);

CREATE UNIQUE INDEX uq_one_approved_candidate ON recovery_candidates (plan_id) WHERE is_approved;

CREATE TABLE ai_tool_calls (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL, order_id INTEGER, request_id text, tool_name text NOT NULL,
  args TEXT NOT NULL DEFAULT '{}' CHECK (args IS NULL OR json_valid(args)), result_summary TEXT CHECK (result_summary IS NULL OR json_valid(result_summary)), ok INTEGER NOT NULL CHECK (ok IN (0,1)), error text, duration_ms INTEGER,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)
);

CREATE TABLE payments (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL, order_id INTEGER NOT NULL, party text NOT NULL CHECK (party IN ('member','customer')), member_id INTEGER,
  kind text NOT NULL CHECK (kind IN ('advance','payment')), amount NUMERIC NOT NULL CHECK (amount > 0),
  method text CHECK (method IN ('cash','bank','upi','other')), reference text, paid_at TEXT NOT NULL,
  recorded_by INTEGER REFERENCES users(id), notes text, voided_at TEXT, voided_by INTEGER REFERENCES users(id), void_reason text,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), settlement_id INTEGER REFERENCES settlement_revisions(id),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id),
  FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id),
  CONSTRAINT ck_pay_party CHECK ((party = 'member') = (member_id IS NOT NULL)),
  CONSTRAINT ck_pay_void CHECK ((voided_at IS NULL) = (voided_by IS NULL))
);

CREATE TABLE audit_events (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id), order_id INTEGER, actor_id INTEGER REFERENCES users(id),
  action text NOT NULL, entity_type text, entity_id INTEGER, resulting_order_version INTEGER, reason text,
  old_values TEXT CHECK (old_values IS NULL OR json_valid(old_values)), new_values TEXT CHECK (new_values IS NULL OR json_valid(new_values)), created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)
);

CREATE INDEX ix_audit_order ON audit_events (order_id, created_at);

CREATE VIEW v_lot_balance AS
SELECT l.id, l.material_id, l.status, l.available_at,
       COALESCE(l.qty_received,0) + COALESCE((SELECT SUM(qty_delta) FROM inventory_movements m WHERE m.lot_id = l.id),0) AS balance
FROM material_lots l;

CREATE VIEW v_reservation_balance AS
SELECT r.id, r.order_id, r.material_id, r.status, r.needed_from, r.is_conditional, r.qty_reserved, r.qty_released,
       COALESCE(-(SELECT SUM(qty_delta) FROM inventory_movements m WHERE m.reservation_id = r.id),0) AS qty_consumed,
       r.qty_reserved - r.qty_released - COALESCE(-(SELECT SUM(qty_delta) FROM inventory_movements m WHERE m.reservation_id = r.id),0) AS remaining
FROM material_reservations r;

CREATE INDEX ix_member_availability_member_window ON member_availability(member_id) WHERE status <> 'cancelled';

CREATE TRIGGER overlap_member_availability_insert BEFORE INSERT ON member_availability
WHEN NEW.status <> 'cancelled' AND EXISTS (
  SELECT 1 FROM member_availability AS existing
  WHERE existing.member_id = NEW.member_id AND existing.status <> 'cancelled' 
    AND unixepoch(existing.start_at,'subsec') < unixepoch(NEW.end_at,'subsec')
    AND unixepoch(existing.end_at,'subsec') > unixepoch(NEW.start_at,'subsec')
)
BEGIN
  SELECT RAISE(ABORT, 'Member time windows overlap');
END;

CREATE TRIGGER overlap_member_availability_update BEFORE UPDATE ON member_availability
WHEN NEW.status <> 'cancelled' AND EXISTS (
  SELECT 1 FROM member_availability AS existing
  WHERE existing.member_id = NEW.member_id AND existing.status <> 'cancelled' AND existing.id <> OLD.id
    AND unixepoch(existing.start_at,'subsec') < unixepoch(NEW.end_at,'subsec')
    AND unixepoch(existing.end_at,'subsec') > unixepoch(NEW.start_at,'subsec')
)
BEGIN
  SELECT RAISE(ABORT, 'Member time windows overlap');
END;

CREATE INDEX ix_work_allocations_member_window ON work_allocations(member_id) WHERE status <> 'cancelled';

CREATE TRIGGER overlap_work_allocations_insert BEFORE INSERT ON work_allocations
WHEN NEW.status <> 'cancelled' AND EXISTS (
  SELECT 1 FROM work_allocations AS existing
  WHERE existing.member_id = NEW.member_id AND existing.status <> 'cancelled' 
    AND unixepoch(existing.starts_at,'subsec') < unixepoch(NEW.ends_at,'subsec')
    AND unixepoch(existing.ends_at,'subsec') > unixepoch(NEW.starts_at,'subsec')
)
BEGIN
  SELECT RAISE(ABORT, 'Member time windows overlap');
END;

CREATE TRIGGER overlap_work_allocations_update BEFORE UPDATE ON work_allocations
WHEN NEW.status <> 'cancelled' AND EXISTS (
  SELECT 1 FROM work_allocations AS existing
  WHERE existing.member_id = NEW.member_id AND existing.status <> 'cancelled' AND existing.id <> OLD.id
    AND unixepoch(existing.starts_at,'subsec') < unixepoch(NEW.ends_at,'subsec')
    AND unixepoch(existing.ends_at,'subsec') > unixepoch(NEW.starts_at,'subsec')
)
BEGIN
  SELECT RAISE(ABORT, 'Member time windows overlap');
END;

CREATE TRIGGER published_bom_items_insert BEFORE INSERT ON bom_items
WHEN EXISTS (SELECT 1 FROM product_versions WHERE id IN (NEW.product_version_id) AND status = 'published')
BEGIN
  SELECT RAISE(ABORT, 'Published product configuration is immutable');
END;

CREATE TRIGGER published_bom_items_update BEFORE UPDATE ON bom_items
WHEN EXISTS (SELECT 1 FROM product_versions WHERE id IN (OLD.product_version_id, NEW.product_version_id) AND status = 'published')
BEGIN
  SELECT RAISE(ABORT, 'Published product configuration is immutable');
END;

CREATE TRIGGER published_bom_items_delete BEFORE DELETE ON bom_items
WHEN EXISTS (SELECT 1 FROM product_versions WHERE id IN (OLD.product_version_id) AND status = 'published')
BEGIN
  SELECT RAISE(ABORT, 'Published product configuration is immutable');
END;

CREATE TRIGGER published_product_tasks_insert BEFORE INSERT ON product_tasks
WHEN EXISTS (SELECT 1 FROM product_versions WHERE id IN (NEW.product_version_id) AND status = 'published')
BEGIN
  SELECT RAISE(ABORT, 'Published product configuration is immutable');
END;

CREATE TRIGGER published_product_tasks_update BEFORE UPDATE ON product_tasks
WHEN EXISTS (SELECT 1 FROM product_versions WHERE id IN (OLD.product_version_id, NEW.product_version_id) AND status = 'published')
BEGIN
  SELECT RAISE(ABORT, 'Published product configuration is immutable');
END;

CREATE TRIGGER published_product_tasks_delete BEFORE DELETE ON product_tasks
WHEN EXISTS (SELECT 1 FROM product_versions WHERE id IN (OLD.product_version_id) AND status = 'published')
BEGIN
  SELECT RAISE(ABORT, 'Published product configuration is immutable');
END;

CREATE TRIGGER published_quality_checks_insert BEFORE INSERT ON quality_checks
WHEN EXISTS (SELECT 1 FROM product_versions WHERE id IN (NEW.product_version_id) AND status = 'published')
BEGIN
  SELECT RAISE(ABORT, 'Published product configuration is immutable');
END;

CREATE TRIGGER published_quality_checks_update BEFORE UPDATE ON quality_checks
WHEN EXISTS (SELECT 1 FROM product_versions WHERE id IN (OLD.product_version_id, NEW.product_version_id) AND status = 'published')
BEGIN
  SELECT RAISE(ABORT, 'Published product configuration is immutable');
END;

CREATE TRIGGER published_quality_checks_delete BEFORE DELETE ON quality_checks
WHEN EXISTS (SELECT 1 FROM product_versions WHERE id IN (OLD.product_version_id) AND status = 'published')
BEGIN
  SELECT RAISE(ABORT, 'Published product configuration is immutable');
END;

CREATE TRIGGER draft_first_insert BEFORE INSERT ON product_versions
WHEN NEW.status = 'published'
BEGIN
  SELECT RAISE(ABORT, 'Create product versions as drafts');
END;

CREATE TRIGGER published_version_delete BEFORE DELETE ON product_versions
WHEN OLD.status = 'published'
BEGIN
  SELECT RAISE(ABORT, 'Archive published product versions');
END;

CREATE TRIGGER published_version_update BEFORE UPDATE ON product_versions
WHEN OLD.status = 'published' AND (
  NEW.id IS NOT OLD.id
  OR NEW.product_id IS NOT OLD.product_id
  OR NEW.shg_id IS NOT OLD.shg_id
  OR NEW.version_no IS NOT OLD.version_no
  OR NEW.status IS NOT OLD.status
  OR NEW.finished_unit IS NOT OLD.finished_unit
  OR NEW.batch_size IS NOT OLD.batch_size
  OR NEW.packaging_per_unit IS NOT OLD.packaging_per_unit
  OR NEW.overhead_per_unit IS NOT OLD.overhead_per_unit
  OR NEW.overhead_per_order IS NOT OLD.overhead_per_order
  OR NEW.target_margin IS NOT OLD.target_margin
  OR NEW.pricing_method IS NOT OLD.pricing_method
  OR NEW.change_note IS NOT OLD.change_note
  OR NEW.published_at IS NOT OLD.published_at
  OR NEW.published_by IS NOT OLD.published_by
  OR NEW.created_at IS NOT OLD.created_at
)
BEGIN
  SELECT RAISE(ABORT, 'Published product versions are immutable');
END;

CREATE TRIGGER publish_version_update BEFORE UPDATE ON product_versions
WHEN OLD.status = 'draft' AND NEW.status = 'published' AND (
  NOT EXISTS (SELECT 1 FROM product_tasks WHERE product_version_id = NEW.id AND is_final = 1)
  OR (NEW.batch_size IS NULL AND (
    EXISTS (SELECT 1 FROM bom_items WHERE product_version_id = NEW.id AND basis = 'batch')
    OR EXISTS (SELECT 1 FROM product_tasks WHERE product_version_id = NEW.id AND duration_basis = 'per_batch')
  ))
)
BEGIN
  SELECT RAISE(ABORT, 'Publishing requires a final task and a batch size for batch-based work');
END;

CREATE TRIGGER published_order_insert BEFORE INSERT ON orders
WHEN NOT EXISTS (
  SELECT 1 FROM product_versions WHERE id = NEW.product_version_id AND status = 'published'
)
BEGIN
  SELECT RAISE(ABORT, 'Orders require a published product version');
END;

CREATE TRIGGER published_order_update BEFORE UPDATE ON orders
WHEN NOT EXISTS (
  SELECT 1 FROM product_versions WHERE id = NEW.product_version_id AND status = 'published'
)
BEGIN
  SELECT RAISE(ABORT, 'Orders require a published product version');
END;

CREATE TRIGGER fixed_order_version_update BEFORE UPDATE ON orders
WHEN OLD.status <> 'draft' AND NEW.product_version_id <> OLD.product_version_id
BEGIN
  SELECT RAISE(ABORT, 'Only draft orders can change product version');
END;

CREATE TRIGGER append_only_audit_events_update BEFORE UPDATE ON audit_events
WHEN 1
BEGIN
  SELECT RAISE(ABORT, 'audit_events is append-only');
END;

CREATE TRIGGER append_only_audit_events_delete BEFORE DELETE ON audit_events
WHEN 1
BEGIN
  SELECT RAISE(ABORT, 'audit_events is append-only');
END;

CREATE TRIGGER append_only_inventory_movements_update BEFORE UPDATE ON inventory_movements
WHEN 1
BEGIN
  SELECT RAISE(ABORT, 'inventory_movements is append-only');
END;

CREATE TRIGGER append_only_inventory_movements_delete BEFORE DELETE ON inventory_movements
WHEN 1
BEGIN
  SELECT RAISE(ABORT, 'inventory_movements is append-only');
END;

CREATE TRIGGER append_only_production_delete BEFORE DELETE ON production_events
WHEN 1
BEGIN
  SELECT RAISE(ABORT, 'Void production events instead of deleting them');
END;

CREATE TABLE product_attribute_sets (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id),
  name TEXT NOT NULL,
  definitions TEXT NOT NULL CHECK (json_valid(definitions) AND json_type(definitions)='object'),
  UNIQUE(shg_id,name), UNIQUE(id,shg_id)
);

CREATE TABLE product_variants (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL,
  product_id INTEGER NOT NULL,
  attribute_set_id INTEGER,
  name TEXT NOT NULL,
  sku TEXT COLLATE NOCASE CHECK (sku IS NULL OR length(trim(sku))>0),
  attributes TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(attributes) AND json_type(attributes)='object'),
  is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0,1)),
  FOREIGN KEY(product_id,shg_id) REFERENCES products(id,shg_id),
  FOREIGN KEY(attribute_set_id,shg_id) REFERENCES product_attribute_sets(id,shg_id),
  UNIQUE(shg_id,sku), UNIQUE(id,product_id,shg_id)
);

CREATE UNIQUE INDEX one_default_variant ON product_variants(product_id) WHERE is_default=1;

CREATE TRIGGER product_default_variant AFTER INSERT ON products BEGIN
  INSERT INTO product_variants(shg_id,product_id,name,is_default) VALUES(NEW.shg_id,NEW.id,'Default',1);
END;

CREATE TRIGGER product_version_variant_insert BEFORE INSERT ON product_versions
WHEN NEW.variant_id IS NOT NULL AND NOT EXISTS(
  SELECT 1 FROM product_variants WHERE id=NEW.variant_id AND product_id=NEW.product_id AND shg_id=NEW.shg_id
) BEGIN SELECT RAISE(ABORT,'variant_tenant_mismatch'); END;

CREATE TRIGGER product_version_variant_update BEFORE UPDATE ON product_versions
WHEN (OLD.status='published' AND NEW.variant_id IS NOT OLD.variant_id)
 OR (NEW.variant_id IS NOT NULL AND NOT EXISTS(
  SELECT 1 FROM product_variants WHERE id=NEW.variant_id AND product_id=NEW.product_id AND shg_id=NEW.shg_id
)) BEGIN SELECT RAISE(ABORT,'variant_version_conflict'); END;

CREATE VIEW v_product_version_variant AS
SELECT pv.id AS product_version_id, COALESCE(pv.variant_id,v.id) AS variant_id
FROM product_versions pv LEFT JOIN product_variants v ON v.product_id=pv.product_id AND v.is_default=1;

CREATE TABLE order_items (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL,
  order_id INTEGER NOT NULL,
  product_version_id INTEGER NOT NULL,
  quantity NUMERIC NOT NULL CHECK (typeof(quantity) IN ('real','integer') AND quantity>0),
  offered_unit_price NUMERIC NOT NULL CHECK (typeof(offered_unit_price) IN ('real','integer') AND offered_unit_price>=0),
  customisation_details TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(customisation_details) AND json_type(customisation_details)='object'),
  is_legacy INTEGER NOT NULL DEFAULT 0 CHECK(is_legacy IN(0,1)),
  FOREIGN KEY(order_id,shg_id) REFERENCES orders(id,shg_id),
  FOREIGN KEY(product_version_id,shg_id) REFERENCES product_versions(id,shg_id)
);

CREATE UNIQUE INDEX one_legacy_line ON order_items(order_id) WHERE is_legacy=1;

CREATE TRIGGER order_primary_line AFTER INSERT ON orders BEGIN
  INSERT INTO order_items(shg_id,order_id,product_version_id,quantity,offered_unit_price,is_legacy)
  VALUES(NEW.shg_id,NEW.id,NEW.product_version_id,NEW.quantity,NEW.offered_unit_price,1);
END;

CREATE TRIGGER order_primary_line_update AFTER UPDATE OF quantity,offered_unit_price,product_version_id ON orders BEGIN
  UPDATE order_items SET quantity=NEW.quantity,offered_unit_price=NEW.offered_unit_price,
    product_version_id=NEW.product_version_id WHERE order_id=NEW.id AND is_legacy=1;
END;

CREATE TRIGGER extra_items_draft BEFORE INSERT ON order_items
WHEN NEW.is_legacy=0 AND NOT EXISTS(SELECT 1 FROM orders WHERE id=NEW.order_id AND status='draft')
BEGIN SELECT RAISE(ABORT,'additional_items_require_draft'); END;

CREATE TRIGGER extra_items_confirmation BEFORE UPDATE OF status ON orders
WHEN NEW.status NOT IN ('draft','cancelled') AND EXISTS(SELECT 1 FROM order_items WHERE order_id=NEW.id AND is_legacy=0)
BEGIN SELECT RAISE(ABORT,'multi_item_confirmation_pending'); END;

CREATE TABLE operation_requests (
  shg_id INTEGER NOT NULL REFERENCES shgs(id),
  operation TEXT NOT NULL,
  request_key TEXT NOT NULL CHECK(length(trim(request_key))>0),
  payload_hash TEXT NOT NULL,
  response TEXT NOT NULL CHECK(json_valid(response)),
  PRIMARY KEY(shg_id,operation,request_key)
);

CREATE TRIGGER allocation_capacity_insert BEFORE INSERT ON work_allocations
WHEN NEW.status<>'cancelled' AND NOT EXISTS (
  SELECT 1 FROM member_availability a JOIN orders o ON o.id=NEW.order_id
  JOIN product_tasks t ON t.id=NEW.task_id AND t.product_version_id=o.product_version_id AND t.kind='active'
  JOIN members m ON m.id=NEW.member_id AND m.archived_at IS NULL
  WHERE a.id=NEW.availability_id AND a.member_id=NEW.member_id AND a.status='confirmed'
    AND o.settled_at IS NULL
    AND unixepoch(a.start_at,'subsec')<=unixepoch(NEW.starts_at,'subsec')
    AND unixepoch(a.end_at,'subsec')>=unixepoch(NEW.ends_at,'subsec')
    AND round(NEW.assigned_hours+COALESCE((SELECT sum(assigned_hours) FROM work_allocations
      WHERE availability_id=a.id AND status<>'cancelled'),0),8)<=a.hours
)
BEGIN SELECT RAISE(ABORT,'allocation_capacity_or_context'); END;

CREATE TRIGGER allocation_capacity_update BEFORE UPDATE ON work_allocations
WHEN NEW.status<>'cancelled' AND NOT EXISTS (
  SELECT 1 FROM member_availability a JOIN orders o ON o.id=NEW.order_id
  JOIN product_tasks t ON t.id=NEW.task_id AND t.product_version_id=o.product_version_id AND t.kind='active'
  WHERE a.id=NEW.availability_id AND a.member_id=NEW.member_id AND a.status='confirmed'
    AND o.settled_at IS NULL
    AND unixepoch(a.start_at,'subsec')<=unixepoch(NEW.starts_at,'subsec')
    AND unixepoch(a.end_at,'subsec')>=unixepoch(NEW.ends_at,'subsec')
    AND round(NEW.assigned_hours+COALESCE((SELECT sum(assigned_hours) FROM work_allocations
      WHERE availability_id=a.id AND status<>'cancelled' AND id<>OLD.id),0),8)<=a.hours
)
BEGIN SELECT RAISE(ABORT,'allocation_capacity_or_context'); END;

CREATE TRIGGER availability_existing_allocations BEFORE UPDATE OF start_at,end_at,hours,status ON member_availability
WHEN EXISTS(SELECT 1 FROM work_allocations w WHERE w.availability_id=OLD.id AND w.status<>'cancelled'
  AND (NEW.status<>'confirmed' OR unixepoch(NEW.start_at,'subsec')>unixepoch(w.starts_at,'subsec')
       OR unixepoch(NEW.end_at,'subsec')<unixepoch(w.ends_at,'subsec')))
 OR round(COALESCE((SELECT sum(assigned_hours) FROM work_allocations WHERE availability_id=OLD.id AND status<>'cancelled'),0),8)>NEW.hours
BEGIN SELECT RAISE(ABORT,'availability_has_commitments'); END;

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

CREATE VIEW v_order_accepted AS
SELECT a.order_id,SUM(p.accepted_qty) AS accepted_qty
FROM work_allocations a JOIN product_tasks t ON t.id=a.task_id AND t.is_final
JOIN (
    SELECT allocation_id,accepted_qty FROM production_events WHERE voided_at IS NULL
    UNION ALL
    SELECT allocation_id,accepted AS accepted_qty FROM v_live_batch_updates WHERE stage IN ('inspect','reinspect')
) p ON p.allocation_id=a.id
GROUP BY a.order_id;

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
