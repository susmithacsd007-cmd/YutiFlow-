-- YuktiFlow v3.1 SQLite prototype. Rebuild in a fresh database.
-- Enable foreign keys on every application connection.
-- Supply ISO 8601 UTC timestamps (YYYY-MM-DDTHH:MM:SS.sssZ).
-- NUMERIC uses SQLite affinity, not fixed-precision decimal storage.
-- This schema includes overlap and publication guards. The PostgreSQL
-- reservation, allocation, production/void, recovery and settlement workflows
-- require additional application logic before use with real transactions.
PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;
PRAGMA user_version = 1;

-- ===== 1. ORGANISATION =====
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
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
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

-- ===== 2. PRODUCT CONFIGURATION (immutable once published) =====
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
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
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

-- ===== 3. ORDERS =====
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

-- ===== 4. INVENTORY =====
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

-- ===== 5. WORK =====
CREATE TABLE work_allocations (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL, order_id INTEGER NOT NULL, member_id INTEGER NOT NULL, task_id INTEGER NOT NULL REFERENCES product_tasks(id),
  availability_id INTEGER NOT NULL, starts_at TEXT NOT NULL, ends_at TEXT NOT NULL,
  assigned_qty NUMERIC NOT NULL DEFAULT 0 CHECK (assigned_qty >= 0), assigned_hours NUMERIC NOT NULL CHECK (assigned_hours > 0),
  pay_method text NOT NULL CHECK (pay_method IN ('unit','hour','task','agreed')),
  pay_rate NUMERIC CHECK (pay_rate >= 0), fixed_amount NUMERIC CHECK (fixed_amount >= 0),
  pay_agreed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), pay_agreed_note text,
  status text NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','active','completed','cancelled')),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id),
  FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id),
  FOREIGN KEY (availability_id, member_id) REFERENCES member_availability(id, member_id),
  CONSTRAINT ck_wa_window CHECK (COALESCE(unixepoch(ends_at,'subsec') > unixepoch(starts_at,'subsec'),0) AND assigned_hours <= (unixepoch(ends_at,'subsec') - unixepoch(starts_at,'subsec'))/3600.0),
  CONSTRAINT ck_wa_pay CHECK ((pay_method IN ('unit','hour') AND pay_rate IS NOT NULL AND fixed_amount IS NULL)
    OR (pay_method IN ('task','agreed') AND fixed_amount IS NOT NULL AND pay_rate IS NULL))
);
CREATE INDEX ix_wa_order ON work_allocations (order_id);
CREATE INDEX ix_wa_avail ON work_allocations (availability_id);

-- ===== 6. PRODUCTION (append-only; void instead of edit) =====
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

-- ===== 7. DISRUPTION, RECOVERY, AI =====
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

-- ===== 8. MONEY & AUDIT =====
CREATE TABLE payments (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL, order_id INTEGER NOT NULL, party text NOT NULL CHECK (party IN ('member','customer')), member_id INTEGER,
  kind text NOT NULL CHECK (kind IN ('advance','payment')), amount NUMERIC NOT NULL CHECK (amount > 0),
  method text CHECK (method IN ('cash','bank','upi','other')), reference text, paid_at TEXT NOT NULL,
  recorded_by INTEGER REFERENCES users(id), notes text, voided_at TEXT, voided_by INTEGER REFERENCES users(id), void_reason text,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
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

COMMIT;
