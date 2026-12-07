# YuktiFlow database reference

This document covers the PostgreSQL development schema and the SQLite demonstration schema. It is a reference for planning migrations. The two engines implement different parts of YuktiFlow, so check the appropriate section before changing a table.

| Database | Schema source | Inventory |
| --- | --- | --- |
| PostgreSQL | December 4, 2026 schema-only export from PostgreSQL 16.16 | 26 tables, 4 views, 26 functions, 40 triggers, 21 explicit indexes, 74 foreign keys |
| SQLite | Local `yuktiflow-stage10.db`, inspected read-only | 32 tables, 5 views, 47 triggers, 26 explicit indexes |

The PostgreSQL export is the latest non-empty snapshot found in the local backup directory. The running server was not queried, so later schema changes may be absent. SQLite `quick_check` returned `ok` and `foreign_key_check` reported 0 violations. The SQLite app defaults to `yuktiflow-demo.db` unless `YUKTIFLOW_DB_PATH` selects another file. This document uses Stage 10 because it contains the later demo migrations. Both companion SQL files contain schema only. Examples and record data are intentionally omitted.

### SQLite file selection

The default demo file contains 27 user tables. The Stage 10 copy adds `allocation_material_events`, `order_dispatches`, `production_batch_updates`, `settlement_reviews`, `settlement_revisions`. It also changes existing schema objects. The companion Stage 10 schema replayed in an empty in-memory SQLite database and matched the original explicit object inventory.

## Relationship map

| Area | Relationship and change impact |
| --- | --- |
| SHG, accounts and members | An SHG owns users, members, materials and orders. Member skills and availability are separate records. Review optional phones, optional account links, and tenant-aware keys before changing identity rules. |
| Products and production methods | Products have variants and production versions. Versions own BOM lines, work steps and quality checks. Check publication guards before altering versioned definitions or recorded pay. |
| Orders | Orders store customer information, lifecycle and deadlines. The PostgreSQL legacy primary line is synchronised with `order_items`, and additional draft items have separate restrictions. Change both representations and their triggers together. |
| Inventory | Materials have lots, reservations and movements. Balance views and time-based reservation rules depend on these records. Stage 10 SQLite additionally records allocation-level material issue, return and use. |
| Work and production | Allocations link an order, confirmed availability, member and task. Production is credited through an allocation. PostgreSQL has exclusion constraints on overlapping windows. Stage 10 SQLite adds separate physical and quality tracking. |
| Recovery | An order or disruption can have plans and candidates. Approval depends on versions, fingerprints, current state and explicit action. Keep approval and resulting work changes transactional. |
| Earnings and audit | Rates and verified work feed settlement and payment flows. Later SQLite migrations add settlement and review records. Audit history and original terms should survive schema changes. |

## Where to make changes

- PostgreSQL reference files are `postgres-v3.1-baseline.sql`, `001-product-variants-order-items.sql` and `002-disruption-tenancy-member-links.sql`. The captured SQL export is the better comparison point for the December 4 database. The runtime API is in `backend_pg/api/`, with calculation logic in `backend_pg/engines/`.
- SQLite uses `yuktiflow.sqlite.sql` and the ordered scripts in `sqlite_migrations/`. Review `sqlite_database.py` and the relevant `stage05_*` through `stage10_*` backend code, since some safeguards live in application transactions.
- Before changing PostgreSQL, get a fresh schema-only dump and backup. Compare the dump to this snapshot, write a new versioned migration, and test it on a restored copy. For SQLite, test on a copy using `PRAGMA foreign_keys = ON` and run both integrity checks after the migration.
- Pay special attention to composite foreign keys containing `shg_id`, historical compensation snapshots, order versioning, transaction locks and idempotency. A migration that changes a table may also need to update its functions, triggers, views and API queries.
- Confirmation, allocation, production, recovery and payouts need workflow-level tests. A valid schema and clean foreign-key check only establish structural integrity.

## PostgreSQL table definitions

Each table lists its creation SQL and associated constraints, explicit indexes and triggers. Identity sequences, sequence ownership and column default statements can also be found in the companion PostgreSQL export.

### `ai_tool_calls`

```sql
CREATE TABLE public.ai_tool_calls (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    order_id bigint,
    request_id text,
    tool_name text NOT NULL,
    args jsonb DEFAULT '{}'::jsonb NOT NULL,
    result_summary jsonb,
    ok boolean NOT NULL,
    error text,
    duration_ms integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);
```

```sql
ALTER TABLE ONLY public.ai_tool_calls
    ADD CONSTRAINT ai_tool_calls_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.ai_tool_calls
    ADD CONSTRAINT ai_tool_calls_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);
```

### `audit_events`

```sql
CREATE TABLE public.audit_events (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    order_id bigint,
    actor_id bigint,
    action text NOT NULL,
    entity_type text,
    entity_id bigint,
    resulting_order_version integer,
    reason text,
    old_values jsonb,
    new_values jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);
```

```sql
ALTER TABLE ONLY public.audit_events
    ADD CONSTRAINT audit_events_pkey PRIMARY KEY (id);

CREATE INDEX ix_audit_order ON public.audit_events USING btree (order_id, created_at);

CREATE TRIGGER trg_audit_ro BEFORE DELETE OR UPDATE ON public.audit_events FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();

ALTER TABLE ONLY public.audit_events
    ADD CONSTRAINT audit_events_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.users(id);

ALTER TABLE ONLY public.audit_events
    ADD CONSTRAINT audit_events_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);

ALTER TABLE ONLY public.audit_events
    ADD CONSTRAINT audit_events_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);
```

### `bom_items`

```sql
CREATE TABLE public.bom_items (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    product_version_id bigint NOT NULL,
    material_id bigint NOT NULL,
    qty_per_basis numeric(14,4) NOT NULL,
    basis text DEFAULT 'unit'::text NOT NULL,
    waste_factor numeric(6,4) DEFAULT 0 NOT NULL,
    unit_cost numeric(12,4) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT bom_items_basis_check CHECK ((basis = ANY (ARRAY['unit'::text, 'batch'::text]))),
    CONSTRAINT bom_items_qty_per_basis_check CHECK ((qty_per_basis > (0)::numeric)),
    CONSTRAINT bom_items_unit_cost_check CHECK ((unit_cost >= (0)::numeric)),
    CONSTRAINT bom_items_waste_factor_check CHECK ((waste_factor >= (0)::numeric))
);
```

```sql
ALTER TABLE ONLY public.bom_items
    ADD CONSTRAINT bom_items_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.bom_items
    ADD CONSTRAINT bom_items_product_version_id_material_id_key UNIQUE (product_version_id, material_id);

CREATE TRIGGER trg_bom_guard BEFORE INSERT OR DELETE OR UPDATE ON public.bom_items FOR EACH ROW EXECUTE FUNCTION public.trg_children_guard();

CREATE TRIGGER trg_bom_items_upd BEFORE UPDATE ON public.bom_items FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.bom_items
    ADD CONSTRAINT bom_items_material_id_shg_id_fkey FOREIGN KEY (material_id, shg_id) REFERENCES public.materials(id, shg_id);

ALTER TABLE ONLY public.bom_items
    ADD CONSTRAINT bom_items_product_version_id_shg_id_fkey FOREIGN KEY (product_version_id, shg_id) REFERENCES public.product_versions(id, shg_id);
```

### `disruption_events`

```sql
CREATE TABLE public.disruption_events (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    type text NOT NULL,
    source text DEFAULT 'form'::text NOT NULL,
    raw_message text,
    extracted jsonb DEFAULT '{"schema_version": 1}'::jsonb NOT NULL,
    confidence numeric(3,2),
    affected_member_id bigint,
    affected_material_id bigint,
    affected_lot_id bigint,
    effective_from timestamp with time zone,
    effective_to timestamp with time zone,
    status text DEFAULT 'pending'::text NOT NULL,
    entered_by bigint,
    confirmed_by bigint,
    confirmed_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    shg_id bigint NOT NULL,
    CONSTRAINT ck_dis_ai CHECK (((source <> 'ai_extracted'::text) OR (status <> 'applied'::text) OR (confirmed_by IS NOT NULL))),
    CONSTRAINT ck_dis_conf CHECK (((status = ANY (ARRAY['pending'::text, 'rejected'::text])) OR ((confirmed_by IS NOT NULL) AND (confirmed_at IS NOT NULL)))),
    CONSTRAINT ck_dis_json CHECK (((jsonb_typeof(extracted) = 'object'::text) AND (extracted ? 'schema_version'::text))),
    CONSTRAINT disruption_events_confidence_check CHECK (((confidence >= (0)::numeric) AND (confidence <= (1)::numeric))),
    CONSTRAINT disruption_events_source_check CHECK ((source = ANY (ARRAY['form'::text, 'ai_extracted'::text]))),
    CONSTRAINT disruption_events_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'confirmed'::text, 'rejected'::text, 'applied'::text]))),
    CONSTRAINT disruption_events_type_check CHECK ((type = ANY (ARRAY['material_delay'::text, 'material_shortage'::text, 'member_unavailable'::text, 'quality_failure'::text, 'deadline_change'::text, 'quantity_change'::text, 'other'::text])))
);
```

```sql
ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_id_order_id_key UNIQUE (id, order_id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_pkey PRIMARY KEY (id);

CREATE TRIGGER trg_disruption_events_upd BEFORE UPDATE ON public.disruption_events FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TRIGGER trg_disruption_tenant BEFORE INSERT ON public.disruption_events FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_disruption_shg();

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_affected_lot_id_fkey FOREIGN KEY (affected_lot_id) REFERENCES public.material_lots(id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_affected_material_id_fkey FOREIGN KEY (affected_material_id) REFERENCES public.materials(id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_affected_member_id_fkey FOREIGN KEY (affected_member_id) REFERENCES public.members(id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_confirmed_by_fkey FOREIGN KEY (confirmed_by) REFERENCES public.users(id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_entered_by_fkey FOREIGN KEY (entered_by) REFERENCES public.users(id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_confirmed_by_tenant FOREIGN KEY (confirmed_by, shg_id) REFERENCES public.users(id, shg_id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_entered_by_tenant FOREIGN KEY (entered_by, shg_id) REFERENCES public.users(id, shg_id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_lot_material FOREIGN KEY (affected_lot_id, affected_material_id) REFERENCES public.material_lots(id, material_id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_lot_tenant FOREIGN KEY (affected_lot_id, shg_id) REFERENCES public.material_lots(id, shg_id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_material_tenant FOREIGN KEY (affected_material_id, shg_id) REFERENCES public.materials(id, shg_id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_member_tenant FOREIGN KEY (affected_member_id, shg_id) REFERENCES public.members(id, shg_id);

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_order_tenant FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);
```

### `inventory_movements`

```sql
CREATE TABLE public.inventory_movements (
    id bigint NOT NULL,
    lot_id bigint NOT NULL,
    reservation_id bigint,
    production_event_id bigint,
    type text NOT NULL,
    qty_delta numeric(14,4) NOT NULL,
    reverses_id bigint,
    reason text,
    moved_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by bigint,
    CONSTRAINT ck_mv_rev CHECK (((type = 'reversal'::text) = (reverses_id IS NOT NULL))),
    CONSTRAINT ck_mv_sign CHECK ((((type = ANY (ARRAY['consume'::text, 'waste'::text])) AND (qty_delta < (0)::numeric)) OR ((type = 'reversal'::text) AND (qty_delta > (0)::numeric)) OR (type = 'adjust'::text))),
    CONSTRAINT inventory_movements_qty_delta_check CHECK ((qty_delta <> (0)::numeric)),
    CONSTRAINT inventory_movements_type_check CHECK ((type = ANY (ARRAY['consume'::text, 'waste'::text, 'adjust'::text, 'reversal'::text])))
);
```

```sql
ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_reverses_id_key UNIQUE (reverses_id);

CREATE INDEX ix_mv_lot ON public.inventory_movements USING btree (lot_id);

CREATE INDEX ix_mv_res ON public.inventory_movements USING btree (reservation_id);

CREATE TRIGGER trg_mv_guard BEFORE INSERT OR DELETE OR UPDATE ON public.inventory_movements FOR EACH ROW EXECUTE FUNCTION public.trg_mv_guard();

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_lot_id_fkey FOREIGN KEY (lot_id) REFERENCES public.material_lots(id);

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_production_event_id_fkey FOREIGN KEY (production_event_id) REFERENCES public.production_events(id);

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_reservation_id_fkey FOREIGN KEY (reservation_id) REFERENCES public.material_reservations(id);

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_reverses_id_fkey FOREIGN KEY (reverses_id) REFERENCES public.inventory_movements(id);
```

### `material_lots`

```sql
CREATE TABLE public.material_lots (
    id bigint NOT NULL,
    material_id bigint NOT NULL,
    supplier_name text,
    qty_expected numeric(14,4) NOT NULL,
    qty_received numeric(14,4),
    unit_cost numeric(12,4) NOT NULL,
    status text DEFAULT 'expected'::text NOT NULL,
    available_at timestamp with time zone NOT NULL,
    eta_source text,
    eta_confirmed boolean DEFAULT false NOT NULL,
    received_at timestamp with time zone,
    verified_at timestamp with time zone,
    verified_by bigint,
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    shg_id bigint NOT NULL,
    CONSTRAINT ck_lot_status CHECK ((((status = ANY (ARRAY['expected'::text, 'cancelled'::text])) AND (qty_received IS NULL)) OR ((status = 'received'::text) AND (qty_received IS NOT NULL) AND (received_at IS NOT NULL)) OR ((status = 'verified'::text) AND (qty_received IS NOT NULL) AND (received_at IS NOT NULL) AND (verified_at IS NOT NULL) AND (verified_by IS NOT NULL)))),
    CONSTRAINT material_lots_eta_source_check CHECK ((eta_source = ANY (ARRAY['supplier'::text, 'coordinator'::text]))),
    CONSTRAINT material_lots_qty_expected_check CHECK ((qty_expected >= (0)::numeric)),
    CONSTRAINT material_lots_qty_received_check CHECK ((qty_received >= (0)::numeric)),
    CONSTRAINT material_lots_status_check CHECK ((status = ANY (ARRAY['expected'::text, 'received'::text, 'verified'::text, 'cancelled'::text]))),
    CONSTRAINT material_lots_unit_cost_check CHECK ((unit_cost >= (0)::numeric))
);
```

```sql
ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT material_lots_id_material_id_key UNIQUE (id, material_id);

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT material_lots_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT uq_lot_tenant UNIQUE (id, shg_id);

CREATE TRIGGER trg_lot_tenant BEFORE INSERT ON public.material_lots FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_lot_shg();

CREATE TRIGGER trg_material_lots_upd BEFORE UPDATE ON public.material_lots FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT fk_lot_material_tenant FOREIGN KEY (material_id, shg_id) REFERENCES public.materials(id, shg_id);

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT material_lots_material_id_fkey FOREIGN KEY (material_id) REFERENCES public.materials(id);

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT material_lots_verified_by_fkey FOREIGN KEY (verified_by) REFERENCES public.users(id);
```

### `material_reservations`

```sql
CREATE TABLE public.material_reservations (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    order_id bigint NOT NULL,
    material_id bigint NOT NULL,
    lot_id bigint,
    qty_reserved numeric(14,4) NOT NULL,
    qty_released numeric(14,4) DEFAULT 0 NOT NULL,
    needed_from timestamp with time zone NOT NULL,
    needed_until timestamp with time zone,
    is_conditional boolean DEFAULT false NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    reason text,
    created_by bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    order_item_id bigint NOT NULL,
    CONSTRAINT ck_res_released CHECK ((qty_released <= qty_reserved)),
    CONSTRAINT ck_res_window CHECK (((needed_until IS NULL) OR (needed_until > needed_from))),
    CONSTRAINT material_reservations_qty_released_check CHECK ((qty_released >= (0)::numeric)),
    CONSTRAINT material_reservations_qty_reserved_check CHECK ((qty_reserved > (0)::numeric)),
    CONSTRAINT material_reservations_status_check CHECK ((status = ANY (ARRAY['active'::text, 'fulfilled'::text, 'released'::text, 'cancelled'::text])))
);
```

```sql
ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_id_material_id_key UNIQUE (id, material_id);

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_pkey PRIMARY KEY (id);

CREATE INDEX ix_res_material ON public.material_reservations USING btree (material_id, status, needed_from);

CREATE INDEX ix_reservation_order_item ON public.material_reservations USING btree (order_item_id);

CREATE TRIGGER trg_material_reservations_upd BEFORE UPDATE ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TRIGGER trg_res_guard BEFORE UPDATE ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION public.trg_res_guard();

CREATE TRIGGER trg_res_legacy_item BEFORE INSERT OR UPDATE OF order_item_id, order_id ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_assign_legacy_item();

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT fk_reservation_order_item FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES public.order_items(id, order_id, shg_id);

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_lot_id_material_id_fkey FOREIGN KEY (lot_id, material_id) REFERENCES public.material_lots(id, material_id);

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_material_id_shg_id_fkey FOREIGN KEY (material_id, shg_id) REFERENCES public.materials(id, shg_id);

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);
```

### `materials`

```sql
CREATE TABLE public.materials (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    name text NOT NULL,
    category text,
    stock_unit text NOT NULL,
    archived_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);
```

```sql
ALTER TABLE ONLY public.materials
    ADD CONSTRAINT materials_id_shg_id_key UNIQUE (id, shg_id);

ALTER TABLE ONLY public.materials
    ADD CONSTRAINT materials_pkey PRIMARY KEY (id);

CREATE UNIQUE INDEX uq_materials_name ON public.materials USING btree (shg_id, lower(name));

CREATE TRIGGER trg_material_unit BEFORE UPDATE ON public.materials FOR EACH ROW EXECUTE FUNCTION public.trg_material_unit();

CREATE TRIGGER trg_materials_upd BEFORE UPDATE ON public.materials FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.materials
    ADD CONSTRAINT materials_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);
```

### `member_availability`

```sql
CREATE TABLE public.member_availability (
    id bigint NOT NULL,
    member_id bigint NOT NULL,
    start_at timestamp with time zone NOT NULL,
    end_at timestamp with time zone NOT NULL,
    hours numeric(5,2) NOT NULL,
    status text DEFAULT 'proposed'::text NOT NULL,
    confirmed_by bigint,
    confirmed_at timestamp with time zone,
    note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_av_confirmed CHECK (((status <> 'confirmed'::text) OR ((confirmed_by IS NOT NULL) AND (confirmed_at IS NOT NULL)))),
    CONSTRAINT ck_av_hours CHECK (((hours > (0)::numeric) AND (hours <= (EXTRACT(epoch FROM (end_at - start_at)) / 3600.0)))),
    CONSTRAINT ck_av_window CHECK ((end_at > start_at)),
    CONSTRAINT member_availability_status_check CHECK ((status = ANY (ARRAY['proposed'::text, 'confirmed'::text, 'cancelled'::text])))
);
```

```sql
ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT ex_av_no_overlap EXCLUDE USING gist (member_id WITH =, tstzrange(start_at, end_at, '[)'::text) WITH &&) WHERE ((status <> 'cancelled'::text));

ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT member_availability_id_member_id_key UNIQUE (id, member_id);

ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT member_availability_pkey PRIMARY KEY (id);

CREATE TRIGGER trg_member_availability_upd BEFORE UPDATE ON public.member_availability FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT member_availability_confirmed_by_fkey FOREIGN KEY (confirmed_by) REFERENCES public.users(id);

ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT member_availability_member_id_fkey FOREIGN KEY (member_id) REFERENCES public.members(id);
```

### `member_skills`

```sql
CREATE TABLE public.member_skills (
    id bigint NOT NULL,
    member_id bigint NOT NULL,
    skill_name text NOT NULL,
    proficiency text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT member_skills_proficiency_check CHECK ((proficiency = ANY (ARRAY['basic'::text, 'skilled'::text, 'expert'::text])))
);
```

```sql
ALTER TABLE ONLY public.member_skills
    ADD CONSTRAINT member_skills_pkey PRIMARY KEY (id);

CREATE UNIQUE INDEX uq_member_skill ON public.member_skills USING btree (member_id, lower(skill_name));

ALTER TABLE ONLY public.member_skills
    ADD CONSTRAINT member_skills_member_id_fkey FOREIGN KEY (member_id) REFERENCES public.members(id);
```

### `members`

```sql
CREATE TABLE public.members (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    name text NOT NULL,
    phone text,
    joined_on date,
    notes text,
    archived_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    work_mode text,
    user_id bigint,
    CONSTRAINT members_work_mode_check CHECK ((work_mode = ANY (ARRAY['home'::text, 'centre'::text, 'hybrid'::text])))
);
```

```sql
ALTER TABLE ONLY public.members
    ADD CONSTRAINT members_id_shg_id_key UNIQUE (id, shg_id);

ALTER TABLE ONLY public.members
    ADD CONSTRAINT members_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.members
    ADD CONSTRAINT uq_member_user UNIQUE (user_id);

CREATE TRIGGER trg_members_upd BEFORE UPDATE ON public.members FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.members
    ADD CONSTRAINT fk_member_user_tenant FOREIGN KEY (user_id, shg_id) REFERENCES public.users(id, shg_id);

ALTER TABLE ONLY public.members
    ADD CONSTRAINT members_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);
```

### `order_items`

```sql
CREATE TABLE public.order_items (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    order_id bigint NOT NULL,
    product_version_id bigint NOT NULL,
    quantity numeric(14,3) NOT NULL,
    offered_unit_price numeric(12,2) NOT NULL,
    customisation_details jsonb DEFAULT '{}'::jsonb NOT NULL,
    cost_snapshot jsonb,
    price_override_reason text,
    is_legacy_line boolean DEFAULT false NOT NULL,
    CONSTRAINT order_items_cost_snapshot_check CHECK (((jsonb_typeof(cost_snapshot) = 'object'::text) AND (cost_snapshot ? 'schema_version'::text))),
    CONSTRAINT order_items_customisation_details_check CHECK ((jsonb_typeof(customisation_details) = 'object'::text)),
    CONSTRAINT order_items_offered_unit_price_check CHECK ((offered_unit_price >= (0)::numeric)),
    CONSTRAINT order_items_quantity_check CHECK ((quantity > (0)::numeric))
);
```

```sql
ALTER TABLE ONLY public.order_items
    ADD CONSTRAINT order_items_id_order_id_shg_id_key UNIQUE (id, order_id, shg_id);

ALTER TABLE ONLY public.order_items
    ADD CONSTRAINT order_items_pkey PRIMARY KEY (id);

CREATE INDEX ix_order_items_order ON public.order_items USING btree (order_id);

CREATE UNIQUE INDEX uq_order_items_legacy ON public.order_items USING btree (order_id) WHERE is_legacy_line;

CREATE TRIGGER trg_order_items_draft_guard BEFORE INSERT OR UPDATE ON public.order_items FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_draft_additional_items();

ALTER TABLE ONLY public.order_items
    ADD CONSTRAINT order_items_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);

ALTER TABLE ONLY public.order_items
    ADD CONSTRAINT order_items_product_version_id_shg_id_fkey FOREIGN KEY (product_version_id, shg_id) REFERENCES public.product_versions(id, shg_id);
```

### `orders`

```sql
CREATE TABLE public.orders (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    product_version_id bigint NOT NULL,
    order_no text NOT NULL,
    customer_name text NOT NULL,
    customer_contact text,
    delivery_terms text,
    delivery_location text,
    quantity numeric(14,3) NOT NULL,
    offered_unit_price numeric(12,2) NOT NULL,
    due_at timestamp with time zone NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    price_override_reason text,
    confirmed_at timestamp with time zone,
    confirmed_by bigint,
    current_version integer DEFAULT 1 NOT NULL,
    cost_snapshot jsonb,
    settled_at timestamp with time zone,
    settled_by bigint,
    settlement jsonb,
    settlement_revision integer DEFAULT 0 NOT NULL,
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_order_confirmed CHECK (((status = ANY (ARRAY['draft'::text, 'checked'::text, 'cancelled'::text])) OR (confirmed_at IS NOT NULL))),
    CONSTRAINT ck_order_cost_json CHECK (((cost_snapshot IS NULL) OR ((jsonb_typeof(cost_snapshot) = 'object'::text) AND (cost_snapshot ? 'schema_version'::text)))),
    CONSTRAINT ck_order_settle_json CHECK (((settlement IS NULL) OR ((jsonb_typeof(settlement) = 'object'::text) AND (settlement ? 'schema_version'::text)))),
    CONSTRAINT ck_order_settled CHECK (((settled_at IS NULL) OR ((settlement IS NOT NULL) AND (settled_by IS NOT NULL)))),
    CONSTRAINT orders_current_version_check CHECK ((current_version >= 1)),
    CONSTRAINT orders_offered_unit_price_check CHECK ((offered_unit_price >= (0)::numeric)),
    CONSTRAINT orders_quantity_check CHECK ((quantity > (0)::numeric)),
    CONSTRAINT orders_status_check CHECK ((status = ANY (ARRAY['draft'::text, 'checked'::text, 'confirmed'::text, 'in_production'::text, 'ready'::text, 'delivered'::text, 'closed'::text, 'cancelled'::text])))
);
```

```sql
ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_id_shg_id_key UNIQUE (id, shg_id);

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_shg_id_order_no_key UNIQUE (shg_id, order_no);

CREATE TRIGGER trg_order_guard BEFORE INSERT OR UPDATE ON public.orders FOR EACH ROW EXECUTE FUNCTION public.trg_order_guard();

CREATE TRIGGER trg_orders_legacy_line AFTER INSERT OR UPDATE OF product_version_id, quantity, offered_unit_price, cost_snapshot, price_override_reason ON public.orders FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_sync_legacy_line();

CREATE TRIGGER trg_orders_require_legacy BEFORE UPDATE OF status ON public.orders FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_require_legacy_order();

CREATE TRIGGER trg_orders_upd BEFORE UPDATE ON public.orders FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_confirmed_by_fkey FOREIGN KEY (confirmed_by) REFERENCES public.users(id);

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_product_version_id_shg_id_fkey FOREIGN KEY (product_version_id, shg_id) REFERENCES public.product_versions(id, shg_id);

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_settled_by_fkey FOREIGN KEY (settled_by) REFERENCES public.users(id);

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);
```

### `payments`

```sql
CREATE TABLE public.payments (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    order_id bigint NOT NULL,
    party text NOT NULL,
    member_id bigint,
    kind text NOT NULL,
    amount numeric(12,2) NOT NULL,
    method text,
    reference text,
    paid_at timestamp with time zone NOT NULL,
    recorded_by bigint,
    notes text,
    voided_at timestamp with time zone,
    voided_by bigint,
    void_reason text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_pay_party CHECK (((party = 'member'::text) = (member_id IS NOT NULL))),
    CONSTRAINT ck_pay_void CHECK (((voided_at IS NULL) = (voided_by IS NULL))),
    CONSTRAINT payments_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT payments_kind_check CHECK ((kind = ANY (ARRAY['advance'::text, 'payment'::text]))),
    CONSTRAINT payments_method_check CHECK ((method = ANY (ARRAY['cash'::text, 'bank'::text, 'upi'::text, 'other'::text]))),
    CONSTRAINT payments_party_check CHECK ((party = ANY (ARRAY['member'::text, 'customer'::text])))
);
```

```sql
ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_pkey PRIMARY KEY (id);

CREATE TRIGGER trg_payments_upd BEFORE UPDATE ON public.payments FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_member_id_shg_id_fkey FOREIGN KEY (member_id, shg_id) REFERENCES public.members(id, shg_id);

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_recorded_by_fkey FOREIGN KEY (recorded_by) REFERENCES public.users(id);

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_voided_by_fkey FOREIGN KEY (voided_by) REFERENCES public.users(id);
```

### `product_attribute_sets`

```sql
CREATE TABLE public.product_attribute_sets (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    name text NOT NULL,
    definitions jsonb DEFAULT '{}'::jsonb NOT NULL,
    allowed_combinations jsonb DEFAULT '[]'::jsonb NOT NULL,
    CONSTRAINT product_attribute_sets_allowed_combinations_check CHECK ((jsonb_typeof(allowed_combinations) = 'array'::text)),
    CONSTRAINT product_attribute_sets_definitions_check CHECK ((jsonb_typeof(definitions) = 'object'::text)),
    CONSTRAINT product_attribute_sets_name_check CHECK ((btrim(name) <> ''::text))
);
```

```sql
ALTER TABLE ONLY public.product_attribute_sets
    ADD CONSTRAINT product_attribute_sets_id_shg_id_key UNIQUE (id, shg_id);

ALTER TABLE ONLY public.product_attribute_sets
    ADD CONSTRAINT product_attribute_sets_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.product_attribute_sets
    ADD CONSTRAINT product_attribute_sets_shg_id_name_key UNIQUE (shg_id, name);

ALTER TABLE ONLY public.product_attribute_sets
    ADD CONSTRAINT product_attribute_sets_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);
```

### `product_tasks`

```sql
CREATE TABLE public.product_tasks (
    id bigint NOT NULL,
    product_version_id bigint NOT NULL,
    name text NOT NULL,
    seq integer NOT NULL,
    predecessor_id bigint,
    kind text DEFAULT 'active'::text NOT NULL,
    duration_basis text NOT NULL,
    setup_hours numeric(8,2) DEFAULT 0 NOT NULL,
    hours_per_unit numeric(10,4),
    hours_per_batch numeric(10,4),
    fixed_duration_hours numeric(8,2),
    min_lag_hours numeric(8,2) DEFAULT 0 NOT NULL,
    required_skill text,
    is_final boolean DEFAULT false NOT NULL,
    default_pay_method text,
    default_pay_rate numeric(12,4),
    default_fixed_amount numeric(12,2),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_task_duration CHECK ((((duration_basis = 'per_unit'::text) AND (hours_per_unit IS NOT NULL) AND (hours_per_unit >= (0)::numeric) AND (hours_per_batch IS NULL) AND (fixed_duration_hours IS NULL)) OR ((duration_basis = 'per_batch'::text) AND (hours_per_batch IS NOT NULL) AND (hours_per_batch >= (0)::numeric) AND (hours_per_unit IS NULL) AND (fixed_duration_hours IS NULL)) OR ((duration_basis = 'fixed'::text) AND (fixed_duration_hours IS NOT NULL) AND (fixed_duration_hours >= (0)::numeric) AND (hours_per_unit IS NULL) AND (hours_per_batch IS NULL)))),
    CONSTRAINT ck_task_not_self CHECK ((predecessor_id IS DISTINCT FROM id)),
    CONSTRAINT ck_task_passive CHECK (((kind = 'active'::text) OR ((duration_basis = 'fixed'::text) AND (default_pay_method IS NULL) AND (required_skill IS NULL)))),
    CONSTRAINT ck_task_pay CHECK (((default_pay_method IS NULL) OR (default_pay_method = 'agreed'::text) OR ((default_pay_method = ANY (ARRAY['unit'::text, 'hour'::text])) AND (default_pay_rate IS NOT NULL)) OR ((default_pay_method = 'task'::text) AND (default_fixed_amount IS NOT NULL)))),
    CONSTRAINT product_tasks_default_fixed_amount_check CHECK ((default_fixed_amount >= (0)::numeric)),
    CONSTRAINT product_tasks_default_pay_method_check CHECK ((default_pay_method = ANY (ARRAY['unit'::text, 'hour'::text, 'task'::text, 'agreed'::text]))),
    CONSTRAINT product_tasks_default_pay_rate_check CHECK ((default_pay_rate >= (0)::numeric)),
    CONSTRAINT product_tasks_duration_basis_check CHECK ((duration_basis = ANY (ARRAY['per_unit'::text, 'per_batch'::text, 'fixed'::text]))),
    CONSTRAINT product_tasks_kind_check CHECK ((kind = ANY (ARRAY['active'::text, 'passive'::text]))),
    CONSTRAINT product_tasks_min_lag_hours_check CHECK ((min_lag_hours >= (0)::numeric)),
    CONSTRAINT product_tasks_seq_check CHECK ((seq > 0)),
    CONSTRAINT product_tasks_setup_hours_check CHECK ((setup_hours >= (0)::numeric))
);
```

```sql
ALTER TABLE ONLY public.product_tasks
    ADD CONSTRAINT product_tasks_id_product_version_id_key UNIQUE (id, product_version_id);

ALTER TABLE ONLY public.product_tasks
    ADD CONSTRAINT product_tasks_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.product_tasks
    ADD CONSTRAINT product_tasks_product_version_id_seq_key UNIQUE (product_version_id, seq);

CREATE UNIQUE INDEX uq_one_final_task ON public.product_tasks USING btree (product_version_id) WHERE is_final;

CREATE TRIGGER trg_product_tasks_upd BEFORE UPDATE ON public.product_tasks FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TRIGGER trg_task_guard BEFORE INSERT OR DELETE OR UPDATE ON public.product_tasks FOR EACH ROW EXECUTE FUNCTION public.trg_children_guard();

CREATE TRIGGER trg_task_seq BEFORE INSERT OR UPDATE ON public.product_tasks FOR EACH ROW EXECUTE FUNCTION public.trg_task_seq();

ALTER TABLE ONLY public.product_tasks
    ADD CONSTRAINT product_tasks_predecessor_id_product_version_id_fkey FOREIGN KEY (predecessor_id, product_version_id) REFERENCES public.product_tasks(id, product_version_id);

ALTER TABLE ONLY public.product_tasks
    ADD CONSTRAINT product_tasks_product_version_id_fkey FOREIGN KEY (product_version_id) REFERENCES public.product_versions(id);
```

### `product_variants`

```sql
CREATE TABLE public.product_variants (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    product_id bigint NOT NULL,
    attribute_set_id bigint,
    variant_name text NOT NULL,
    sku text,
    attributes jsonb DEFAULT '{}'::jsonb NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    is_default boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT product_variants_attributes_check CHECK ((jsonb_typeof(attributes) = 'object'::text)),
    CONSTRAINT product_variants_sku_check CHECK ((btrim(sku) <> ''::text)),
    CONSTRAINT product_variants_variant_name_check CHECK ((btrim(variant_name) <> ''::text))
);
```

```sql
ALTER TABLE ONLY public.product_variants
    ADD CONSTRAINT product_variants_id_product_id_shg_id_key UNIQUE (id, product_id, shg_id);

ALTER TABLE ONLY public.product_variants
    ADD CONSTRAINT product_variants_pkey PRIMARY KEY (id);

CREATE UNIQUE INDEX uq_variant_default ON public.product_variants USING btree (product_id) WHERE is_default;

CREATE UNIQUE INDEX uq_variant_sku ON public.product_variants USING btree (shg_id, lower(btrim(sku)));

CREATE TRIGGER trg_product_variants_upd BEFORE UPDATE ON public.product_variants FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.product_variants
    ADD CONSTRAINT product_variants_attribute_set_id_shg_id_fkey FOREIGN KEY (attribute_set_id, shg_id) REFERENCES public.product_attribute_sets(id, shg_id);

ALTER TABLE ONLY public.product_variants
    ADD CONSTRAINT product_variants_product_id_shg_id_fkey FOREIGN KEY (product_id, shg_id) REFERENCES public.products(id, shg_id);
```

### `product_versions`

```sql
CREATE TABLE public.product_versions (
    id bigint NOT NULL,
    product_id bigint NOT NULL,
    shg_id bigint NOT NULL,
    version_no integer NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    finished_unit text NOT NULL,
    batch_size numeric(14,3),
    packaging_per_unit numeric(12,4) DEFAULT 0 NOT NULL,
    overhead_per_unit numeric(12,4) DEFAULT 0 NOT NULL,
    overhead_per_order numeric(12,2) DEFAULT 0 NOT NULL,
    target_margin numeric(6,4) NOT NULL,
    pricing_method text DEFAULT 'margin'::text NOT NULL,
    change_note text,
    published_at timestamp with time zone,
    published_by bigint,
    archived_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    variant_id bigint NOT NULL,
    CONSTRAINT ck_pv_margin CHECK (((pricing_method = 'markup'::text) OR (target_margin < (1)::numeric))),
    CONSTRAINT ck_pv_published CHECK (((status = 'draft'::text) OR (published_at IS NOT NULL))),
    CONSTRAINT product_versions_batch_size_check CHECK ((batch_size > (0)::numeric)),
    CONSTRAINT product_versions_overhead_per_order_check CHECK ((overhead_per_order >= (0)::numeric)),
    CONSTRAINT product_versions_overhead_per_unit_check CHECK ((overhead_per_unit >= (0)::numeric)),
    CONSTRAINT product_versions_packaging_per_unit_check CHECK ((packaging_per_unit >= (0)::numeric)),
    CONSTRAINT product_versions_pricing_method_check CHECK ((pricing_method = ANY (ARRAY['margin'::text, 'markup'::text]))),
    CONSTRAINT product_versions_status_check CHECK ((status = ANY (ARRAY['draft'::text, 'published'::text]))),
    CONSTRAINT product_versions_target_margin_check CHECK ((target_margin >= (0)::numeric)),
    CONSTRAINT product_versions_version_no_check CHECK ((version_no >= 1))
);
```

```sql
ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT product_versions_id_shg_id_key UNIQUE (id, shg_id);

ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT product_versions_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT uq_pv_variant_version UNIQUE (variant_id, version_no);

CREATE TRIGGER trg_product_versions_upd BEFORE UPDATE ON public.product_versions FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TRIGGER trg_pv_default_variant BEFORE INSERT ON public.product_versions FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_assign_default_variant();

CREATE TRIGGER trg_pv_guard BEFORE DELETE OR UPDATE ON public.product_versions FOR EACH ROW EXECUTE FUNCTION public.trg_pv_guard();

ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT fk_pv_variant FOREIGN KEY (variant_id, product_id, shg_id) REFERENCES public.product_variants(id, product_id, shg_id);

ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT product_versions_product_id_shg_id_fkey FOREIGN KEY (product_id, shg_id) REFERENCES public.products(id, shg_id);

ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT product_versions_published_by_fkey FOREIGN KEY (published_by) REFERENCES public.users(id);
```

### `production_events`

```sql
CREATE TABLE public.production_events (
    id bigint NOT NULL,
    allocation_id bigint NOT NULL,
    rework_of_id bigint,
    reported_qty numeric(14,3) NOT NULL,
    accepted_qty numeric(14,3) NOT NULL,
    rejected_qty numeric(14,3) NOT NULL,
    rework_qty numeric(14,3) NOT NULL,
    hours_worked numeric(5,2) DEFAULT 0 NOT NULL,
    defect_note text,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    recorded_by bigint,
    voided_at timestamp with time zone,
    voided_by bigint,
    void_reason text,
    CONSTRAINT ck_pe_outcome CHECK ((reported_qty = ((accepted_qty + rejected_qty) + rework_qty))),
    CONSTRAINT ck_pe_void CHECK ((((voided_at IS NULL) AND (voided_by IS NULL) AND (void_reason IS NULL)) OR ((voided_at IS NOT NULL) AND (voided_by IS NOT NULL) AND (length(btrim(void_reason)) > 0)))),
    CONSTRAINT production_events_accepted_qty_check CHECK ((accepted_qty >= (0)::numeric)),
    CONSTRAINT production_events_hours_worked_check CHECK ((hours_worked >= (0)::numeric)),
    CONSTRAINT production_events_rejected_qty_check CHECK ((rejected_qty >= (0)::numeric)),
    CONSTRAINT production_events_reported_qty_check CHECK ((reported_qty >= (0)::numeric)),
    CONSTRAINT production_events_rework_qty_check CHECK ((rework_qty >= (0)::numeric))
);
```

```sql
ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT production_events_pkey PRIMARY KEY (id);

CREATE INDEX ix_pe_alloc ON public.production_events USING btree (allocation_id);

CREATE INDEX ix_pe_parent ON public.production_events USING btree (rework_of_id);

CREATE TRIGGER trg_pe_guard BEFORE INSERT OR DELETE OR UPDATE ON public.production_events FOR EACH ROW EXECUTE FUNCTION public.trg_pe_guard();

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT production_events_allocation_id_fkey FOREIGN KEY (allocation_id) REFERENCES public.work_allocations(id);

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT production_events_recorded_by_fkey FOREIGN KEY (recorded_by) REFERENCES public.users(id);

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT production_events_rework_of_id_fkey FOREIGN KEY (rework_of_id) REFERENCES public.production_events(id);

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT production_events_voided_by_fkey FOREIGN KEY (voided_by) REFERENCES public.users(id);
```

### `products`

```sql
CREATE TABLE public.products (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    name text NOT NULL,
    category text,
    description text,
    archived_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);
```

```sql
ALTER TABLE ONLY public.products
    ADD CONSTRAINT products_id_shg_id_key UNIQUE (id, shg_id);

ALTER TABLE ONLY public.products
    ADD CONSTRAINT products_pkey PRIMARY KEY (id);

CREATE UNIQUE INDEX uq_products_name ON public.products USING btree (shg_id, lower(name));

CREATE TRIGGER trg_products_default_variant AFTER INSERT ON public.products FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_create_default_variant();

CREATE TRIGGER trg_products_upd BEFORE UPDATE ON public.products FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.products
    ADD CONSTRAINT products_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);
```

### `quality_checks`

```sql
CREATE TABLE public.quality_checks (
    id bigint NOT NULL,
    product_version_id bigint NOT NULL,
    name text NOT NULL,
    rule_text text NOT NULL,
    rework_task_id bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);
```

```sql
ALTER TABLE ONLY public.quality_checks
    ADD CONSTRAINT quality_checks_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.quality_checks
    ADD CONSTRAINT quality_checks_product_version_id_name_key UNIQUE (product_version_id, name);

CREATE TRIGGER trg_qc_guard BEFORE INSERT OR DELETE OR UPDATE ON public.quality_checks FOR EACH ROW EXECUTE FUNCTION public.trg_children_guard();

CREATE TRIGGER trg_quality_checks_upd BEFORE UPDATE ON public.quality_checks FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.quality_checks
    ADD CONSTRAINT quality_checks_product_version_id_fkey FOREIGN KEY (product_version_id) REFERENCES public.product_versions(id);

ALTER TABLE ONLY public.quality_checks
    ADD CONSTRAINT quality_checks_rework_task_id_product_version_id_fkey FOREIGN KEY (rework_task_id, product_version_id) REFERENCES public.product_tasks(id, product_version_id);
```

### `recovery_candidates`

```sql
CREATE TABLE public.recovery_candidates (
    id bigint NOT NULL,
    plan_id bigint NOT NULL,
    label text NOT NULL,
    rank integer,
    scenario_inputs jsonb NOT NULL,
    assumptions jsonb DEFAULT '{"schema_version": 1}'::jsonb NOT NULL,
    earnings_impact jsonb,
    required_confirmations jsonb DEFAULT '[]'::jsonb NOT NULL,
    max_on_time_qty numeric(14,3),
    limiting_constraint text,
    extra_cost numeric(12,2),
    feasibility text NOT NULL,
    is_approved boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_cand_approved CHECK (((NOT is_approved) OR (feasibility <> 'infeasible'::text))),
    CONSTRAINT ck_cand_json CHECK (((jsonb_typeof(scenario_inputs) = 'object'::text) AND (scenario_inputs ? 'schema_version'::text) AND (assumptions ? 'schema_version'::text))),
    CONSTRAINT recovery_candidates_feasibility_check CHECK ((feasibility = ANY (ARRAY['feasible'::text, 'conditional'::text, 'infeasible'::text]))),
    CONSTRAINT recovery_candidates_max_on_time_qty_check CHECK ((max_on_time_qty >= (0)::numeric))
);
```

```sql
ALTER TABLE ONLY public.recovery_candidates
    ADD CONSTRAINT recovery_candidates_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.recovery_candidates
    ADD CONSTRAINT recovery_candidates_plan_id_label_key UNIQUE (plan_id, label);

CREATE UNIQUE INDEX uq_one_approved_candidate ON public.recovery_candidates USING btree (plan_id) WHERE is_approved;

CREATE TRIGGER trg_recovery_candidates_upd BEFORE UPDATE ON public.recovery_candidates FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.recovery_candidates
    ADD CONSTRAINT recovery_candidates_plan_id_fkey FOREIGN KEY (plan_id) REFERENCES public.recovery_plans(id);
```

### `recovery_plans`

```sql
CREATE TABLE public.recovery_plans (
    id bigint NOT NULL,
    order_id bigint NOT NULL,
    disruption_id bigint,
    label text,
    source_order_version integer NOT NULL,
    input_fingerprint text NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    created_by bigint,
    approved_by bigint,
    approved_at timestamp with time zone,
    idempotency_key text,
    stale_reason text,
    reject_reason text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_plan_approved CHECK (((status <> 'approved'::text) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL) AND (idempotency_key IS NOT NULL)))),
    CONSTRAINT recovery_plans_status_check CHECK ((status = ANY (ARRAY['open'::text, 'approved'::text, 'stale'::text, 'rejected'::text])))
);
```

```sql
ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_id_order_id_key UNIQUE (id, order_id);

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_idempotency_key_key UNIQUE (idempotency_key);

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_pkey PRIMARY KEY (id);

CREATE UNIQUE INDEX uq_one_approved_plan ON public.recovery_plans USING btree (order_id, source_order_version) WHERE (status = 'approved'::text);

CREATE TRIGGER trg_recovery_plans_upd BEFORE UPDATE ON public.recovery_plans FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES public.users(id);

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_disruption_id_order_id_fkey FOREIGN KEY (disruption_id, order_id) REFERENCES public.disruption_events(id, order_id);

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id);
```

### `shgs`

```sql
CREATE TABLE public.shgs (
    id bigint NOT NULL,
    name text NOT NULL,
    registration_no text,
    village text,
    district text,
    state text,
    preferred_language text DEFAULT 'en'::text NOT NULL,
    timezone text DEFAULT 'Asia/Kolkata'::text NOT NULL,
    currency character(3) DEFAULT 'INR'::bpchar NOT NULL,
    working_hours_per_day numeric(4,2) DEFAULT 8 NOT NULL,
    settings jsonb DEFAULT '{"schema_version": 1}'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_shgs_settings CHECK (((jsonb_typeof(settings) = 'object'::text) AND (settings ? 'schema_version'::text))),
    CONSTRAINT shgs_working_hours_per_day_check CHECK (((working_hours_per_day > (0)::numeric) AND (working_hours_per_day <= (24)::numeric)))
);
```

```sql
ALTER TABLE ONLY public.shgs
    ADD CONSTRAINT shgs_pkey PRIMARY KEY (id);

CREATE TRIGGER trg_shgs_upd BEFORE UPDATE ON public.shgs FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();
```

### `users`

```sql
CREATE TABLE public.users (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    full_name text NOT NULL,
    email text NOT NULL,
    phone text,
    password_hash text NOT NULL,
    role text DEFAULT 'coordinator'::text NOT NULL,
    last_login_at timestamp with time zone,
    archived_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT users_role_check CHECK ((role = ANY (ARRAY['coordinator'::text, 'viewer'::text])))
);
```

```sql
ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_id_shg_id_key UNIQUE (id, shg_id);

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);

CREATE UNIQUE INDEX uq_users_email ON public.users USING btree (lower(email));

CREATE TRIGGER trg_users_upd BEFORE UPDATE ON public.users FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);
```

### `work_allocations`

```sql
CREATE TABLE public.work_allocations (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    order_id bigint NOT NULL,
    member_id bigint NOT NULL,
    task_id bigint NOT NULL,
    availability_id bigint NOT NULL,
    starts_at timestamp with time zone NOT NULL,
    ends_at timestamp with time zone NOT NULL,
    assigned_qty numeric(14,3) DEFAULT 0 NOT NULL,
    assigned_hours numeric(5,2) NOT NULL,
    pay_method text NOT NULL,
    pay_rate numeric(12,4),
    fixed_amount numeric(12,2),
    pay_agreed_at timestamp with time zone DEFAULT now() NOT NULL,
    pay_agreed_note text,
    status text DEFAULT 'planned'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    order_item_id bigint NOT NULL,
    CONSTRAINT ck_wa_pay CHECK ((((pay_method = ANY (ARRAY['unit'::text, 'hour'::text])) AND (pay_rate IS NOT NULL) AND (fixed_amount IS NULL)) OR ((pay_method = ANY (ARRAY['task'::text, 'agreed'::text])) AND (fixed_amount IS NOT NULL) AND (pay_rate IS NULL)))),
    CONSTRAINT ck_wa_window CHECK (((ends_at > starts_at) AND (assigned_hours <= (EXTRACT(epoch FROM (ends_at - starts_at)) / 3600.0)))),
    CONSTRAINT work_allocations_assigned_hours_check CHECK ((assigned_hours > (0)::numeric)),
    CONSTRAINT work_allocations_assigned_qty_check CHECK ((assigned_qty >= (0)::numeric)),
    CONSTRAINT work_allocations_fixed_amount_check CHECK ((fixed_amount >= (0)::numeric)),
    CONSTRAINT work_allocations_pay_method_check CHECK ((pay_method = ANY (ARRAY['unit'::text, 'hour'::text, 'task'::text, 'agreed'::text]))),
    CONSTRAINT work_allocations_pay_rate_check CHECK ((pay_rate >= (0)::numeric)),
    CONSTRAINT work_allocations_status_check CHECK ((status = ANY (ARRAY['planned'::text, 'active'::text, 'completed'::text, 'cancelled'::text])))
);
```

```sql
ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT ex_wa_no_overlap EXCLUDE USING gist (member_id WITH =, tstzrange(starts_at, ends_at, '[)'::text) WITH &&) WHERE ((status <> 'cancelled'::text));

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT work_allocations_pkey PRIMARY KEY (id);

CREATE INDEX ix_allocation_order_item ON public.work_allocations USING btree (order_item_id);

CREATE INDEX ix_wa_avail ON public.work_allocations USING btree (availability_id);

CREATE INDEX ix_wa_order ON public.work_allocations USING btree (order_id);

CREATE TRIGGER trg_alloc_checks BEFORE INSERT OR UPDATE ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION public.trg_alloc_checks();

CREATE TRIGGER trg_wa_legacy_item BEFORE INSERT OR UPDATE OF order_item_id, order_id ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_assign_legacy_item();

CREATE TRIGGER trg_work_allocations_upd BEFORE UPDATE ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT fk_allocation_order_item FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES public.order_items(id, order_id, shg_id);

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT work_allocations_availability_id_member_id_fkey FOREIGN KEY (availability_id, member_id) REFERENCES public.member_availability(id, member_id);

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT work_allocations_member_id_shg_id_fkey FOREIGN KEY (member_id, shg_id) REFERENCES public.members(id, shg_id);

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT work_allocations_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT work_allocations_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.product_tasks(id);
```

## PostgreSQL views, functions and extensions

### Extension `btree_gist`

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public;
```

### Function `approve_recovery_plan(bigint, bigint, bigint, text, text, boolean)`

```sql
CREATE FUNCTION public.approve_recovery_plan(p_plan bigint, p_candidate bigint, p_user bigint, p_key text, p_fingerprint text, p_confirmed boolean DEFAULT false) RETURNS text
    LANGUAGE plpgsql
    AS $$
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
```

### Function `log_audit(bigint, bigint, bigint, text, text, bigint, integer, text, jsonb, jsonb)`

```sql
CREATE FUNCTION public.log_audit(p_shg bigint, p_order bigint, p_actor bigint, p_action text, p_type text, p_id bigint, p_ver integer, p_reason text, p_old jsonb, p_new jsonb) RETURNS void
    LANGUAGE sql
    AS $$
  INSERT INTO audit_events(shg_id, order_id, actor_id, action, entity_type, entity_id, resulting_order_version, reason, old_values, new_values)
  VALUES (p_shg, p_order, p_actor, p_action, p_type, p_id, p_ver, p_reason, p_old, p_new) $$;
```

### Function `material_demand_at(bigint, timestamp with time zone, boolean)`

```sql
CREATE FUNCTION public.material_demand_at(p_material bigint, p_t timestamp with time zone, p_firm_only boolean) RETURNS numeric
    LANGUAGE sql STABLE
    AS $$
  SELECT COALESCE(SUM(remaining),0) FROM v_reservation_balance
   WHERE material_id = p_material AND status = 'active' AND needed_from <= p_t AND (NOT p_firm_only OR NOT is_conditional) $$;
```

### Function `material_supply_at(bigint, timestamp with time zone, boolean)`

```sql
CREATE FUNCTION public.material_supply_at(p_material bigint, p_t timestamp with time zone, p_incl_expected boolean) RETURNS numeric
    LANGUAGE sql STABLE
    AS $$
  SELECT COALESCE(SUM(CASE WHEN l.status = 'verified' THEN b.balance WHEN l.status = 'expected' AND p_incl_expected THEN l.qty_expected ELSE 0 END),0)
    FROM material_lots l JOIN v_lot_balance b ON b.id = l.id
   WHERE l.material_id = p_material AND l.available_at <= p_t AND l.status IN ('verified','expected') $$;
```

### Function `reopen_settlement(bigint, text, bigint)`

```sql
CREATE FUNCTION public.reopen_settlement(p_order bigint, p_reason text, p_user bigint) RETURNS void
    LANGUAGE plpgsql
    AS $$
DECLARE o orders%ROWTYPE;
BEGIN
  IF p_reason IS NULL OR length(btrim(p_reason)) = 0 THEN RAISE EXCEPTION 'a reason is required to reopen a settlement'; END IF;
  SELECT * INTO o FROM orders WHERE id = p_order FOR UPDATE;
  IF o.settled_at IS NULL THEN RAISE EXCEPTION 'order is not settled'; END IF;
  UPDATE orders SET settled_at = NULL, settled_by = NULL WHERE id = p_order;   -- last settlement JSON kept until re-settled
  PERFORM log_audit(o.shg_id, p_order, p_user, 'order.settlement_reopened', 'order', p_order, NULL, p_reason, o.settlement, NULL);
END $$;
```

### Function `reserve_material(bigint, bigint, numeric, timestamp with time zone, timestamp with time zone, boolean, bigint)`

```sql
CREATE FUNCTION public.reserve_material(p_order bigint, p_material bigint, p_qty numeric, p_from timestamp with time zone, p_until timestamp with time zone, p_conditional boolean, p_user bigint) RETURNS bigint
    LANGUAGE plpgsql
    AS $$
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
```

### Function `set_updated_at()`

```sql
CREATE FUNCTION public.set_updated_at() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
```

### Function `settle_order(bigint, jsonb, bigint)`

```sql
CREATE FUNCTION public.settle_order(p_order bigint, p_settlement jsonb, p_user bigint) RETURNS void
    LANGUAGE plpgsql
    AS $$
DECLARE o orders%ROWTYPE;
BEGIN
  SELECT * INTO o FROM orders WHERE id = p_order FOR UPDATE;
  IF o.settled_at IS NOT NULL THEN RAISE EXCEPTION 'order already settled; reopen first'; END IF;
  UPDATE orders SET settlement = p_settlement, settled_at = now(), settled_by = p_user, settlement_revision = settlement_revision + 1 WHERE id = p_order;
  PERFORM log_audit(o.shg_id, p_order, p_user, 'order.settled', 'order', p_order, NULL, NULL, o.settlement, p_settlement);
END $$;
```

### Function `trg_alloc_checks()`

```sql
CREATE FUNCTION public.trg_alloc_checks() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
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
```

### Function `trg_audit_append_only()`

```sql
CREATE FUNCTION public.trg_audit_append_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN RAISE EXCEPTION 'audit_events is append-only'; END $$;
```

### Function `trg_children_guard()`

```sql
CREATE FUNCTION public.trg_children_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE vid bigint;
BEGIN
  FOREACH vid IN ARRAY ARRAY[CASE WHEN TG_OP <> 'INSERT' THEN OLD.product_version_id END, CASE WHEN TG_OP <> 'DELETE' THEN NEW.product_version_id END] LOOP
    IF vid IS NOT NULL AND EXISTS (SELECT 1 FROM product_versions WHERE id = vid AND status = 'published') THEN
      RAISE EXCEPTION '% of published product version % is immutable', TG_TABLE_NAME, vid;
    END IF;
  END LOOP;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
```

### Function `trg_material_unit()`

```sql
CREATE FUNCTION public.trg_material_unit() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NEW.stock_unit <> OLD.stock_unit AND (EXISTS (SELECT 1 FROM bom_items WHERE material_id = OLD.id) OR EXISTS (SELECT 1 FROM material_lots WHERE material_id = OLD.id)) THEN
    RAISE EXCEPTION 'stock_unit is immutable once the material is used'; END IF;
  RETURN NEW;
END $$;
```

### Function `trg_mv_guard()`

```sql
CREATE FUNCTION public.trg_mv_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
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
```

### Function `trg_order_guard()`

```sql
CREATE FUNCTION public.trg_order_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NOT EXISTS (SELECT 1 FROM product_versions WHERE id = NEW.product_version_id AND status='published') THEN
      RAISE EXCEPTION 'orders must reference a published product version'; END IF;
  ELSIF NEW.product_version_id <> OLD.product_version_id AND OLD.status <> 'draft' THEN
    RAISE EXCEPTION 'product version of a non-draft order cannot change';
  END IF;
  RETURN NEW;
END $$;
```

### Function `trg_pe_guard()`

```sql
CREATE FUNCTION public.trg_pe_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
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
```

### Function `trg_pv_guard()`

```sql
CREATE FUNCTION public.trg_pv_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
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
```

### Function `trg_res_guard()`

```sql
CREATE FUNCTION public.trg_res_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE consumed numeric;
BEGIN
  SELECT COALESCE(-SUM(qty_delta),0) INTO consumed FROM inventory_movements WHERE reservation_id = NEW.id;
  IF consumed + NEW.qty_released > NEW.qty_reserved THEN
    RAISE EXCEPTION 'reservation % over-released: consumed % + released % > reserved %', NEW.id, consumed, NEW.qty_released, NEW.qty_reserved; END IF;
  RETURN NEW;
END $$;
```

### Function `trg_task_seq()`

```sql
CREATE FUNCTION public.trg_task_seq() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NEW.predecessor_id IS NOT NULL AND (SELECT seq FROM product_tasks WHERE id = NEW.predecessor_id) >= NEW.seq THEN
    RAISE EXCEPTION 'predecessor must have a lower seq (prevents cycles)'; END IF;
  RETURN NEW;
END $$;
```

### Function `yuktiflow_assign_default_variant()`

```sql
CREATE FUNCTION public.yuktiflow_assign_default_variant() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NEW.variant_id IS NULL THEN
    SELECT id INTO NEW.variant_id FROM product_variants
    WHERE product_id = NEW.product_id AND shg_id = NEW.shg_id AND is_default;
  END IF;
  RETURN NEW;
END $$;
```

### Function `yuktiflow_assign_legacy_item()`

```sql
CREATE FUNCTION public.yuktiflow_assign_legacy_item() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NEW.order_item_id IS NULL THEN
    SELECT id INTO NEW.order_item_id FROM order_items
    WHERE order_id = NEW.order_id AND shg_id = NEW.shg_id AND is_legacy_line;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM order_items WHERE id = NEW.order_item_id AND is_legacy_line) THEN
    RAISE EXCEPTION 'Additional order items cannot be allocated or reserved before backend cutover';
  END IF;
  RETURN NEW;
END $$;
```

### Function `yuktiflow_create_default_variant()`

```sql
CREATE FUNCTION public.yuktiflow_create_default_variant() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  INSERT INTO product_variants (shg_id, product_id, variant_name, is_default)
  VALUES (NEW.shg_id, NEW.id, 'Default', true);
  RETURN NEW;
END $$;
```

### Function `yuktiflow_disruption_shg()`

```sql
CREATE FUNCTION public.yuktiflow_disruption_shg() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NEW.shg_id IS NULL THEN
    SELECT shg_id INTO NEW.shg_id FROM orders WHERE id=NEW.order_id;
  END IF;
  RETURN NEW;
END $$;
```

### Function `yuktiflow_draft_additional_items()`

```sql
CREATE FUNCTION public.yuktiflow_draft_additional_items() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE parent orders%ROWTYPE;
BEGIN
  IF TG_OP = 'UPDATE' AND (OLD.order_id, OLD.shg_id, OLD.is_legacy_line)
     IS DISTINCT FROM (NEW.order_id, NEW.shg_id, NEW.is_legacy_line) THEN
    RAISE EXCEPTION 'An item cannot change its order or legacy designation';
  END IF;
  SELECT * INTO parent FROM orders WHERE id = NEW.order_id AND shg_id = NEW.shg_id FOR UPDATE;
  IF NOT NEW.is_legacy_line AND (parent.status <> 'draft' OR parent.settled_at IS NOT NULL) THEN
    RAISE EXCEPTION 'Additional items are draft-only before backend cutover';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM product_versions WHERE id = NEW.product_version_id AND status = 'published') THEN
    RAISE EXCEPTION 'Order items require a published manufacturing version';
  END IF;
  RETURN NEW;
END $$;
```

### Function `yuktiflow_lot_shg()`

```sql
CREATE FUNCTION public.yuktiflow_lot_shg() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NEW.shg_id IS NULL THEN
    SELECT shg_id INTO NEW.shg_id FROM materials WHERE id=NEW.material_id;
  END IF;
  RETURN NEW;
END $$;
```

### Function `yuktiflow_require_legacy_order()`

```sql
CREATE FUNCTION public.yuktiflow_require_legacy_order() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NEW.status <> 'draft' AND EXISTS (
    SELECT 1 FROM order_items WHERE order_id = NEW.id AND NOT is_legacy_line
  ) THEN
    RAISE EXCEPTION 'Multi-item orders must stay in draft before backend cutover';
  END IF;
  RETURN NEW;
END $$;
```

### Function `yuktiflow_sync_legacy_line()`

```sql
CREATE FUNCTION public.yuktiflow_sync_legacy_line() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  INSERT INTO order_items
    (shg_id, order_id, product_version_id, quantity, offered_unit_price, cost_snapshot, price_override_reason, is_legacy_line)
  VALUES (NEW.shg_id, NEW.id, NEW.product_version_id, NEW.quantity, NEW.offered_unit_price,
          NEW.cost_snapshot, NEW.price_override_reason, true)
  ON CONFLICT (order_id) WHERE is_legacy_line DO UPDATE SET
    product_version_id = EXCLUDED.product_version_id,
    quantity = EXCLUDED.quantity,
    offered_unit_price = EXCLUDED.offered_unit_price,
    cost_snapshot = EXCLUDED.cost_snapshot,
    price_override_reason = EXCLUDED.price_override_reason;
  RETURN NEW;
END $$;


SET default_tablespace = '';

SET default_table_access_method = heap;
```

### View `v_lot_balance`

```sql
CREATE VIEW public.v_lot_balance AS
 SELECT id,
    material_id,
    status,
    available_at,
    (COALESCE(qty_received, (0)::numeric) + COALESCE(( SELECT sum(m.qty_delta) AS sum
           FROM public.inventory_movements m
          WHERE (m.lot_id = l.id)), (0)::numeric)) AS balance
   FROM public.material_lots l;
```

### View `v_order_accepted`

```sql
CREATE VIEW public.v_order_accepted AS
 SELECT a.order_id,
    COALESCE(sum(p.accepted_qty), (0)::numeric) AS accepted_qty
   FROM ((public.work_allocations a
     JOIN public.product_tasks t ON (((t.id = a.task_id) AND t.is_final)))
     JOIN public.production_events p ON (((p.allocation_id = a.id) AND (p.voided_at IS NULL))))
  GROUP BY a.order_id;
```

### View `v_order_item_accepted`

```sql
CREATE VIEW public.v_order_item_accepted AS
 SELECT i.id AS order_item_id,
    i.order_id,
    i.shg_id,
    COALESCE(sum(p.accepted_qty), (0)::numeric) AS accepted_qty
   FROM (((public.order_items i
     LEFT JOIN public.work_allocations w ON ((w.order_item_id = i.id)))
     LEFT JOIN public.product_tasks t ON (((t.id = w.task_id) AND t.is_final)))
     LEFT JOIN public.production_events p ON (((p.allocation_id = w.id) AND (t.id IS NOT NULL) AND (p.voided_at IS NULL))))
  GROUP BY i.id, i.order_id, i.shg_id;
```

### View `v_reservation_balance`

```sql
CREATE VIEW public.v_reservation_balance AS
 SELECT id,
    order_id,
    material_id,
    status,
    needed_from,
    is_conditional,
    qty_reserved,
    qty_released,
    COALESCE((- ( SELECT sum(m.qty_delta) AS sum
           FROM public.inventory_movements m
          WHERE (m.reservation_id = r.id))), (0)::numeric) AS qty_consumed,
    ((qty_reserved - qty_released) - COALESCE((- ( SELECT sum(m.qty_delta) AS sum
           FROM public.inventory_movements m
          WHERE (m.reservation_id = r.id))), (0)::numeric)) AS remaining
   FROM public.material_reservations r;
```

## SQLite Stage 10 tables

Column types, defaults, checks, foreign keys and uniqueness rules appear in the table creation SQL. Explicit indexes and triggers for each table follow directly. Implicit SQLite indexes are represented by their originating table constraints.

### `ai_tool_calls`

```sql
CREATE TABLE ai_tool_calls (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL, order_id INTEGER, request_id text, tool_name text NOT NULL,
  args TEXT NOT NULL DEFAULT '{}' CHECK (args IS NULL OR json_valid(args)), result_summary TEXT CHECK (result_summary IS NULL OR json_valid(result_summary)), ok INTEGER NOT NULL CHECK (ok IN (0,1)), error text, duration_ms INTEGER,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)
);
```

- `(order_id, shg_id)` → `orders (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.

### `allocation_material_events`

```sql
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
```

- `(actor_id, shg_id)` → `users (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(inventory_movement_id)` → `inventory_movements (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(lot_id)` → `material_lots (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(reservation_id)` → `material_reservations (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(allocation_id)` → `work_allocations (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(shg_id)` → `shgs (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE INDEX ix_custody_lot ON allocation_material_events(lot_id);

CREATE INDEX ix_custody_reservation ON allocation_material_events(reservation_id);

CREATE INDEX ix_custody_allocation ON allocation_material_events(allocation_id);

CREATE TRIGGER material_custody_no_update BEFORE UPDATE ON allocation_material_events
BEGIN SELECT RAISE(ABORT,'Custody events are append-only'); END;

CREATE TRIGGER material_custody_no_delete BEFORE DELETE ON allocation_material_events
BEGIN SELECT RAISE(ABORT,'Custody events are append-only'); END;
```

### `audit_events`

```sql
CREATE TABLE audit_events (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id), order_id INTEGER, actor_id INTEGER REFERENCES users(id),
  action text NOT NULL, entity_type text, entity_id INTEGER, resulting_order_version INTEGER, reason text,
  old_values TEXT CHECK (old_values IS NULL OR json_valid(old_values)), new_values TEXT CHECK (new_values IS NULL OR json_valid(new_values)), created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)
);
```

- `(order_id, shg_id)` → `orders (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(actor_id)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(shg_id)` → `shgs (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE INDEX ix_audit_order ON audit_events (order_id, created_at);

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
```

### `bom_items`

```sql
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
```

- `(material_id, shg_id)` → `materials (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(product_version_id, shg_id)` → `product_versions (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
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
```

### `disruption_events`

```sql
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
```

- `(confirmed_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(entered_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(affected_lot_id)` → `material_lots (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(affected_material_id)` → `materials (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(affected_member_id)` → `members (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(order_id)` → `orders (id)`. Delete: NO ACTION. Update: NO ACTION.

### `inventory_movements`

```sql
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
```

- `(created_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(reverses_id)` → `inventory_movements (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(production_event_id)` → `production_events (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(reservation_id)` → `material_reservations (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(lot_id)` → `material_lots (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE INDEX ix_mv_lot ON inventory_movements (lot_id);

CREATE INDEX ix_mv_res ON inventory_movements (reservation_id);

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
```

### `material_lots`

```sql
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
```

- `(verified_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(material_id)` → `materials (id)`. Delete: NO ACTION. Update: NO ACTION.

### `material_reservations`

```sql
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
```

- `(lot_id, material_id)` → `material_lots (id, material_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(material_id, shg_id)` → `materials (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(order_id, shg_id)` → `orders (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(created_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE INDEX ix_res_material ON material_reservations (material_id, status, needed_from);
```

### `materials`

```sql
CREATE TABLE materials (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id), name text NOT NULL, category text, stock_unit text NOT NULL,
  archived_at TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (id, shg_id)
);
```

- `(shg_id)` → `shgs (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE UNIQUE INDEX uq_materials_name ON materials (shg_id, lower(name));
```

### `member_availability`

```sql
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
```

- `(confirmed_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(member_id)` → `members (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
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

CREATE TRIGGER availability_existing_allocations BEFORE UPDATE OF start_at,end_at,hours,status ON member_availability
WHEN EXISTS(SELECT 1 FROM work_allocations w WHERE w.availability_id=OLD.id AND w.status<>'cancelled'
  AND (NEW.status<>'confirmed' OR unixepoch(NEW.start_at,'subsec')>unixepoch(w.starts_at,'subsec')
       OR unixepoch(NEW.end_at,'subsec')<unixepoch(w.ends_at,'subsec')))
 OR round(COALESCE((SELECT sum(assigned_hours) FROM work_allocations WHERE availability_id=OLD.id AND status<>'cancelled'),0),8)>NEW.hours
BEGIN SELECT RAISE(ABORT,'availability_has_commitments'); END;
```

### `member_skills`

```sql
CREATE TABLE member_skills (
  id INTEGER PRIMARY KEY,
  member_id INTEGER NOT NULL REFERENCES members(id), skill_name text NOT NULL,
  proficiency text CHECK (proficiency IN ('basic','skilled','expert')),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
```

- `(member_id)` → `members (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE UNIQUE INDEX uq_member_skill ON member_skills (member_id, lower(skill_name));
```

### `members`

```sql
CREATE TABLE members (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id), name text NOT NULL, phone text, joined_on TEXT, notes text,
  archived_at TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), work_mode TEXT
  CHECK (work_mode IN ('home','centre','hybrid')),
  UNIQUE (id, shg_id)
);
```

- `(shg_id)` → `shgs (id)`. Delete: NO ACTION. Update: NO ACTION.

### `operation_requests`

```sql
CREATE TABLE operation_requests (
  shg_id INTEGER NOT NULL REFERENCES shgs(id),
  operation TEXT NOT NULL,
  request_key TEXT NOT NULL CHECK(length(trim(request_key))>0),
  payload_hash TEXT NOT NULL,
  response TEXT NOT NULL CHECK(json_valid(response)),
  PRIMARY KEY(shg_id,operation,request_key)
);
```

- `(shg_id)` → `shgs (id)`. Delete: NO ACTION. Update: NO ACTION.

### `order_dispatches`

```sql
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
```

- `(actor_id, shg_id)` → `users (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(order_id, shg_id)` → `orders (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE INDEX ix_dispatch_order ON order_dispatches(order_id);

CREATE TRIGGER dispatch_no_update BEFORE UPDATE ON order_dispatches
BEGIN SELECT RAISE(ABORT,'Dispatch records are append-only'); END;

CREATE TRIGGER dispatch_no_delete BEFORE DELETE ON order_dispatches
BEGIN SELECT RAISE(ABORT,'Dispatch records are append-only'); END;
```

### `order_items`

```sql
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
```

- `(product_version_id, shg_id)` → `product_versions (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(order_id, shg_id)` → `orders (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE UNIQUE INDEX one_legacy_line ON order_items(order_id) WHERE is_legacy=1;

CREATE TRIGGER extra_items_draft BEFORE INSERT ON order_items
WHEN NEW.is_legacy=0 AND NOT EXISTS(SELECT 1 FROM orders WHERE id=NEW.order_id AND status='draft')
BEGIN SELECT RAISE(ABORT,'additional_items_require_draft'); END;
```

### `orders`

```sql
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
```

- `(product_version_id, shg_id)` → `product_versions (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(settled_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(confirmed_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(shg_id)` → `shgs (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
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

CREATE TRIGGER order_primary_line AFTER INSERT ON orders BEGIN
  INSERT INTO order_items(shg_id,order_id,product_version_id,quantity,offered_unit_price,is_legacy)
  VALUES(NEW.shg_id,NEW.id,NEW.product_version_id,NEW.quantity,NEW.offered_unit_price,1);
END;

CREATE TRIGGER order_primary_line_update AFTER UPDATE OF quantity,offered_unit_price,product_version_id ON orders BEGIN
  UPDATE order_items SET quantity=NEW.quantity,offered_unit_price=NEW.offered_unit_price,
    product_version_id=NEW.product_version_id WHERE order_id=NEW.id AND is_legacy=1;
END;

CREATE TRIGGER extra_items_confirmation BEFORE UPDATE OF status ON orders
WHEN NEW.status NOT IN ('draft','cancelled') AND EXISTS(SELECT 1 FROM order_items WHERE order_id=NEW.id AND is_legacy=0)
BEGIN SELECT RAISE(ABORT,'multi_item_confirmation_pending'); END;
```

### `payments`

```sql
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
```

- `(member_id, shg_id)` → `members (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(order_id, shg_id)` → `orders (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(settlement_id)` → `settlement_revisions (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(voided_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(recorded_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE UNIQUE INDEX uq_settlement_payment_reference ON payments(shg_id,lower(trim(reference)))
WHERE settlement_id IS NOT NULL;

CREATE TRIGGER settlement_payment_approval BEFORE INSERT ON payments
WHEN NEW.settlement_id IS NOT NULL AND (
  NEW.party <> 'member' OR NOT EXISTS (
    SELECT 1 FROM settlement_revisions s JOIN json_each(s.statements) line
    WHERE s.id=NEW.settlement_id AND s.order_id=NEW.order_id AND s.shg_id=NEW.shg_id AND s.approved_at IS NOT NULL
      AND json_extract(line.value,'$.memberId')=NEW.member_id
  )
)
BEGIN SELECT RAISE(ABORT,'Payment requires the approved member settlement'); END;
```

### `product_attribute_sets`

```sql
CREATE TABLE product_attribute_sets (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id),
  name TEXT NOT NULL,
  definitions TEXT NOT NULL CHECK (json_valid(definitions) AND json_type(definitions)='object'),
  UNIQUE(shg_id,name), UNIQUE(id,shg_id)
);
```

- `(shg_id)` → `shgs (id)`. Delete: NO ACTION. Update: NO ACTION.

### `product_tasks`

```sql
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
```

- `(predecessor_id, product_version_id)` → `product_tasks (id, product_version_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(product_version_id)` → `product_versions (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE UNIQUE INDEX uq_one_final_task ON product_tasks (product_version_id) WHERE is_final;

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
```

### `product_variants`

```sql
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
```

- `(attribute_set_id, shg_id)` → `product_attribute_sets (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(product_id, shg_id)` → `products (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE UNIQUE INDEX one_default_variant ON product_variants(product_id) WHERE is_default=1;
```

### `product_versions`

```sql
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
```

- `(product_id, shg_id)` → `products (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(variant_id)` → `product_variants (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(published_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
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

CREATE TRIGGER product_version_variant_insert BEFORE INSERT ON product_versions
WHEN NEW.variant_id IS NOT NULL AND NOT EXISTS(
  SELECT 1 FROM product_variants WHERE id=NEW.variant_id AND product_id=NEW.product_id AND shg_id=NEW.shg_id
) BEGIN SELECT RAISE(ABORT,'variant_tenant_mismatch'); END;

CREATE TRIGGER product_version_variant_update BEFORE UPDATE ON product_versions
WHEN (OLD.status='published' AND NEW.variant_id IS NOT OLD.variant_id)
 OR (NEW.variant_id IS NOT NULL AND NOT EXISTS(
  SELECT 1 FROM product_variants WHERE id=NEW.variant_id AND product_id=NEW.product_id AND shg_id=NEW.shg_id
)) BEGIN SELECT RAISE(ABORT,'variant_version_conflict'); END;
```

### `production_batch_updates`

```sql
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
```

- `(reverses_id)` → `production_batch_updates (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(actor_id)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(allocation_id)` → `work_allocations (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE INDEX ix_batch_updates ON production_batch_updates(allocation_id,batch_ref,id);

CREATE TRIGGER batch_updates_immutable_update BEFORE UPDATE ON production_batch_updates
BEGIN SELECT RAISE(ABORT,'Batch updates are immutable'); END;

CREATE TRIGGER batch_updates_immutable_delete BEFORE DELETE ON production_batch_updates
BEGIN SELECT RAISE(ABORT,'Batch updates are immutable'); END;
```

### `production_events`

```sql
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
```

- `(voided_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(recorded_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(rework_of_id)` → `production_events (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(allocation_id)` → `work_allocations (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE INDEX ix_pe_alloc ON production_events (allocation_id);

CREATE INDEX ix_pe_parent ON production_events (rework_of_id);

CREATE TRIGGER append_only_production_delete BEFORE DELETE ON production_events
WHEN 1
BEGIN
  SELECT RAISE(ABORT, 'Void production events instead of deleting them');
END;
```

### `products`

```sql
CREATE TABLE products (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id), name text NOT NULL, category text, description text,
  archived_at TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (id, shg_id)
);
```

- `(shg_id)` → `shgs (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE UNIQUE INDEX uq_products_name ON products (shg_id, lower(name));

CREATE TRIGGER product_default_variant AFTER INSERT ON products BEGIN
  INSERT INTO product_variants(shg_id,product_id,name,is_default) VALUES(NEW.shg_id,NEW.id,'Default',1);
END;
```

### `quality_checks`

```sql
CREATE TABLE quality_checks (
  id INTEGER PRIMARY KEY,
  product_version_id INTEGER NOT NULL REFERENCES product_versions(id), name text NOT NULL, rule_text text NOT NULL,
  rework_task_id INTEGER,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (product_version_id, name),
  FOREIGN KEY (rework_task_id, product_version_id) REFERENCES product_tasks(id, product_version_id)
);
```

- `(rework_task_id, product_version_id)` → `product_tasks (id, product_version_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(product_version_id)` → `product_versions (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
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
```

### `recovery_candidates`

```sql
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
```

- `(plan_id)` → `recovery_plans (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE UNIQUE INDEX uq_one_approved_candidate ON recovery_candidates (plan_id) WHERE is_approved;
```

### `recovery_plans`

```sql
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
```

- `(disruption_id, order_id)` → `disruption_events (id, order_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(approved_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(created_by)` → `users (id)`. Delete: NO ACTION. Update: NO ACTION.
- `(order_id)` → `orders (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE UNIQUE INDEX uq_one_approved_plan ON recovery_plans (order_id, source_order_version) WHERE status = 'approved';
```

### `settlement_reviews`

```sql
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
```

- `(recorded_by, shg_id)` → `users (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(member_id, shg_id)` → `members (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(settlement_id)` → `settlement_revisions (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE INDEX ix_settlement_reviews ON settlement_reviews(settlement_id,member_id,id);

CREATE TRIGGER settlement_review_tenant BEFORE INSERT ON settlement_reviews
WHEN NOT EXISTS (SELECT 1 FROM settlement_revisions WHERE id=NEW.settlement_id AND shg_id=NEW.shg_id AND approved_at IS NULL)
BEGIN SELECT RAISE(ABORT,'Invalid settlement review context'); END;

CREATE TRIGGER settlement_review_no_update BEFORE UPDATE ON settlement_reviews
BEGIN SELECT RAISE(ABORT,'Settlement reviews are append-only'); END;

CREATE TRIGGER settlement_review_no_delete BEFORE DELETE ON settlement_reviews
BEGIN SELECT RAISE(ABORT,'Settlement reviews are append-only'); END;
```

### `settlement_revisions`

```sql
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
```

- `(approved_by, shg_id)` → `users (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(created_by, shg_id)` → `users (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(order_id, shg_id)` → `orders (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE TRIGGER settlement_snapshot_immutable BEFORE UPDATE ON settlement_revisions
WHEN OLD.approved_at IS NOT NULL OR NEW.id IS NOT OLD.id OR NEW.order_id IS NOT OLD.order_id
  OR NEW.shg_id IS NOT OLD.shg_id OR NEW.revision IS NOT OLD.revision
  OR NEW.fingerprint IS NOT OLD.fingerprint OR NEW.statements IS NOT OLD.statements
  OR NEW.source_version IS NOT OLD.source_version OR NEW.created_by IS NOT OLD.created_by
  OR NEW.created_at IS NOT OLD.created_at
BEGIN SELECT RAISE(ABORT,'Settlement snapshot is immutable'); END;

CREATE TRIGGER settlement_no_delete BEFORE DELETE ON settlement_revisions
BEGIN SELECT RAISE(ABORT,'Preserve settlement revision history'); END;
```

### `shgs`

```sql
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
```

### `users`

```sql
CREATE TABLE users (
  id INTEGER PRIMARY KEY,
  shg_id INTEGER NOT NULL REFERENCES shgs(id), full_name text NOT NULL, email text NOT NULL, phone text,
  password_hash text NOT NULL, role text NOT NULL DEFAULT 'coordinator' CHECK (role IN ('coordinator','viewer')),
  last_login_at TEXT, archived_at TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (id, shg_id)
);
```

- `(shg_id)` → `shgs (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE UNIQUE INDEX uq_users_email ON users (lower(email));
```

### `work_allocations`

```sql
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
```

- `(availability_id, member_id)` → `member_availability (id, member_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(member_id, shg_id)` → `members (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(order_id, shg_id)` → `orders (id, shg_id)`. Delete: NO ACTION. Update: NO ACTION.
- `(task_id)` → `product_tasks (id)`. Delete: NO ACTION. Update: NO ACTION.

```sql
CREATE INDEX ix_wa_order ON work_allocations (order_id);

CREATE INDEX ix_wa_avail ON work_allocations (availability_id);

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
```

## SQLite Stage 10 views

### `v_lot_balance`

```sql
CREATE VIEW v_lot_balance AS
SELECT l.id, l.material_id, l.status, l.available_at,
       COALESCE(l.qty_received,0) + COALESCE((SELECT SUM(qty_delta) FROM inventory_movements m WHERE m.lot_id = l.id),0) AS balance
FROM material_lots l;
```

### `v_reservation_balance`

```sql
CREATE VIEW v_reservation_balance AS
SELECT r.id, r.order_id, r.material_id, r.status, r.needed_from, r.is_conditional, r.qty_reserved, r.qty_released,
       COALESCE(-(SELECT SUM(qty_delta) FROM inventory_movements m WHERE m.reservation_id = r.id),0) AS qty_consumed,
       r.qty_reserved - r.qty_released - COALESCE(-(SELECT SUM(qty_delta) FROM inventory_movements m WHERE m.reservation_id = r.id),0) AS remaining
FROM material_reservations r;
```

### `v_product_version_variant`

```sql
CREATE VIEW v_product_version_variant AS
SELECT pv.id AS product_version_id, COALESCE(pv.variant_id,v.id) AS variant_id
FROM product_versions pv LEFT JOIN product_variants v ON v.product_id=pv.product_id AND v.is_default=1;
```

### `v_live_batch_updates`

```sql
CREATE VIEW v_live_batch_updates AS
SELECT p.* FROM production_batch_updates p WHERE p.stage<>'reverse'
AND NOT EXISTS (SELECT 1 FROM production_batch_updates r WHERE r.reverses_id=p.id);
```

### `v_order_accepted`

```sql
CREATE VIEW v_order_accepted AS
SELECT a.order_id,SUM(p.accepted_qty) AS accepted_qty
FROM work_allocations a JOIN product_tasks t ON t.id=a.task_id AND t.is_final
JOIN (
    SELECT allocation_id,accepted_qty FROM production_events WHERE voided_at IS NULL
    UNION ALL
    SELECT allocation_id,accepted AS accepted_qty FROM v_live_batch_updates WHERE stage IN ('inspect','reinspect')
) p ON p.allocation_id=a.id
GROUP BY a.order_id;
```

## YuktiFlow 2.0 Stage 1

The [Stage 1 audit and ER changes](YuktiFlow-2.0-Stage-1.md) describe Alembic revision yf20_001_actor_tenant. The December 4 PostgreSQL companion export is the pre-revision snapshot.

The [implemented Stage 1 ERD and table comparison](YuktiFlow-2.0-Implemented-ERD.md) reflects the verified PostgreSQL schema through yf20_006_configuration.
