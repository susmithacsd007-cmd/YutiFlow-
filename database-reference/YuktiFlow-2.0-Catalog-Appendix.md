# YuktiFlow PostgreSQL catalog appendix

Observed PostgreSQL 16.16, Alembic yf20_006_configuration, 58 business tables.
Source is the disposable migrated clone. Constraint definitions expose FK targets and defaults; where an FK omits an action, PostgreSQL uses NO ACTION.
A non-null FK requires a parent; an exact unique key on the child FK makes it one-to-one at most. Composite keys must be read together.
Row counts and business values are omitted.

## ai_tool_calls

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| order_id | bigint | YES | `—` |
| request_id | text | YES | `—` |
| tool_name | text | NO | `—` |
| args | jsonb | NO | `'{}'::jsonb` |
| result_summary | jsonb | YES | `—` |
| ok | boolean | NO | `—` |
| error | text | YES | `—` |
| duration_ms | integer | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `ai_tool_calls_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)` (validated: True)
- `ai_tool_calls_pkey` — `PRIMARY KEY (id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX ai_tool_calls_pkey ON public.ai_tool_calls USING btree (id)`

**Triggers**

- None.

## audit_events

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| order_id | bigint | YES | `—` |
| actor_id | bigint | YES | `—` |
| action | text | NO | `—` |
| entity_type | text | YES | `—` |
| entity_id | bigint | YES | `—` |
| resulting_order_version | integer | YES | `—` |
| reason | text | YES | `—` |
| old_values | jsonb | YES | `—` |
| new_values | jsonb | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `audit_events_actor_id_fkey` — `FOREIGN KEY (actor_id) REFERENCES users(id)` (validated: True)
- `audit_events_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)` (validated: True)
- `audit_events_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `fk_audit_actor_tenant` — `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `audit_events_pkey` — `PRIMARY KEY (id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX audit_events_pkey ON public.audit_events USING btree (id)`
- `CREATE INDEX ix_audit_order ON public.audit_events USING btree (order_id, created_at)`

**Triggers**

- `CREATE TRIGGER trg_audit_ro BEFORE DELETE OR UPDATE ON public.audit_events FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`

## bom_items

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| product_version_id | bigint | NO | `—` |
| material_id | bigint | NO | `—` |
| qty_per_basis | numeric | NO | `—` |
| basis | text | NO | `'unit'::text` |
| waste_factor | numeric | NO | `0` |
| unit_cost | numeric | NO | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `bom_items_basis_check` — `CHECK ((basis = ANY (ARRAY['unit'::text, 'batch'::text])))` (validated: True)
- `bom_items_qty_per_basis_check` — `CHECK ((qty_per_basis > (0)::numeric))` (validated: True)
- `bom_items_unit_cost_check` — `CHECK ((unit_cost >= (0)::numeric))` (validated: True)
- `bom_items_waste_factor_check` — `CHECK ((waste_factor >= (0)::numeric))` (validated: True)
- `bom_items_material_id_shg_id_fkey` — `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)` (validated: True)
- `bom_items_product_version_id_shg_id_fkey` — `FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id)` (validated: True)
- `bom_items_pkey` — `PRIMARY KEY (id)` (validated: True)
- `bom_items_product_version_id_material_id_key` — `UNIQUE (product_version_id, material_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX bom_items_pkey ON public.bom_items USING btree (id)`
- `CREATE UNIQUE INDEX bom_items_product_version_id_material_id_key ON public.bom_items USING btree (product_version_id, material_id)`

**Triggers**

- `CREATE TRIGGER trg_bom_guard BEFORE INSERT OR DELETE OR UPDATE ON public.bom_items FOR EACH ROW EXECUTE FUNCTION trg_children_guard()`
- `CREATE TRIGGER trg_bom_items_upd BEFORE UPDATE ON public.bom_items FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## business_event_outbox

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| event_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| published_at | timestamp with time zone | YES | `—` |
| attempts | integer | NO | `0` |

**Constraints**

- `business_event_outbox_attempts_check` — `CHECK ((attempts >= 0))` (validated: True)
- `business_event_outbox_event_id_shg_id_fkey` — `FOREIGN KEY (event_id, shg_id) REFERENCES business_events(id, shg_id)` (validated: True)
- `business_event_outbox_pkey` — `PRIMARY KEY (event_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX business_event_outbox_pkey ON public.business_event_outbox USING btree (event_id)`
- `CREATE INDEX ix20_outbox_pending ON public.business_event_outbox USING btree (event_id) WHERE (published_at IS NULL)`

**Triggers**

- None.

## business_events

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| event_type | text | NO | `—` |
| occurred_at | timestamp with time zone | NO | `now()` |
| order_id | bigint | YES | `—` |
| actor_id | bigint | YES | `—` |
| deduplication_key | text | NO | `—` |
| payload | jsonb | NO | `—` |

**Constraints**

- `business_events_deduplication_key_check` — `CHECK ((btrim(deduplication_key) <> ''::text))` (validated: True)
- `business_events_event_type_check` — `CHECK ((btrim(event_type) <> ''::text))` (validated: True)
- `business_events_payload_check` — `CHECK ((jsonb_typeof(payload) = 'object'::text))` (validated: True)
- `business_events_actor_id_shg_id_fkey` — `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `business_events_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)` (validated: True)
- `business_events_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `business_events_pkey` — `PRIMARY KEY (id)` (validated: True)
- `business_events_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)
- `business_events_shg_id_deduplication_key_key` — `UNIQUE (shg_id, deduplication_key)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX business_events_id_shg_id_key ON public.business_events USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX business_events_pkey ON public.business_events USING btree (id)`
- `CREATE UNIQUE INDEX business_events_shg_id_deduplication_key_key ON public.business_events USING btree (shg_id, deduplication_key)`

**Triggers**

- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.business_events FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_outbox AFTER INSERT ON public.business_events FOR EACH ROW EXECUTE FUNCTION yf20_enqueue_event()`

## disruption_events

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| order_id | bigint | NO | `—` |
| type | text | NO | `—` |
| source | text | NO | `'form'::text` |
| raw_message | text | YES | `—` |
| extracted | jsonb | NO | `'{"schema_version": 1}'::jsonb` |
| confidence | numeric | YES | `—` |
| affected_member_id | bigint | YES | `—` |
| affected_material_id | bigint | YES | `—` |
| affected_lot_id | bigint | YES | `—` |
| effective_from | timestamp with time zone | YES | `—` |
| effective_to | timestamp with time zone | YES | `—` |
| status | text | NO | `'pending'::text` |
| entered_by | bigint | YES | `—` |
| confirmed_by | bigint | YES | `—` |
| confirmed_at | timestamp with time zone | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |
| shg_id | bigint | NO | `—` |

**Constraints**

- `ck_dis_ai` — `CHECK (((source <> 'ai_extracted'::text) OR (status <> 'applied'::text) OR (confirmed_by IS NOT NULL)))` (validated: True)
- `ck_dis_conf` — `CHECK (((status = ANY (ARRAY['pending'::text, 'rejected'::text])) OR ((confirmed_by IS NOT NULL) AND (confirmed_at IS NOT NULL))))` (validated: True)
- `ck_dis_json` — `CHECK (((jsonb_typeof(extracted) = 'object'::text) AND (extracted ? 'schema_version'::text)))` (validated: True)
- `disruption_events_confidence_check` — `CHECK (((confidence >= (0)::numeric) AND (confidence <= (1)::numeric)))` (validated: True)
- `disruption_events_source_check` — `CHECK ((source = ANY (ARRAY['form'::text, 'ai_extracted'::text])))` (validated: True)
- `disruption_events_status_check` — `CHECK ((status = ANY (ARRAY['pending'::text, 'confirmed'::text, 'rejected'::text, 'applied'::text])))` (validated: True)
- `disruption_events_type_check` — `CHECK ((type = ANY (ARRAY['material_delay'::text, 'material_shortage'::text, 'member_unavailable'::text, 'quality_failure'::text, 'deadline_change'::text, 'quantity_change'::text, 'other'::text])))` (validated: True)
- `disruption_events_affected_lot_id_fkey` — `FOREIGN KEY (affected_lot_id) REFERENCES material_lots(id)` (validated: True)
- `disruption_events_affected_material_id_fkey` — `FOREIGN KEY (affected_material_id) REFERENCES materials(id)` (validated: True)
- `disruption_events_affected_member_id_fkey` — `FOREIGN KEY (affected_member_id) REFERENCES members(id)` (validated: True)
- `disruption_events_confirmed_by_fkey` — `FOREIGN KEY (confirmed_by) REFERENCES users(id)` (validated: True)
- `disruption_events_entered_by_fkey` — `FOREIGN KEY (entered_by) REFERENCES users(id)` (validated: True)
- `disruption_events_order_id_fkey` — `FOREIGN KEY (order_id) REFERENCES orders(id)` (validated: True)
- `fk_disruption_confirmed_by_tenant` — `FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `fk_disruption_entered_by_tenant` — `FOREIGN KEY (entered_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `fk_disruption_lot_material` — `FOREIGN KEY (affected_lot_id, affected_material_id) REFERENCES material_lots(id, material_id)` (validated: True)
- `fk_disruption_lot_tenant` — `FOREIGN KEY (affected_lot_id, shg_id) REFERENCES material_lots(id, shg_id)` (validated: True)
- `fk_disruption_material_tenant` — `FOREIGN KEY (affected_material_id, shg_id) REFERENCES materials(id, shg_id)` (validated: True)
- `fk_disruption_member_tenant` — `FOREIGN KEY (affected_member_id, shg_id) REFERENCES members(id, shg_id)` (validated: True)
- `fk_disruption_order_tenant` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)` (validated: True)
- `disruption_events_pkey` — `PRIMARY KEY (id)` (validated: True)
- `disruption_events_id_order_id_key` — `UNIQUE (id, order_id)` (validated: True)
- `uq20_disruption_events_tenant` — `UNIQUE (id, shg_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX disruption_events_id_order_id_key ON public.disruption_events USING btree (id, order_id)`
- `CREATE UNIQUE INDEX disruption_events_pkey ON public.disruption_events USING btree (id)`
- `CREATE UNIQUE INDEX uq20_disruption_events_tenant ON public.disruption_events USING btree (id, shg_id)`

**Triggers**

- `CREATE TRIGGER trg_disruption_events_upd BEFORE UPDATE ON public.disruption_events FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER trg_disruption_tenant BEFORE INSERT ON public.disruption_events FOR EACH ROW EXECUTE FUNCTION yuktiflow_disruption_shg()`

## equipment

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| location_id | bigint | NO | `—` |
| name | text | NO | `—` |

**Constraints**

- `equipment_name_check` — `CHECK ((btrim(name) <> ''::text))` (validated: True)
- `equipment_location_id_shg_id_fkey` — `FOREIGN KEY (location_id, shg_id) REFERENCES stock_locations(id, shg_id)` (validated: True)
- `equipment_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `equipment_pkey` — `PRIMARY KEY (id)` (validated: True)
- `equipment_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)
- `equipment_location_id_name_key` — `UNIQUE (location_id, name)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX equipment_id_shg_id_key ON public.equipment USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX equipment_location_id_name_key ON public.equipment USING btree (location_id, name)`
- `CREATE UNIQUE INDEX equipment_pkey ON public.equipment USING btree (id)`

**Triggers**

- None.

## equipment_reservations

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| equipment_id | bigint | NO | `—` |
| batch_id | bigint | NO | `—` |
| order_item_id | bigint | NO | `—` |
| product_version_id | bigint | NO | `—` |
| starts_at | timestamp with time zone | NO | `—` |
| ends_at | timestamp with time zone | NO | `—` |
| cancelled_at | timestamp with time zone | YES | `—` |

**Constraints**

- `equipment_reservations_check` — `CHECK ((ends_at > starts_at))` (validated: True)
- `equipment_reservations_batch_id_order_item_id_product_vers_fkey` — `FOREIGN KEY (batch_id, order_item_id, product_version_id, shg_id) REFERENCES production_batches(id, order_item_id, product_version_id, shg_id)` (validated: True)
- `equipment_reservations_equipment_id_shg_id_fkey` — `FOREIGN KEY (equipment_id, shg_id) REFERENCES equipment(id, shg_id)` (validated: True)
- `equipment_reservations_pkey` — `PRIMARY KEY (id)` (validated: True)
- `equipment_reservations_equipment_id_tstzrange_excl` — `EXCLUDE USING gist (equipment_id WITH =, tstzrange(starts_at, ends_at, '[)'::text) WITH &&) WHERE ((cancelled_at IS NULL))` (validated: True)

**Indexes**

- `CREATE INDEX equipment_reservations_equipment_id_tstzrange_excl ON public.equipment_reservations USING gist (equipment_id, tstzrange(starts_at, ends_at, '[)'::text)) WHERE (cancelled_at IS NULL)`
- `CREATE UNIQUE INDEX equipment_reservations_pkey ON public.equipment_reservations USING btree (id)`
- `CREATE INDEX ix20_equipment_batch ON public.equipment_reservations USING btree (batch_id)`

**Triggers**

- None.

## financial_policies

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| shg_id | bigint | NO | `—` |
| version | integer | NO | `—` |
| pricing_method | text | YES | `—` |
| profit_target | numeric | YES | `—` |
| minimum_voters | integer | YES | `—` |
| minimum_yes_fraction | numeric | YES | `—` |
| created_by | bigint | NO | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `financial_policies_check` — `CHECK (((profit_target >= (0)::numeric) AND ((pricing_method <> 'margin'::text) OR (profit_target < (1)::numeric))))` (validated: True)
- `financial_policies_check1` — `CHECK (((minimum_voters IS NULL) = (minimum_yes_fraction IS NULL)))` (validated: True)
- `financial_policies_check2` — `CHECK (((pricing_method IS NULL) = (profit_target IS NULL)))` (validated: True)
- `financial_policies_minimum_voters_check` — `CHECK ((minimum_voters > 0))` (validated: True)
- `financial_policies_minimum_yes_fraction_check` — `CHECK (((minimum_yes_fraction > (0)::numeric) AND (minimum_yes_fraction <= (1)::numeric)))` (validated: True)
- `financial_policies_pricing_method_check` — `CHECK ((pricing_method = ANY (ARRAY['margin'::text, 'markup'::text])))` (validated: True)
- `financial_policies_version_check` — `CHECK ((version > 0))` (validated: True)
- `financial_policies_created_by_shg_id_fkey` — `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `financial_policies_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `financial_policies_pkey` — `PRIMARY KEY (shg_id, version)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX financial_policies_pkey ON public.financial_policies USING btree (shg_id, version)`

**Triggers**

- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.financial_policies FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`

## inventory_movements

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| lot_id | bigint | NO | `—` |
| reservation_id | bigint | YES | `—` |
| production_event_id | bigint | YES | `—` |
| type | text | NO | `—` |
| qty_delta | numeric | NO | `—` |
| reverses_id | bigint | YES | `—` |
| reason | text | YES | `—` |
| moved_at | timestamp with time zone | NO | `now()` |
| created_by | bigint | YES | `—` |
| shg_id | bigint | NO | `—` |

**Constraints**

- `ck_mv_rev` — `CHECK (((type = 'reversal'::text) = (reverses_id IS NOT NULL)))` (validated: True)
- `ck_mv_sign` — `CHECK ((((type = ANY (ARRAY['consume'::text, 'waste'::text])) AND (qty_delta < (0)::numeric)) OR ((type = 'reversal'::text) AND (qty_delta > (0)::numeric)) OR (type = 'adjust'::text)))` (validated: True)
- `inventory_movements_qty_delta_check` — `CHECK ((qty_delta <> (0)::numeric))` (validated: True)
- `inventory_movements_type_check` — `CHECK ((type = ANY (ARRAY['consume'::text, 'waste'::text, 'adjust'::text, 'reversal'::text])))` (validated: True)
- `fk20_inventory_movements_created_by` — `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `fk20_inventory_movements_parent` — `FOREIGN KEY (lot_id, shg_id) REFERENCES material_lots(id, shg_id)` (validated: True)
- `fk20_inventory_movements_production_event_id` — `FOREIGN KEY (production_event_id, shg_id) REFERENCES production_events(id, shg_id)` (validated: True)
- `fk20_inventory_movements_reservation_id` — `FOREIGN KEY (reservation_id, shg_id) REFERENCES material_reservations(id, shg_id)` (validated: True)
- `fk20_inventory_movements_reverses_id` — `FOREIGN KEY (reverses_id, shg_id) REFERENCES inventory_movements(id, shg_id)` (validated: True)
- `inventory_movements_created_by_fkey` — `FOREIGN KEY (created_by) REFERENCES users(id)` (validated: True)
- `inventory_movements_lot_id_fkey` — `FOREIGN KEY (lot_id) REFERENCES material_lots(id)` (validated: True)
- `inventory_movements_production_event_id_fkey` — `FOREIGN KEY (production_event_id) REFERENCES production_events(id)` (validated: True)
- `inventory_movements_reservation_id_fkey` — `FOREIGN KEY (reservation_id) REFERENCES material_reservations(id)` (validated: True)
- `inventory_movements_reverses_id_fkey` — `FOREIGN KEY (reverses_id) REFERENCES inventory_movements(id)` (validated: True)
- `inventory_movements_pkey` — `PRIMARY KEY (id)` (validated: True)
- `inventory_movements_reverses_id_key` — `UNIQUE (reverses_id)` (validated: True)
- `uq20_inventory_movements_tenant` — `UNIQUE (id, shg_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX inventory_movements_pkey ON public.inventory_movements USING btree (id)`
- `CREATE UNIQUE INDEX inventory_movements_reverses_id_key ON public.inventory_movements USING btree (reverses_id)`
- `CREATE INDEX ix20_inventory_movements_scope ON public.inventory_movements USING btree (shg_id, lot_id)`
- `CREATE INDEX ix_mv_lot ON public.inventory_movements USING btree (lot_id)`
- `CREATE INDEX ix_mv_res ON public.inventory_movements USING btree (reservation_id)`
- `CREATE UNIQUE INDEX uq20_inventory_movements_tenant ON public.inventory_movements USING btree (id, shg_id)`

**Triggers**

- `CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.inventory_movements FOR EACH ROW EXECUTE FUNCTION yf20_inherit_tenant('lot_id', 'material_lots')`
- `CREATE TRIGGER ab_yf20_commitment_protection BEFORE INSERT ON public.inventory_movements FOR EACH ROW EXECUTE FUNCTION yf20_protect_lot_commitments()`
- `CREATE TRIGGER trg_mv_guard BEFORE INSERT OR DELETE OR UPDATE ON public.inventory_movements FOR EACH ROW EXECUTE FUNCTION trg_mv_guard()`

## material_lot_commitments

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| shg_id | bigint | NO | `—` |
| reservation_id | bigint | NO | `—` |
| material_id | bigint | NO | `—` |
| lot_id | bigint | NO | `—` |
| quantity | numeric | NO | `—` |
| recorded_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `material_lot_commitments_quantity_check` — `CHECK ((quantity > (0)::numeric))` (validated: True)
- `material_lot_commitments_lot_id_material_id_shg_id_fkey` — `FOREIGN KEY (lot_id, material_id, shg_id) REFERENCES material_lots(id, material_id, shg_id)` (validated: True)
- `material_lot_commitments_reservation_id_material_id_shg_id_fkey` — `FOREIGN KEY (reservation_id, material_id, shg_id) REFERENCES material_reservations(id, material_id, shg_id)` (validated: True)
- `material_lot_commitments_pkey` — `PRIMARY KEY (reservation_id, lot_id)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_commitment_lot ON public.material_lot_commitments USING btree (lot_id)`
- `CREATE UNIQUE INDEX material_lot_commitments_pkey ON public.material_lot_commitments USING btree (reservation_id, lot_id)`

**Triggers**

- `CREATE TRIGGER yf20_lot_commitment BEFORE INSERT ON public.material_lot_commitments FOR EACH ROW EXECUTE FUNCTION yf20_guard_lot_commitment()`
- `CREATE TRIGGER yf20_resource_history BEFORE DELETE OR UPDATE ON public.material_lot_commitments FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`

## material_lots

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| material_id | bigint | NO | `—` |
| supplier_name | text | YES | `—` |
| qty_expected | numeric | NO | `—` |
| qty_received | numeric | YES | `—` |
| unit_cost | numeric | NO | `—` |
| status | text | NO | `'expected'::text` |
| available_at | timestamp with time zone | NO | `—` |
| eta_source | text | YES | `—` |
| eta_confirmed | boolean | NO | `false` |
| received_at | timestamp with time zone | YES | `—` |
| verified_at | timestamp with time zone | YES | `—` |
| verified_by | bigint | YES | `—` |
| notes | text | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |
| shg_id | bigint | NO | `—` |
| location_id | bigint | YES | `—` |
| expires_at | timestamp with time zone | YES | `—` |
| quality_status | text | YES | `—` |

**Constraints**

- `ck_lot_status` — `CHECK ((((status = ANY (ARRAY['expected'::text, 'cancelled'::text])) AND (qty_received IS NULL)) OR ((status = 'received'::text) AND (qty_received IS NOT NULL) AND (received_at IS NOT NULL)) OR ((status = 'verified'::text) AND (qty_received IS NOT NULL) AND (received_at IS NOT NULL) AND (verified_at IS NOT NULL) AND (verified_by IS NOT NULL))))` (validated: True)
- `material_lots_eta_source_check` — `CHECK ((eta_source = ANY (ARRAY['supplier'::text, 'coordinator'::text])))` (validated: True)
- `material_lots_qty_expected_check` — `CHECK ((qty_expected >= (0)::numeric))` (validated: True)
- `material_lots_qty_received_check` — `CHECK ((qty_received >= (0)::numeric))` (validated: True)
- `material_lots_quality_status_check` — `CHECK ((quality_status = ANY (ARRAY['pending'::text, 'accepted'::text, 'rejected'::text])))` (validated: True)
- `material_lots_status_check` — `CHECK ((status = ANY (ARRAY['expected'::text, 'received'::text, 'verified'::text, 'cancelled'::text])))` (validated: True)
- `material_lots_unit_cost_check` — `CHECK ((unit_cost >= (0)::numeric))` (validated: True)
- `fk20_lot_location` — `FOREIGN KEY (location_id, shg_id) REFERENCES stock_locations(id, shg_id)` (validated: True)
- `fk_lot_material_tenant` — `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)` (validated: True)
- `fk_lot_verifier_tenant` — `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `material_lots_material_id_fkey` — `FOREIGN KEY (material_id) REFERENCES materials(id)` (validated: True)
- `material_lots_verified_by_fkey` — `FOREIGN KEY (verified_by) REFERENCES users(id)` (validated: True)
- `material_lots_pkey` — `PRIMARY KEY (id)` (validated: True)
- `material_lots_id_material_id_key` — `UNIQUE (id, material_id)` (validated: True)
- `uq20_lot_material_scope` — `UNIQUE (id, material_id, shg_id)` (validated: True)
- `uq_lot_tenant` — `UNIQUE (id, shg_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX material_lots_id_material_id_key ON public.material_lots USING btree (id, material_id)`
- `CREATE UNIQUE INDEX material_lots_pkey ON public.material_lots USING btree (id)`
- `CREATE UNIQUE INDEX uq20_lot_material_scope ON public.material_lots USING btree (id, material_id, shg_id)`
- `CREATE UNIQUE INDEX uq_lot_tenant ON public.material_lots USING btree (id, shg_id)`

**Triggers**

- `CREATE TRIGGER trg_lot_tenant BEFORE INSERT ON public.material_lots FOR EACH ROW EXECUTE FUNCTION yuktiflow_lot_shg()`
- `CREATE TRIGGER trg_material_lots_upd BEFORE UPDATE ON public.material_lots FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## material_reservations

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| order_id | bigint | NO | `—` |
| material_id | bigint | NO | `—` |
| lot_id | bigint | YES | `—` |
| qty_reserved | numeric | NO | `—` |
| qty_released | numeric | NO | `0` |
| needed_from | timestamp with time zone | NO | `—` |
| needed_until | timestamp with time zone | YES | `—` |
| is_conditional | boolean | NO | `false` |
| status | text | NO | `'active'::text` |
| reason | text | YES | `—` |
| created_by | bigint | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |
| order_item_id | bigint | NO | `—` |

**Constraints**

- `ck_res_released` — `CHECK ((qty_released <= qty_reserved))` (validated: True)
- `ck_res_window` — `CHECK (((needed_until IS NULL) OR (needed_until > needed_from)))` (validated: True)
- `material_reservations_qty_released_check` — `CHECK ((qty_released >= (0)::numeric))` (validated: True)
- `material_reservations_qty_reserved_check` — `CHECK ((qty_reserved > (0)::numeric))` (validated: True)
- `material_reservations_status_check` — `CHECK ((status = ANY (ARRAY['active'::text, 'fulfilled'::text, 'released'::text, 'cancelled'::text])))` (validated: True)
- `fk_reservation_creator_tenant` — `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `fk_reservation_order_item` — `FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES order_items(id, order_id, shg_id)` (validated: True)
- `material_reservations_created_by_fkey` — `FOREIGN KEY (created_by) REFERENCES users(id)` (validated: True)
- `material_reservations_lot_id_material_id_fkey` — `FOREIGN KEY (lot_id, material_id) REFERENCES material_lots(id, material_id)` (validated: True)
- `material_reservations_material_id_shg_id_fkey` — `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)` (validated: True)
- `material_reservations_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)` (validated: True)
- `material_reservations_pkey` — `PRIMARY KEY (id)` (validated: True)
- `material_reservations_id_material_id_key` — `UNIQUE (id, material_id)` (validated: True)
- `uq20_material_reservations_tenant` — `UNIQUE (id, shg_id)` (validated: True)
- `uq20_res_material_scope` — `UNIQUE (id, material_id, shg_id)` (validated: True)

**Indexes**

- `CREATE INDEX ix_res_material ON public.material_reservations USING btree (material_id, status, needed_from)`
- `CREATE INDEX ix_reservation_order_item ON public.material_reservations USING btree (order_item_id)`
- `CREATE UNIQUE INDEX material_reservations_id_material_id_key ON public.material_reservations USING btree (id, material_id)`
- `CREATE UNIQUE INDEX material_reservations_pkey ON public.material_reservations USING btree (id)`
- `CREATE UNIQUE INDEX uq20_material_reservations_tenant ON public.material_reservations USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX uq20_res_material_scope ON public.material_reservations USING btree (id, material_id, shg_id)`

**Triggers**

- `CREATE TRIGGER trg_material_reservations_upd BEFORE UPDATE ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER trg_res_guard BEFORE UPDATE ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION trg_res_guard()`
- `CREATE TRIGGER trg_res_legacy_item BEFORE INSERT OR UPDATE OF order_item_id, order_id ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION yuktiflow_assign_legacy_item()`

## materials

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| name | text | NO | `—` |
| category | text | YES | `—` |
| stock_unit | text | NO | `—` |
| archived_at | timestamp with time zone | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `materials_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `materials_pkey` — `PRIMARY KEY (id)` (validated: True)
- `materials_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX materials_id_shg_id_key ON public.materials USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX materials_pkey ON public.materials USING btree (id)`
- `CREATE UNIQUE INDEX uq_materials_name ON public.materials USING btree (shg_id, lower(name))`

**Triggers**

- `CREATE TRIGGER trg_material_unit BEFORE UPDATE ON public.materials FOR EACH ROW EXECUTE FUNCTION trg_material_unit()`
- `CREATE TRIGGER trg_materials_upd BEFORE UPDATE ON public.materials FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## member_availability

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| member_id | bigint | NO | `—` |
| start_at | timestamp with time zone | NO | `—` |
| end_at | timestamp with time zone | NO | `—` |
| hours | numeric | NO | `—` |
| status | text | NO | `'proposed'::text` |
| confirmed_by | bigint | YES | `—` |
| confirmed_at | timestamp with time zone | YES | `—` |
| note | text | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |
| shg_id | bigint | NO | `—` |

**Constraints**

- `ck_av_confirmed` — `CHECK (((status <> 'confirmed'::text) OR ((confirmed_by IS NOT NULL) AND (confirmed_at IS NOT NULL))))` (validated: True)
- `ck_av_hours` — `CHECK (((hours > (0)::numeric) AND (hours <= (EXTRACT(epoch FROM (end_at - start_at)) / 3600.0))))` (validated: True)
- `ck_av_window` — `CHECK ((end_at > start_at))` (validated: True)
- `member_availability_status_check` — `CHECK ((status = ANY (ARRAY['proposed'::text, 'confirmed'::text, 'cancelled'::text])))` (validated: True)
- `fk20_member_availability_confirmed_by` — `FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `fk20_member_availability_parent` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)` (validated: True)
- `member_availability_confirmed_by_fkey` — `FOREIGN KEY (confirmed_by) REFERENCES users(id)` (validated: True)
- `member_availability_member_id_fkey` — `FOREIGN KEY (member_id) REFERENCES members(id)` (validated: True)
- `member_availability_pkey` — `PRIMARY KEY (id)` (validated: True)
- `member_availability_id_member_id_key` — `UNIQUE (id, member_id)` (validated: True)
- `uq20_member_availability_tenant` — `UNIQUE (id, shg_id)` (validated: True)
- `ex_av_no_overlap` — `EXCLUDE USING gist (member_id WITH =, tstzrange(start_at, end_at, '[)'::text) WITH &&) WHERE ((status <> 'cancelled'::text))` (validated: True)

**Indexes**

- `CREATE INDEX ex_av_no_overlap ON public.member_availability USING gist (member_id, tstzrange(start_at, end_at, '[)'::text)) WHERE (status <> 'cancelled'::text)`
- `CREATE INDEX ix20_member_availability_scope ON public.member_availability USING btree (shg_id, member_id)`
- `CREATE UNIQUE INDEX member_availability_id_member_id_key ON public.member_availability USING btree (id, member_id)`
- `CREATE UNIQUE INDEX member_availability_pkey ON public.member_availability USING btree (id)`
- `CREATE UNIQUE INDEX uq20_member_availability_tenant ON public.member_availability USING btree (id, shg_id)`

**Triggers**

- `CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.member_availability FOR EACH ROW EXECUTE FUNCTION yf20_inherit_tenant('member_id', 'members')`
- `CREATE TRIGGER trg_member_availability_upd BEFORE UPDATE ON public.member_availability FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## member_skills

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| member_id | bigint | NO | `—` |
| skill_name | text | NO | `—` |
| proficiency | text | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `member_skills_proficiency_check` — `CHECK ((proficiency = ANY (ARRAY['basic'::text, 'skilled'::text, 'expert'::text])))` (validated: True)
- `member_skills_member_id_fkey` — `FOREIGN KEY (member_id) REFERENCES members(id)` (validated: True)
- `member_skills_pkey` — `PRIMARY KEY (id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX member_skills_pkey ON public.member_skills USING btree (id)`
- `CREATE UNIQUE INDEX uq_member_skill ON public.member_skills USING btree (member_id, lower(skill_name))`

**Triggers**

- None.

## members

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| name | text | NO | `—` |
| phone | text | YES | `—` |
| joined_on | date | YES | `—` |
| notes | text | YES | `—` |
| archived_at | timestamp with time zone | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |
| work_mode | text | YES | `—` |
| user_id | bigint | YES | `—` |

**Constraints**

- `members_work_mode_check` — `CHECK ((work_mode = ANY (ARRAY['home'::text, 'centre'::text, 'hybrid'::text])))` (validated: True)
- `fk_member_user_tenant` — `FOREIGN KEY (user_id, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `members_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `members_pkey` — `PRIMARY KEY (id)` (validated: True)
- `members_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)
- `uq_member_user` — `UNIQUE (user_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX members_id_shg_id_key ON public.members USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX members_pkey ON public.members USING btree (id)`
- `CREATE UNIQUE INDEX uq_member_user ON public.members USING btree (user_id)`

**Triggers**

- `CREATE TRIGGER trg_members_upd BEFORE UPDATE ON public.members FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## onboarding_sessions

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| resume_token_hash | bytea | NO | `—` |
| questionnaire_version | integer | NO | `—` |
| answers | jsonb | NO | `'{}'::jsonb` |
| revision | integer | NO | `1` |
| language | text | NO | `'en'::text` |
| expires_at | timestamp with time zone | NO | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| confirmed_at | timestamp with time zone | YES | `—` |
| shg_id | bigint | YES | `—` |
| confirmed_by | bigint | YES | `—` |

**Constraints**

- `onboarding_sessions_answers_check` — `CHECK ((jsonb_typeof(answers) = 'object'::text))` (validated: True)
- `onboarding_sessions_check` — `CHECK ((expires_at > created_at))` (validated: True)
- `onboarding_sessions_check1` — `CHECK ((((confirmed_at IS NULL) AND (shg_id IS NULL) AND (confirmed_by IS NULL)) OR ((confirmed_at IS NOT NULL) AND (shg_id IS NOT NULL) AND (confirmed_by IS NOT NULL) AND ((confirmed_at >= created_at) AND (confirmed_at <= expires_at)))))` (validated: True)
- `onboarding_sessions_questionnaire_version_check` — `CHECK ((questionnaire_version > 0))` (validated: True)
- `onboarding_sessions_resume_token_hash_check` — `CHECK ((octet_length(resume_token_hash) = 32))` (validated: True)
- `onboarding_sessions_revision_check` — `CHECK ((revision > 0))` (validated: True)
- `onboarding_sessions_confirmed_by_shg_id_fkey` — `FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `onboarding_sessions_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `onboarding_sessions_pkey` — `PRIMARY KEY (id)` (validated: True)
- `onboarding_sessions_resume_token_hash_key` — `UNIQUE (resume_token_hash)` (validated: True)
- `onboarding_sessions_shg_id_key` — `UNIQUE (shg_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX onboarding_sessions_pkey ON public.onboarding_sessions USING btree (id)`
- `CREATE UNIQUE INDEX onboarding_sessions_resume_token_hash_key ON public.onboarding_sessions USING btree (resume_token_hash)`
- `CREATE UNIQUE INDEX onboarding_sessions_shg_id_key ON public.onboarding_sessions USING btree (shg_id)`

**Triggers**

- None.

## operation_requests

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| shg_id | bigint | NO | `—` |
| actor_id | bigint | NO | `—` |
| operation | text | NO | `—` |
| request_key | text | NO | `—` |
| payload_hash | bytea | NO | `—` |
| response | jsonb | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `operation_requests_operation_check` — `CHECK ((btrim(operation) <> ''::text))` (validated: True)
- `operation_requests_payload_hash_check` — `CHECK ((octet_length(payload_hash) = 32))` (validated: True)
- `operation_requests_request_key_check` — `CHECK ((btrim(request_key) <> ''::text))` (validated: True)
- `operation_requests_actor_id_shg_id_fkey` — `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `operation_requests_pkey` — `PRIMARY KEY (shg_id, actor_id, operation, request_key)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX operation_requests_pkey ON public.operation_requests USING btree (shg_id, actor_id, operation, request_key)`

**Triggers**

- None.

## order_item_deliveries

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| order_id | bigint | NO | `—` |
| order_item_id | bigint | NO | `—` |
| quantity | numeric | NO | `—` |
| dispatched_at | timestamp with time zone | NO | `—` |
| acknowledged_at | timestamp with time zone | YES | `—` |
| dispatched_by | bigint | NO | `—` |

**Constraints**

- `order_item_deliveries_check` — `CHECK (((acknowledged_at IS NULL) OR (acknowledged_at >= dispatched_at)))` (validated: True)
- `order_item_deliveries_quantity_check` — `CHECK ((quantity > (0)::numeric))` (validated: True)
- `order_item_deliveries_dispatched_by_shg_id_fkey` — `FOREIGN KEY (dispatched_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `order_item_deliveries_order_item_id_order_id_shg_id_fkey` — `FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES order_items(id, order_id, shg_id)` (validated: True)
- `order_item_deliveries_pkey` — `PRIMARY KEY (id)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_deliveries_order ON public.order_item_deliveries USING btree (order_id, order_item_id)`
- `CREATE UNIQUE INDEX order_item_deliveries_pkey ON public.order_item_deliveries USING btree (id)`

**Triggers**

- None.

## order_items

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| order_id | bigint | NO | `—` |
| product_version_id | bigint | NO | `—` |
| quantity | numeric | NO | `—` |
| offered_unit_price | numeric | NO | `—` |
| customisation_details | jsonb | NO | `'{}'::jsonb` |
| cost_snapshot | jsonb | YES | `—` |
| price_override_reason | text | YES | `—` |
| is_legacy_line | boolean | NO | `false` |

**Constraints**

- `order_items_cost_snapshot_check` — `CHECK (((jsonb_typeof(cost_snapshot) = 'object'::text) AND (cost_snapshot ? 'schema_version'::text)))` (validated: True)
- `order_items_customisation_details_check` — `CHECK ((jsonb_typeof(customisation_details) = 'object'::text))` (validated: True)
- `order_items_offered_unit_price_check` — `CHECK ((offered_unit_price >= (0)::numeric))` (validated: True)
- `order_items_quantity_check` — `CHECK ((quantity > (0)::numeric))` (validated: True)
- `order_items_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)` (validated: True)
- `order_items_product_version_id_shg_id_fkey` — `FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id)` (validated: True)
- `order_items_pkey` — `PRIMARY KEY (id)` (validated: True)
- `order_items_id_order_id_shg_id_key` — `UNIQUE (id, order_id, shg_id)` (validated: True)
- `uq20_item_version_scope` — `UNIQUE (id, product_version_id, shg_id)` (validated: True)

**Indexes**

- `CREATE INDEX ix_order_items_order ON public.order_items USING btree (order_id)`
- `CREATE UNIQUE INDEX order_items_id_order_id_shg_id_key ON public.order_items USING btree (id, order_id, shg_id)`
- `CREATE UNIQUE INDEX order_items_pkey ON public.order_items USING btree (id)`
- `CREATE UNIQUE INDEX uq20_item_version_scope ON public.order_items USING btree (id, product_version_id, shg_id)`
- `CREATE UNIQUE INDEX uq_order_items_legacy ON public.order_items USING btree (order_id) WHERE is_legacy_line`

**Triggers**

- `CREATE TRIGGER trg_order_items_draft_guard BEFORE INSERT OR UPDATE ON public.order_items FOR EACH ROW EXECUTE FUNCTION yuktiflow_draft_additional_items()`

## order_quote_revisions

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| shg_id | bigint | NO | `—` |
| order_id | bigint | NO | `—` |
| revision | integer | NO | `—` |
| order_version | integer | NO | `—` |
| snapshot | jsonb | NO | `—` |
| created_by | bigint | NO | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `order_quote_revisions_order_version_check` — `CHECK ((order_version > 0))` (validated: True)
- `order_quote_revisions_revision_check` — `CHECK ((revision > 0))` (validated: True)
- `order_quote_revisions_snapshot_check` — `CHECK ((jsonb_typeof(snapshot) = 'object'::text))` (validated: True)
- `order_quote_revisions_created_by_shg_id_fkey` — `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `order_quote_revisions_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)` (validated: True)
- `order_quote_revisions_pkey` — `PRIMARY KEY (order_id, revision)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX order_quote_revisions_pkey ON public.order_quote_revisions USING btree (order_id, revision)`

**Triggers**

- `CREATE TRIGGER yf20_evidence_immutable BEFORE DELETE OR UPDATE ON public.order_quote_revisions FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`

## orders

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| product_version_id | bigint | NO | `—` |
| order_no | text | NO | `—` |
| customer_name | text | NO | `—` |
| customer_contact | text | YES | `—` |
| delivery_terms | text | YES | `—` |
| delivery_location | text | YES | `—` |
| quantity | numeric | NO | `—` |
| offered_unit_price | numeric | NO | `—` |
| due_at | timestamp with time zone | NO | `—` |
| status | text | NO | `'draft'::text` |
| price_override_reason | text | YES | `—` |
| confirmed_at | timestamp with time zone | YES | `—` |
| confirmed_by | bigint | YES | `—` |
| current_version | integer | NO | `1` |
| cost_snapshot | jsonb | YES | `—` |
| settled_at | timestamp with time zone | YES | `—` |
| settled_by | bigint | YES | `—` |
| settlement | jsonb | YES | `—` |
| settlement_revision | integer | NO | `0` |
| notes | text | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `ck_order_confirmed` — `CHECK (((status = ANY (ARRAY['draft'::text, 'checked'::text, 'cancelled'::text])) OR (confirmed_at IS NOT NULL)))` (validated: True)
- `ck_order_cost_json` — `CHECK (((cost_snapshot IS NULL) OR ((jsonb_typeof(cost_snapshot) = 'object'::text) AND (cost_snapshot ? 'schema_version'::text))))` (validated: True)
- `ck_order_settle_json` — `CHECK (((settlement IS NULL) OR ((jsonb_typeof(settlement) = 'object'::text) AND (settlement ? 'schema_version'::text))))` (validated: True)
- `ck_order_settled` — `CHECK (((settled_at IS NULL) OR ((settlement IS NOT NULL) AND (settled_by IS NOT NULL))))` (validated: True)
- `orders_current_version_check` — `CHECK ((current_version >= 1))` (validated: True)
- `orders_offered_unit_price_check` — `CHECK ((offered_unit_price >= (0)::numeric))` (validated: True)
- `orders_quantity_check` — `CHECK ((quantity > (0)::numeric))` (validated: True)
- `orders_status_check` — `CHECK ((status = ANY (ARRAY['draft'::text, 'checked'::text, 'confirmed'::text, 'in_production'::text, 'ready'::text, 'delivered'::text, 'closed'::text, 'cancelled'::text])))` (validated: True)
- `fk_order_confirmer_tenant` — `FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `fk_order_settler_tenant` — `FOREIGN KEY (settled_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `orders_confirmed_by_fkey` — `FOREIGN KEY (confirmed_by) REFERENCES users(id)` (validated: True)
- `orders_product_version_id_shg_id_fkey` — `FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id)` (validated: True)
- `orders_settled_by_fkey` — `FOREIGN KEY (settled_by) REFERENCES users(id)` (validated: True)
- `orders_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `orders_pkey` — `PRIMARY KEY (id)` (validated: True)
- `orders_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)
- `orders_shg_id_order_no_key` — `UNIQUE (shg_id, order_no)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX orders_id_shg_id_key ON public.orders USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX orders_pkey ON public.orders USING btree (id)`
- `CREATE UNIQUE INDEX orders_shg_id_order_no_key ON public.orders USING btree (shg_id, order_no)`

**Triggers**

- `CREATE TRIGGER trg_order_guard BEFORE INSERT OR UPDATE ON public.orders FOR EACH ROW EXECUTE FUNCTION trg_order_guard()`
- `CREATE TRIGGER trg_orders_legacy_line AFTER INSERT OR UPDATE OF product_version_id, quantity, offered_unit_price, cost_snapshot, price_override_reason ON public.orders FOR EACH ROW EXECUTE FUNCTION yuktiflow_sync_legacy_line()`
- `CREATE TRIGGER trg_orders_require_legacy BEFORE UPDATE OF status ON public.orders FOR EACH ROW EXECUTE FUNCTION yuktiflow_require_legacy_order()`
- `CREATE TRIGGER trg_orders_upd BEFORE UPDATE ON public.orders FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## payments

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| order_id | bigint | NO | `—` |
| party | text | NO | `—` |
| member_id | bigint | YES | `—` |
| kind | text | NO | `—` |
| amount | numeric | NO | `—` |
| method | text | YES | `—` |
| reference | text | YES | `—` |
| paid_at | timestamp with time zone | NO | `—` |
| recorded_by | bigint | YES | `—` |
| notes | text | YES | `—` |
| voided_at | timestamp with time zone | YES | `—` |
| voided_by | bigint | YES | `—` |
| void_reason | text | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `ck_pay_party` — `CHECK (((party = 'member'::text) = (member_id IS NOT NULL)))` (validated: True)
- `ck_pay_void` — `CHECK (((voided_at IS NULL) = (voided_by IS NULL)))` (validated: True)
- `payments_amount_check` — `CHECK ((amount > (0)::numeric))` (validated: True)
- `payments_kind_check` — `CHECK ((kind = ANY (ARRAY['advance'::text, 'payment'::text])))` (validated: True)
- `payments_method_check` — `CHECK ((method = ANY (ARRAY['cash'::text, 'bank'::text, 'upi'::text, 'other'::text])))` (validated: True)
- `payments_party_check` — `CHECK ((party = ANY (ARRAY['member'::text, 'customer'::text])))` (validated: True)
- `fk_payment_recorder_tenant` — `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `fk_payment_voider_tenant` — `FOREIGN KEY (voided_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `payments_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)` (validated: True)
- `payments_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)` (validated: True)
- `payments_recorded_by_fkey` — `FOREIGN KEY (recorded_by) REFERENCES users(id)` (validated: True)
- `payments_voided_by_fkey` — `FOREIGN KEY (voided_by) REFERENCES users(id)` (validated: True)
- `payments_pkey` — `PRIMARY KEY (id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX payments_pkey ON public.payments USING btree (id)`

**Triggers**

- `CREATE TRIGGER trg_payments_upd BEFORE UPDATE ON public.payments FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## payout_eligible_members

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| proposal_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |

**Constraints**

- `payout_eligible_members_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)` (validated: True)
- `payout_eligible_members_proposal_id_shg_id_fkey` — `FOREIGN KEY (proposal_id, shg_id) REFERENCES payout_proposals(id, shg_id)` (validated: True)
- `payout_eligible_members_pkey` — `PRIMARY KEY (proposal_id, member_id)` (validated: True)
- `payout_eligible_members_proposal_id_member_id_shg_id_key` — `UNIQUE (proposal_id, member_id, shg_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX payout_eligible_members_pkey ON public.payout_eligible_members USING btree (proposal_id, member_id)`
- `CREATE UNIQUE INDEX payout_eligible_members_proposal_id_member_id_shg_id_key ON public.payout_eligible_members USING btree (proposal_id, member_id, shg_id)`

**Triggers**

- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.payout_eligible_members FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_payout_freeze BEFORE INSERT ON public.payout_eligible_members FOR EACH ROW EXECUTE FUNCTION yf20_guard_payout_snapshot()`

## payout_items

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| proposal_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| earning_id | bigint | YES | `—` |
| kind | text | NO | `—` |
| amount | numeric | NO | `—` |

**Constraints**

- `payout_items_amount_check` — `CHECK ((amount > (0)::numeric))` (validated: True)
- `payout_items_check` — `CHECK (((kind = 'earning'::text) = (earning_id IS NOT NULL)))` (validated: True)
- `payout_items_kind_check` — `CHECK ((kind = ANY (ARRAY['earning'::text, 'advance'::text, 'profit'::text])))` (validated: True)
- `payout_items_earning_id_shg_id_member_id_fkey` — `FOREIGN KEY (earning_id, shg_id, member_id) REFERENCES verified_member_earnings(id, shg_id, member_id)` (validated: True)
- `payout_items_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)` (validated: True)
- `payout_items_proposal_id_shg_id_fkey` — `FOREIGN KEY (proposal_id, shg_id) REFERENCES payout_proposals(id, shg_id)` (validated: True)
- `payout_items_pkey` — `PRIMARY KEY (id)` (validated: True)
- `payout_items_earning_id_key` — `UNIQUE (earning_id)` (validated: True)
- `payout_items_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_payout_items_proposal ON public.payout_items USING btree (proposal_id)`
- `CREATE UNIQUE INDEX payout_items_earning_id_key ON public.payout_items USING btree (earning_id)`
- `CREATE UNIQUE INDEX payout_items_id_shg_id_key ON public.payout_items USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX payout_items_pkey ON public.payout_items USING btree (id)`

**Triggers**

- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.payout_items FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_payout_freeze BEFORE INSERT ON public.payout_items FOR EACH ROW EXECUTE FUNCTION yf20_guard_payout_snapshot()`

## payout_proposals

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| policy_version | integer | NO | `—` |
| proposed_by | bigint | NO | `—` |
| proposed_at | timestamp with time zone | NO | `now()` |
| approved_at | timestamp with time zone | YES | `—` |
| resolution_reference | text | YES | `—` |

**Constraints**

- `payout_proposals_check` — `CHECK ((((approved_at IS NULL) AND (resolution_reference IS NULL)) OR ((approved_at IS NOT NULL) AND (resolution_reference IS NOT NULL) AND (btrim(resolution_reference) <> ''::text))))` (validated: True)
- `payout_proposals_proposed_by_shg_id_fkey` — `FOREIGN KEY (proposed_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `payout_proposals_shg_id_policy_version_fkey` — `FOREIGN KEY (shg_id, policy_version) REFERENCES financial_policies(shg_id, version)` (validated: True)
- `payout_proposals_pkey` — `PRIMARY KEY (id)` (validated: True)
- `payout_proposals_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX payout_proposals_id_shg_id_key ON public.payout_proposals USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX payout_proposals_pkey ON public.payout_proposals USING btree (id)`

**Triggers**

- `CREATE TRIGGER yf20_payout_approval BEFORE INSERT OR DELETE OR UPDATE ON public.payout_proposals FOR EACH ROW EXECUTE FUNCTION yf20_guard_payout_proposal()`

## payout_transactions

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| payout_item_id | bigint | NO | `—` |
| amount | numeric | NO | `—` |
| method | text | NO | `—` |
| external_reference | text | YES | `—` |
| recorded_by | bigint | NO | `—` |
| occurred_at | timestamp with time zone | NO | `—` |
| idempotency_key | text | NO | `—` |
| payload_hash | bytea | NO | `—` |
| reverses_id | bigint | YES | `—` |

**Constraints**

- `payout_transactions_amount_check` — `CHECK ((amount > (0)::numeric))` (validated: True)
- `payout_transactions_check` — `CHECK (((method <> 'upi'::text) OR ((external_reference IS NOT NULL) AND (btrim(external_reference) <> ''::text))))` (validated: True)
- `payout_transactions_idempotency_key_check` — `CHECK ((btrim(idempotency_key) <> ''::text))` (validated: True)
- `payout_transactions_method_check` — `CHECK ((method = ANY (ARRAY['cash'::text, 'upi'::text])))` (validated: True)
- `payout_transactions_payload_hash_check` — `CHECK ((octet_length(payload_hash) = 32))` (validated: True)
- `payout_transactions_payout_item_id_shg_id_fkey` — `FOREIGN KEY (payout_item_id, shg_id) REFERENCES payout_items(id, shg_id)` (validated: True)
- `payout_transactions_recorded_by_shg_id_fkey` — `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `payout_transactions_reverses_id_payout_item_id_shg_id_fkey` — `FOREIGN KEY (reverses_id, payout_item_id, shg_id) REFERENCES payout_transactions(id, payout_item_id, shg_id)` (validated: True)
- `payout_transactions_pkey` — `PRIMARY KEY (id)` (validated: True)
- `payout_transactions_id_payout_item_id_shg_id_key` — `UNIQUE (id, payout_item_id, shg_id)` (validated: True)
- `payout_transactions_reverses_id_key` — `UNIQUE (reverses_id)` (validated: True)
- `payout_transactions_shg_id_idempotency_key_key` — `UNIQUE (shg_id, idempotency_key)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_payout_transaction_item ON public.payout_transactions USING btree (payout_item_id)`
- `CREATE UNIQUE INDEX payout_transactions_id_payout_item_id_shg_id_key ON public.payout_transactions USING btree (id, payout_item_id, shg_id)`
- `CREATE UNIQUE INDEX payout_transactions_pkey ON public.payout_transactions USING btree (id)`
- `CREATE UNIQUE INDEX payout_transactions_reverses_id_key ON public.payout_transactions USING btree (reverses_id)`
- `CREATE UNIQUE INDEX payout_transactions_shg_id_idempotency_key_key ON public.payout_transactions USING btree (shg_id, idempotency_key)`
- `CREATE UNIQUE INDEX uq20_payout_upi_reference ON public.payout_transactions USING btree (shg_id, external_reference) WHERE ((method = 'upi'::text) AND (reverses_id IS NULL))`

**Triggers**

- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.payout_transactions FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_payout_balance BEFORE INSERT ON public.payout_transactions FOR EACH ROW EXECUTE FUNCTION yf20_guard_payout_transaction()`

## payout_votes

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| proposal_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| approves | boolean | NO | `—` |
| recorded_by | bigint | NO | `—` |
| recorded_at | timestamp with time zone | NO | `now()` |
| source | text | NO | `—` |

**Constraints**

- `payout_votes_source_check` — `CHECK ((btrim(source) <> ''::text))` (validated: True)
- `payout_votes_proposal_id_member_id_shg_id_fkey` — `FOREIGN KEY (proposal_id, member_id, shg_id) REFERENCES payout_eligible_members(proposal_id, member_id, shg_id)` (validated: True)
- `payout_votes_recorded_by_shg_id_fkey` — `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `payout_votes_pkey` — `PRIMARY KEY (proposal_id, member_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX payout_votes_pkey ON public.payout_votes USING btree (proposal_id, member_id)`

**Triggers**

- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.payout_votes FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_payout_freeze BEFORE INSERT ON public.payout_votes FOR EACH ROW EXECUTE FUNCTION yf20_guard_payout_snapshot()`

## procurement_lines

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| purchase_id | bigint | NO | `—` |
| material_id | bigint | NO | `—` |
| quantity | numeric | NO | `—` |
| unit_price | numeric | NO | `—` |
| expected_at | timestamp with time zone | YES | `—` |

**Constraints**

- `procurement_lines_quantity_check` — `CHECK ((quantity > (0)::numeric))` (validated: True)
- `procurement_lines_unit_price_check` — `CHECK ((unit_price >= (0)::numeric))` (validated: True)
- `procurement_lines_material_id_shg_id_fkey` — `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)` (validated: True)
- `procurement_lines_purchase_id_shg_id_fkey` — `FOREIGN KEY (purchase_id, shg_id) REFERENCES procurement_orders(id, shg_id)` (validated: True)
- `procurement_lines_pkey` — `PRIMARY KEY (id)` (validated: True)
- `procurement_lines_id_material_id_shg_id_key` — `UNIQUE (id, material_id, shg_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX procurement_lines_id_material_id_shg_id_key ON public.procurement_lines USING btree (id, material_id, shg_id)`
- `CREATE UNIQUE INDEX procurement_lines_pkey ON public.procurement_lines USING btree (id)`

**Triggers**

- None.

## procurement_orders

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| supplier_id | bigint | NO | `—` |
| reference | text | NO | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| supplier_kind | text | YES | `ALWAYS` |

**Constraints**

- `fk20_purchase_supplier_kind` — `FOREIGN KEY (supplier_id, shg_id, supplier_kind) REFERENCES stakeholders(id, shg_id, kind)` (validated: True)
- `procurement_orders_supplier_id_shg_id_fkey` — `FOREIGN KEY (supplier_id, shg_id) REFERENCES stakeholders(id, shg_id)` (validated: True)
- `procurement_orders_pkey` — `PRIMARY KEY (id)` (validated: True)
- `procurement_orders_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)
- `procurement_orders_shg_id_reference_key` — `UNIQUE (shg_id, reference)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX procurement_orders_id_shg_id_key ON public.procurement_orders USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX procurement_orders_pkey ON public.procurement_orders USING btree (id)`
- `CREATE UNIQUE INDEX procurement_orders_shg_id_reference_key ON public.procurement_orders USING btree (shg_id, reference)`

**Triggers**

- None.

## procurement_receipts

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| purchase_line_id | bigint | NO | `—` |
| material_id | bigint | NO | `—` |
| lot_id | bigint | NO | `—` |
| verified_by | bigint | NO | `—` |
| verified_at | timestamp with time zone | NO | `now()` |
| received_quantity | numeric | NO | `—` |

**Constraints**

- `procurement_receipts_received_quantity_check` — `CHECK ((received_quantity > (0)::numeric))` (validated: True)
- `procurement_receipts_lot_id_material_id_shg_id_fkey` — `FOREIGN KEY (lot_id, material_id, shg_id) REFERENCES material_lots(id, material_id, shg_id)` (validated: True)
- `procurement_receipts_purchase_line_id_material_id_shg_id_fkey` — `FOREIGN KEY (purchase_line_id, material_id, shg_id) REFERENCES procurement_lines(id, material_id, shg_id)` (validated: True)
- `procurement_receipts_verified_by_shg_id_fkey` — `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `procurement_receipts_pkey` — `PRIMARY KEY (id)` (validated: True)
- `procurement_receipts_lot_id_key` — `UNIQUE (lot_id)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_receipt_line ON public.procurement_receipts USING btree (purchase_line_id)`
- `CREATE UNIQUE INDEX procurement_receipts_lot_id_key ON public.procurement_receipts USING btree (lot_id)`
- `CREATE UNIQUE INDEX procurement_receipts_pkey ON public.procurement_receipts USING btree (id)`

**Triggers**

- `CREATE TRIGGER yf20_receipt_immutable BEFORE DELETE OR UPDATE ON public.procurement_receipts FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_receipt_quantity BEFORE INSERT ON public.procurement_receipts FOR EACH ROW EXECUTE FUNCTION yf20_receipt_quantity()`

## product_attribute_sets

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| name | text | NO | `—` |
| definitions | jsonb | NO | `'{}'::jsonb` |
| allowed_combinations | jsonb | NO | `'[]'::jsonb` |

**Constraints**

- `product_attribute_sets_allowed_combinations_check` — `CHECK ((jsonb_typeof(allowed_combinations) = 'array'::text))` (validated: True)
- `product_attribute_sets_definitions_check` — `CHECK ((jsonb_typeof(definitions) = 'object'::text))` (validated: True)
- `product_attribute_sets_name_check` — `CHECK ((btrim(name) <> ''::text))` (validated: True)
- `product_attribute_sets_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `product_attribute_sets_pkey` — `PRIMARY KEY (id)` (validated: True)
- `product_attribute_sets_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)
- `product_attribute_sets_shg_id_name_key` — `UNIQUE (shg_id, name)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX product_attribute_sets_id_shg_id_key ON public.product_attribute_sets USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX product_attribute_sets_pkey ON public.product_attribute_sets USING btree (id)`
- `CREATE UNIQUE INDEX product_attribute_sets_shg_id_name_key ON public.product_attribute_sets USING btree (shg_id, name)`

**Triggers**

- None.

## product_tasks

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| product_version_id | bigint | NO | `—` |
| name | text | NO | `—` |
| seq | integer | NO | `—` |
| predecessor_id | bigint | YES | `—` |
| kind | text | NO | `'active'::text` |
| duration_basis | text | NO | `—` |
| setup_hours | numeric | NO | `0` |
| hours_per_unit | numeric | YES | `—` |
| hours_per_batch | numeric | YES | `—` |
| fixed_duration_hours | numeric | YES | `—` |
| min_lag_hours | numeric | NO | `0` |
| required_skill | text | YES | `—` |
| is_final | boolean | NO | `false` |
| default_pay_method | text | YES | `—` |
| default_pay_rate | numeric | YES | `—` |
| default_fixed_amount | numeric | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `ck_task_duration` — `CHECK ((((duration_basis = 'per_unit'::text) AND (hours_per_unit IS NOT NULL) AND (hours_per_unit >= (0)::numeric) AND (hours_per_batch IS NULL) AND (fixed_duration_hours IS NULL)) OR ((duration_basis = 'per_batch'::text) AND (hours_per_batch IS NOT NULL) AND (hours_per_batch >= (0)::numeric) AND (hours_per_unit IS NULL) AND (fixed_duration_hours IS NULL)) OR ((duration_basis = 'fixed'::text) AND (fixed_duration_hours IS NOT NULL) AND (fixed_duration_hours >= (0)::numeric) AND (hours_per_unit IS NULL) AND (hours_per_batch IS NULL))))` (validated: True)
- `ck_task_not_self` — `CHECK ((predecessor_id IS DISTINCT FROM id))` (validated: True)
- `ck_task_passive` — `CHECK (((kind = 'active'::text) OR ((duration_basis = 'fixed'::text) AND (default_pay_method IS NULL) AND (required_skill IS NULL))))` (validated: True)
- `ck_task_pay` — `CHECK (((default_pay_method IS NULL) OR (default_pay_method = 'agreed'::text) OR ((default_pay_method = ANY (ARRAY['unit'::text, 'hour'::text])) AND (default_pay_rate IS NOT NULL)) OR ((default_pay_method = 'task'::text) AND (default_fixed_amount IS NOT NULL))))` (validated: True)
- `product_tasks_default_fixed_amount_check` — `CHECK ((default_fixed_amount >= (0)::numeric))` (validated: True)
- `product_tasks_default_pay_method_check` — `CHECK ((default_pay_method = ANY (ARRAY['unit'::text, 'hour'::text, 'task'::text, 'agreed'::text])))` (validated: True)
- `product_tasks_default_pay_rate_check` — `CHECK ((default_pay_rate >= (0)::numeric))` (validated: True)
- `product_tasks_duration_basis_check` — `CHECK ((duration_basis = ANY (ARRAY['per_unit'::text, 'per_batch'::text, 'fixed'::text])))` (validated: True)
- `product_tasks_kind_check` — `CHECK ((kind = ANY (ARRAY['active'::text, 'passive'::text])))` (validated: True)
- `product_tasks_min_lag_hours_check` — `CHECK ((min_lag_hours >= (0)::numeric))` (validated: True)
- `product_tasks_seq_check` — `CHECK ((seq > 0))` (validated: True)
- `product_tasks_setup_hours_check` — `CHECK ((setup_hours >= (0)::numeric))` (validated: True)
- `product_tasks_predecessor_id_product_version_id_fkey` — `FOREIGN KEY (predecessor_id, product_version_id) REFERENCES product_tasks(id, product_version_id)` (validated: True)
- `product_tasks_product_version_id_fkey` — `FOREIGN KEY (product_version_id) REFERENCES product_versions(id)` (validated: True)
- `product_tasks_pkey` — `PRIMARY KEY (id)` (validated: True)
- `product_tasks_id_product_version_id_key` — `UNIQUE (id, product_version_id)` (validated: True)
- `product_tasks_product_version_id_seq_key` — `UNIQUE (product_version_id, seq)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX product_tasks_id_product_version_id_key ON public.product_tasks USING btree (id, product_version_id)`
- `CREATE UNIQUE INDEX product_tasks_pkey ON public.product_tasks USING btree (id)`
- `CREATE UNIQUE INDEX product_tasks_product_version_id_seq_key ON public.product_tasks USING btree (product_version_id, seq)`
- `CREATE UNIQUE INDEX uq_one_final_task ON public.product_tasks USING btree (product_version_id) WHERE is_final`

**Triggers**

- `CREATE TRIGGER trg_product_tasks_upd BEFORE UPDATE ON public.product_tasks FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER trg_task_guard BEFORE INSERT OR DELETE OR UPDATE ON public.product_tasks FOR EACH ROW EXECUTE FUNCTION trg_children_guard()`
- `CREATE TRIGGER trg_task_seq BEFORE INSERT OR UPDATE ON public.product_tasks FOR EACH ROW EXECUTE FUNCTION trg_task_seq()`

## product_variants

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| product_id | bigint | NO | `—` |
| attribute_set_id | bigint | YES | `—` |
| variant_name | text | NO | `—` |
| sku | text | YES | `—` |
| attributes | jsonb | NO | `'{}'::jsonb` |
| is_active | boolean | NO | `true` |
| is_default | boolean | NO | `false` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `product_variants_attributes_check` — `CHECK ((jsonb_typeof(attributes) = 'object'::text))` (validated: True)
- `product_variants_sku_check` — `CHECK ((btrim(sku) <> ''::text))` (validated: True)
- `product_variants_variant_name_check` — `CHECK ((btrim(variant_name) <> ''::text))` (validated: True)
- `product_variants_attribute_set_id_shg_id_fkey` — `FOREIGN KEY (attribute_set_id, shg_id) REFERENCES product_attribute_sets(id, shg_id)` (validated: True)
- `product_variants_product_id_shg_id_fkey` — `FOREIGN KEY (product_id, shg_id) REFERENCES products(id, shg_id)` (validated: True)
- `product_variants_pkey` — `PRIMARY KEY (id)` (validated: True)
- `product_variants_id_product_id_shg_id_key` — `UNIQUE (id, product_id, shg_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX product_variants_id_product_id_shg_id_key ON public.product_variants USING btree (id, product_id, shg_id)`
- `CREATE UNIQUE INDEX product_variants_pkey ON public.product_variants USING btree (id)`
- `CREATE UNIQUE INDEX uq_variant_default ON public.product_variants USING btree (product_id) WHERE is_default`
- `CREATE UNIQUE INDEX uq_variant_sku ON public.product_variants USING btree (shg_id, lower(btrim(sku)))`

**Triggers**

- `CREATE TRIGGER trg_product_variants_upd BEFORE UPDATE ON public.product_variants FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## product_versions

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| product_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| version_no | integer | NO | `—` |
| status | text | NO | `'draft'::text` |
| finished_unit | text | NO | `—` |
| batch_size | numeric | YES | `—` |
| packaging_per_unit | numeric | NO | `0` |
| overhead_per_unit | numeric | NO | `0` |
| overhead_per_order | numeric | NO | `0` |
| target_margin | numeric | NO | `—` |
| pricing_method | text | NO | `'margin'::text` |
| change_note | text | YES | `—` |
| published_at | timestamp with time zone | YES | `—` |
| published_by | bigint | YES | `—` |
| archived_at | timestamp with time zone | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |
| variant_id | bigint | NO | `—` |

**Constraints**

- `ck_pv_margin` — `CHECK (((pricing_method = 'markup'::text) OR (target_margin < (1)::numeric)))` (validated: True)
- `ck_pv_published` — `CHECK (((status = 'draft'::text) OR (published_at IS NOT NULL)))` (validated: True)
- `product_versions_batch_size_check` — `CHECK ((batch_size > (0)::numeric))` (validated: True)
- `product_versions_overhead_per_order_check` — `CHECK ((overhead_per_order >= (0)::numeric))` (validated: True)
- `product_versions_overhead_per_unit_check` — `CHECK ((overhead_per_unit >= (0)::numeric))` (validated: True)
- `product_versions_packaging_per_unit_check` — `CHECK ((packaging_per_unit >= (0)::numeric))` (validated: True)
- `product_versions_pricing_method_check` — `CHECK ((pricing_method = ANY (ARRAY['margin'::text, 'markup'::text])))` (validated: True)
- `product_versions_status_check` — `CHECK ((status = ANY (ARRAY['draft'::text, 'published'::text])))` (validated: True)
- `product_versions_target_margin_check` — `CHECK ((target_margin >= (0)::numeric))` (validated: True)
- `product_versions_version_no_check` — `CHECK ((version_no >= 1))` (validated: True)
- `fk_pv_variant` — `FOREIGN KEY (variant_id, product_id, shg_id) REFERENCES product_variants(id, product_id, shg_id)` (validated: True)
- `fk_version_publisher_tenant` — `FOREIGN KEY (published_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `product_versions_product_id_shg_id_fkey` — `FOREIGN KEY (product_id, shg_id) REFERENCES products(id, shg_id)` (validated: True)
- `product_versions_published_by_fkey` — `FOREIGN KEY (published_by) REFERENCES users(id)` (validated: True)
- `product_versions_pkey` — `PRIMARY KEY (id)` (validated: True)
- `product_versions_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)
- `uq_pv_variant_version` — `UNIQUE (variant_id, version_no)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX product_versions_id_shg_id_key ON public.product_versions USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX product_versions_pkey ON public.product_versions USING btree (id)`
- `CREATE UNIQUE INDEX uq_pv_variant_version ON public.product_versions USING btree (variant_id, version_no)`

**Triggers**

- `CREATE TRIGGER trg_product_versions_upd BEFORE UPDATE ON public.product_versions FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER trg_pv_default_variant BEFORE INSERT ON public.product_versions FOR EACH ROW EXECUTE FUNCTION yuktiflow_assign_default_variant()`
- `CREATE TRIGGER trg_pv_guard BEFORE DELETE OR UPDATE ON public.product_versions FOR EACH ROW EXECUTE FUNCTION trg_pv_guard()`

## production_batches

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| order_item_id | bigint | NO | `—` |
| product_version_id | bigint | NO | `—` |
| reference | text | NO | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `production_batches_order_item_id_product_version_id_shg_id_fkey` — `FOREIGN KEY (order_item_id, product_version_id, shg_id) REFERENCES order_items(id, product_version_id, shg_id)` (validated: True)
- `production_batches_pkey` — `PRIMARY KEY (id)` (validated: True)
- `production_batches_id_order_item_id_product_version_id_shg__key` — `UNIQUE (id, order_item_id, product_version_id, shg_id)` (validated: True)
- `production_batches_shg_id_reference_key` — `UNIQUE (shg_id, reference)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX production_batches_id_order_item_id_product_version_id_shg__key ON public.production_batches USING btree (id, order_item_id, product_version_id, shg_id)`
- `CREATE UNIQUE INDEX production_batches_pkey ON public.production_batches USING btree (id)`
- `CREATE UNIQUE INDEX production_batches_shg_id_reference_key ON public.production_batches USING btree (shg_id, reference)`

**Triggers**

- None.

## production_collections

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| report_id | bigint | NO | `—` |
| batch_id | bigint | NO | `—` |
| quantity | numeric | NO | `—` |
| collected_by | bigint | NO | `—` |
| collected_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `production_collections_quantity_check` — `CHECK ((quantity > (0)::numeric))` (validated: True)
- `production_collections_collected_by_shg_id_fkey` — `FOREIGN KEY (collected_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `production_collections_report_id_batch_id_shg_id_fkey` — `FOREIGN KEY (report_id, batch_id, shg_id) REFERENCES production_reports(id, batch_id, shg_id)` (validated: True)
- `production_collections_pkey` — `PRIMARY KEY (id)` (validated: True)
- `production_collections_id_batch_id_shg_id_key` — `UNIQUE (id, batch_id, shg_id)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_collection_report ON public.production_collections USING btree (report_id)`
- `CREATE UNIQUE INDEX production_collections_id_batch_id_shg_id_key ON public.production_collections USING btree (id, batch_id, shg_id)`
- `CREATE UNIQUE INDEX production_collections_pkey ON public.production_collections USING btree (id)`

**Triggers**

- `CREATE TRIGGER yf20_collection_limit BEFORE INSERT ON public.production_collections FOR EACH ROW EXECUTE FUNCTION yf20_check_production_evidence()`
- `CREATE TRIGGER yf20_evidence_immutable BEFORE DELETE OR UPDATE ON public.production_collections FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`

## production_events

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| allocation_id | bigint | NO | `—` |
| rework_of_id | bigint | YES | `—` |
| reported_qty | numeric | NO | `—` |
| accepted_qty | numeric | NO | `—` |
| rejected_qty | numeric | NO | `—` |
| rework_qty | numeric | NO | `—` |
| hours_worked | numeric | NO | `0` |
| defect_note | text | YES | `—` |
| recorded_at | timestamp with time zone | NO | `now()` |
| recorded_by | bigint | YES | `—` |
| voided_at | timestamp with time zone | YES | `—` |
| voided_by | bigint | YES | `—` |
| void_reason | text | YES | `—` |
| shg_id | bigint | NO | `—` |

**Constraints**

- `ck_pe_outcome` — `CHECK ((reported_qty = ((accepted_qty + rejected_qty) + rework_qty)))` (validated: True)
- `ck_pe_void` — `CHECK ((((voided_at IS NULL) AND (voided_by IS NULL) AND (void_reason IS NULL)) OR ((voided_at IS NOT NULL) AND (voided_by IS NOT NULL) AND (length(btrim(void_reason)) > 0))))` (validated: True)
- `production_events_accepted_qty_check` — `CHECK ((accepted_qty >= (0)::numeric))` (validated: True)
- `production_events_hours_worked_check` — `CHECK ((hours_worked >= (0)::numeric))` (validated: True)
- `production_events_rejected_qty_check` — `CHECK ((rejected_qty >= (0)::numeric))` (validated: True)
- `production_events_reported_qty_check` — `CHECK ((reported_qty >= (0)::numeric))` (validated: True)
- `production_events_rework_qty_check` — `CHECK ((rework_qty >= (0)::numeric))` (validated: True)
- `fk20_production_events_parent` — `FOREIGN KEY (allocation_id, shg_id) REFERENCES work_allocations(id, shg_id)` (validated: True)
- `fk20_production_events_recorded_by` — `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `fk20_production_events_rework_of_id` — `FOREIGN KEY (rework_of_id, shg_id) REFERENCES production_events(id, shg_id)` (validated: True)
- `fk20_production_events_voided_by` — `FOREIGN KEY (voided_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `production_events_allocation_id_fkey` — `FOREIGN KEY (allocation_id) REFERENCES work_allocations(id)` (validated: True)
- `production_events_recorded_by_fkey` — `FOREIGN KEY (recorded_by) REFERENCES users(id)` (validated: True)
- `production_events_rework_of_id_fkey` — `FOREIGN KEY (rework_of_id) REFERENCES production_events(id)` (validated: True)
- `production_events_voided_by_fkey` — `FOREIGN KEY (voided_by) REFERENCES users(id)` (validated: True)
- `production_events_pkey` — `PRIMARY KEY (id)` (validated: True)
- `uq20_production_events_tenant` — `UNIQUE (id, shg_id)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_production_events_scope ON public.production_events USING btree (shg_id, allocation_id)`
- `CREATE INDEX ix_pe_alloc ON public.production_events USING btree (allocation_id)`
- `CREATE INDEX ix_pe_parent ON public.production_events USING btree (rework_of_id)`
- `CREATE UNIQUE INDEX production_events_pkey ON public.production_events USING btree (id)`
- `CREATE UNIQUE INDEX uq20_production_events_tenant ON public.production_events USING btree (id, shg_id)`

**Triggers**

- `CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.production_events FOR EACH ROW EXECUTE FUNCTION yf20_inherit_tenant('allocation_id', 'work_allocations')`
- `CREATE TRIGGER trg_pe_guard BEFORE INSERT OR DELETE OR UPDATE ON public.production_events FOR EACH ROW EXECUTE FUNCTION trg_pe_guard()`

## production_inspections

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| collection_id | bigint | NO | `—` |
| batch_id | bigint | NO | `—` |
| reinspection_of_id | bigint | YES | `—` |
| accepted | numeric | NO | `—` |
| rejected | numeric | NO | `—` |
| rework | numeric | NO | `—` |
| inspected_by | bigint | NO | `—` |
| inspected_at | timestamp with time zone | NO | `now()` |
| reason | text | YES | `—` |

**Constraints**

- `production_inspections_accepted_check` — `CHECK ((accepted >= (0)::numeric))` (validated: True)
- `production_inspections_check` — `CHECK ((((accepted + rejected) + rework) > (0)::numeric))` (validated: True)
- `production_inspections_check1` — `CHECK ((reinspection_of_id IS DISTINCT FROM id))` (validated: True)
- `production_inspections_rejected_check` — `CHECK ((rejected >= (0)::numeric))` (validated: True)
- `production_inspections_rework_check` — `CHECK ((rework >= (0)::numeric))` (validated: True)
- `production_inspections_collection_id_batch_id_shg_id_fkey` — `FOREIGN KEY (collection_id, batch_id, shg_id) REFERENCES production_collections(id, batch_id, shg_id)` (validated: True)
- `production_inspections_inspected_by_shg_id_fkey` — `FOREIGN KEY (inspected_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `production_inspections_reinspection_of_id_batch_id_shg_id_fkey` — `FOREIGN KEY (reinspection_of_id, batch_id, shg_id) REFERENCES production_inspections(id, batch_id, shg_id)` (validated: True)
- `production_inspections_pkey` — `PRIMARY KEY (id)` (validated: True)
- `production_inspections_id_batch_id_shg_id_key` — `UNIQUE (id, batch_id, shg_id)` (validated: True)
- `uq20_inspection_tenant` — `UNIQUE (id, shg_id)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_inspection_collection ON public.production_inspections USING btree (collection_id)`
- `CREATE INDEX ix20_inspection_parent ON public.production_inspections USING btree (reinspection_of_id)`
- `CREATE UNIQUE INDEX production_inspections_id_batch_id_shg_id_key ON public.production_inspections USING btree (id, batch_id, shg_id)`
- `CREATE UNIQUE INDEX production_inspections_pkey ON public.production_inspections USING btree (id)`
- `CREATE UNIQUE INDEX uq20_inspection_tenant ON public.production_inspections USING btree (id, shg_id)`

**Triggers**

- `CREATE TRIGGER yf20_evidence_immutable BEFORE DELETE OR UPDATE ON public.production_inspections FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_inspection_limit BEFORE INSERT ON public.production_inspections FOR EACH ROW EXECUTE FUNCTION yf20_check_production_evidence()`

## production_reports

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| batch_id | bigint | NO | `—` |
| order_item_id | bigint | NO | `—` |
| product_version_id | bigint | NO | `—` |
| allocation_id | bigint | NO | `—` |
| reported_by | bigint | NO | `—` |
| reported_at | timestamp with time zone | NO | `now()` |
| quantity | numeric | NO | `—` |
| idempotency_key | text | NO | `—` |
| payload_hash | bytea | NO | `—` |

**Constraints**

- `production_reports_idempotency_key_check` — `CHECK ((btrim(idempotency_key) <> ''::text))` (validated: True)
- `production_reports_payload_hash_check` — `CHECK ((octet_length(payload_hash) = 32))` (validated: True)
- `production_reports_quantity_check` — `CHECK ((quantity > (0)::numeric))` (validated: True)
- `production_reports_allocation_id_order_item_id_shg_id_fkey` — `FOREIGN KEY (allocation_id, order_item_id, shg_id) REFERENCES work_allocations(id, order_item_id, shg_id)` (validated: True)
- `production_reports_batch_id_order_item_id_product_version__fkey` — `FOREIGN KEY (batch_id, order_item_id, product_version_id, shg_id) REFERENCES production_batches(id, order_item_id, product_version_id, shg_id)` (validated: True)
- `production_reports_reported_by_shg_id_fkey` — `FOREIGN KEY (reported_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `production_reports_pkey` — `PRIMARY KEY (id)` (validated: True)
- `production_reports_id_batch_id_shg_id_key` — `UNIQUE (id, batch_id, shg_id)` (validated: True)
- `production_reports_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)
- `production_reports_shg_id_idempotency_key_key` — `UNIQUE (shg_id, idempotency_key)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_reports_alloc ON public.production_reports USING btree (allocation_id)`
- `CREATE UNIQUE INDEX production_reports_id_batch_id_shg_id_key ON public.production_reports USING btree (id, batch_id, shg_id)`
- `CREATE UNIQUE INDEX production_reports_id_shg_id_key ON public.production_reports USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX production_reports_pkey ON public.production_reports USING btree (id)`
- `CREATE UNIQUE INDEX production_reports_shg_id_idempotency_key_key ON public.production_reports USING btree (shg_id, idempotency_key)`

**Triggers**

- `CREATE TRIGGER yf20_evidence_immutable BEFORE DELETE OR UPDATE ON public.production_reports FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`

## products

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| name | text | NO | `—` |
| category | text | YES | `—` |
| description | text | YES | `—` |
| archived_at | timestamp with time zone | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `products_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `products_pkey` — `PRIMARY KEY (id)` (validated: True)
- `products_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX products_id_shg_id_key ON public.products USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX products_pkey ON public.products USING btree (id)`
- `CREATE UNIQUE INDEX uq_products_name ON public.products USING btree (shg_id, lower(name))`

**Triggers**

- `CREATE TRIGGER trg_products_default_variant AFTER INSERT ON public.products FOR EACH ROW EXECUTE FUNCTION yuktiflow_create_default_variant()`
- `CREATE TRIGGER trg_products_upd BEFORE UPDATE ON public.products FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## quality_checks

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| product_version_id | bigint | NO | `—` |
| name | text | NO | `—` |
| rule_text | text | NO | `—` |
| rework_task_id | bigint | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `quality_checks_product_version_id_fkey` — `FOREIGN KEY (product_version_id) REFERENCES product_versions(id)` (validated: True)
- `quality_checks_rework_task_id_product_version_id_fkey` — `FOREIGN KEY (rework_task_id, product_version_id) REFERENCES product_tasks(id, product_version_id)` (validated: True)
- `quality_checks_pkey` — `PRIMARY KEY (id)` (validated: True)
- `quality_checks_product_version_id_name_key` — `UNIQUE (product_version_id, name)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX quality_checks_pkey ON public.quality_checks USING btree (id)`
- `CREATE UNIQUE INDEX quality_checks_product_version_id_name_key ON public.quality_checks USING btree (product_version_id, name)`

**Triggers**

- `CREATE TRIGGER trg_qc_guard BEFORE INSERT OR DELETE OR UPDATE ON public.quality_checks FOR EACH ROW EXECUTE FUNCTION trg_children_guard()`
- `CREATE TRIGGER trg_quality_checks_upd BEFORE UPDATE ON public.quality_checks FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## recovery_candidates

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| plan_id | bigint | NO | `—` |
| label | text | NO | `—` |
| rank | integer | YES | `—` |
| scenario_inputs | jsonb | NO | `—` |
| assumptions | jsonb | NO | `'{"schema_version": 1}'::jsonb` |
| earnings_impact | jsonb | YES | `—` |
| required_confirmations | jsonb | NO | `'[]'::jsonb` |
| max_on_time_qty | numeric | YES | `—` |
| limiting_constraint | text | YES | `—` |
| extra_cost | numeric | YES | `—` |
| feasibility | text | NO | `—` |
| is_approved | boolean | NO | `false` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |
| shg_id | bigint | NO | `—` |

**Constraints**

- `ck_cand_approved` — `CHECK (((NOT is_approved) OR (feasibility <> 'infeasible'::text)))` (validated: True)
- `ck_cand_json` — `CHECK (((jsonb_typeof(scenario_inputs) = 'object'::text) AND (scenario_inputs ? 'schema_version'::text) AND (assumptions ? 'schema_version'::text)))` (validated: True)
- `recovery_candidates_feasibility_check` — `CHECK ((feasibility = ANY (ARRAY['feasible'::text, 'conditional'::text, 'infeasible'::text])))` (validated: True)
- `recovery_candidates_max_on_time_qty_check` — `CHECK ((max_on_time_qty >= (0)::numeric))` (validated: True)
- `fk20_recovery_candidates_parent` — `FOREIGN KEY (plan_id, shg_id) REFERENCES recovery_plans(id, shg_id)` (validated: True)
- `recovery_candidates_plan_id_fkey` — `FOREIGN KEY (plan_id) REFERENCES recovery_plans(id)` (validated: True)
- `recovery_candidates_pkey` — `PRIMARY KEY (id)` (validated: True)
- `recovery_candidates_plan_id_label_key` — `UNIQUE (plan_id, label)` (validated: True)
- `uq20_recovery_candidates_tenant` — `UNIQUE (id, shg_id)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_recovery_candidates_scope ON public.recovery_candidates USING btree (shg_id, plan_id)`
- `CREATE UNIQUE INDEX recovery_candidates_pkey ON public.recovery_candidates USING btree (id)`
- `CREATE UNIQUE INDEX recovery_candidates_plan_id_label_key ON public.recovery_candidates USING btree (plan_id, label)`
- `CREATE UNIQUE INDEX uq20_recovery_candidates_tenant ON public.recovery_candidates USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX uq_one_approved_candidate ON public.recovery_candidates USING btree (plan_id) WHERE is_approved`

**Triggers**

- `CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.recovery_candidates FOR EACH ROW EXECUTE FUNCTION yf20_inherit_tenant('plan_id', 'recovery_plans')`
- `CREATE TRIGGER trg_recovery_candidates_upd BEFORE UPDATE ON public.recovery_candidates FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## recovery_plans

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| order_id | bigint | NO | `—` |
| disruption_id | bigint | YES | `—` |
| label | text | YES | `—` |
| source_order_version | integer | NO | `—` |
| input_fingerprint | text | NO | `—` |
| status | text | NO | `'open'::text` |
| created_by | bigint | YES | `—` |
| approved_by | bigint | YES | `—` |
| approved_at | timestamp with time zone | YES | `—` |
| idempotency_key | text | YES | `—` |
| stale_reason | text | YES | `—` |
| reject_reason | text | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |
| shg_id | bigint | NO | `—` |

**Constraints**

- `ck_plan_approved` — `CHECK (((status <> 'approved'::text) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL) AND (idempotency_key IS NOT NULL))))` (validated: True)
- `recovery_plans_status_check` — `CHECK ((status = ANY (ARRAY['open'::text, 'approved'::text, 'stale'::text, 'rejected'::text])))` (validated: True)
- `fk20_recovery_plans_approved_by` — `FOREIGN KEY (approved_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `fk20_recovery_plans_created_by` — `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `fk20_recovery_plans_disruption_id` — `FOREIGN KEY (disruption_id, shg_id) REFERENCES disruption_events(id, shg_id)` (validated: True)
- `fk20_recovery_plans_parent` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)` (validated: True)
- `recovery_plans_approved_by_fkey` — `FOREIGN KEY (approved_by) REFERENCES users(id)` (validated: True)
- `recovery_plans_created_by_fkey` — `FOREIGN KEY (created_by) REFERENCES users(id)` (validated: True)
- `recovery_plans_disruption_id_order_id_fkey` — `FOREIGN KEY (disruption_id, order_id) REFERENCES disruption_events(id, order_id)` (validated: True)
- `recovery_plans_order_id_fkey` — `FOREIGN KEY (order_id) REFERENCES orders(id)` (validated: True)
- `recovery_plans_pkey` — `PRIMARY KEY (id)` (validated: True)
- `recovery_plans_id_order_id_key` — `UNIQUE (id, order_id)` (validated: True)
- `recovery_plans_idempotency_key_key` — `UNIQUE (idempotency_key)` (validated: True)
- `uq20_recovery_plans_tenant` — `UNIQUE (id, shg_id)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_recovery_plans_scope ON public.recovery_plans USING btree (shg_id, order_id)`
- `CREATE UNIQUE INDEX recovery_plans_id_order_id_key ON public.recovery_plans USING btree (id, order_id)`
- `CREATE UNIQUE INDEX recovery_plans_idempotency_key_key ON public.recovery_plans USING btree (idempotency_key)`
- `CREATE UNIQUE INDEX recovery_plans_pkey ON public.recovery_plans USING btree (id)`
- `CREATE UNIQUE INDEX uq20_recovery_plans_tenant ON public.recovery_plans USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX uq_one_approved_plan ON public.recovery_plans USING btree (order_id, source_order_version) WHERE (status = 'approved'::text)`

**Triggers**

- `CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.recovery_plans FOR EACH ROW EXECUTE FUNCTION yf20_inherit_tenant('order_id', 'orders')`
- `CREATE TRIGGER trg_recovery_plans_upd BEFORE UPDATE ON public.recovery_plans FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## recovery_resource_snapshots

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| plan_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| resource_type | text | NO | `—` |
| resource_key | text | NO | `—` |
| state_hash | bytea | NO | `—` |

**Constraints**

- `recovery_resource_snapshots_resource_key_check` — `CHECK ((btrim(resource_key) <> ''::text))` (validated: True)
- `recovery_resource_snapshots_resource_type_check` — `CHECK ((btrim(resource_type) <> ''::text))` (validated: True)
- `recovery_resource_snapshots_state_hash_check` — `CHECK ((octet_length(state_hash) = 32))` (validated: True)
- `recovery_resource_snapshots_plan_id_shg_id_fkey` — `FOREIGN KEY (plan_id, shg_id) REFERENCES recovery_plans(id, shg_id)` (validated: True)
- `recovery_resource_snapshots_pkey` — `PRIMARY KEY (plan_id, resource_type, resource_key)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX recovery_resource_snapshots_pkey ON public.recovery_resource_snapshots USING btree (plan_id, resource_type, resource_key)`

**Triggers**

- `CREATE TRIGGER yf20_resource_history BEFORE DELETE OR UPDATE ON public.recovery_resource_snapshots FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`

## shg_role_assignments

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| shg_id | bigint | NO | `—` |
| user_id | bigint | NO | `—` |
| role | text | NO | `—` |
| granted_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `shg_role_assignments_role_check` — `CHECK ((btrim(role) <> ''::text))` (validated: True)
- `shg_role_assignments_user_id_shg_id_fkey` — `FOREIGN KEY (user_id, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `shg_role_assignments_pkey` — `PRIMARY KEY (shg_id, user_id, role)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX shg_role_assignments_pkey ON public.shg_role_assignments USING btree (shg_id, user_id, role)`

**Triggers**

- None.

## shg_settings_revisions

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| shg_id | bigint | NO | `—` |
| revision | integer | NO | `—` |
| snapshot | jsonb | NO | `—` |
| actor_id | bigint | YES | `—` |
| recorded_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `shg_settings_revisions_revision_check` — `CHECK ((revision > 0))` (validated: True)
- `shg_settings_revisions_snapshot_check` — `CHECK ((jsonb_typeof(snapshot) = 'object'::text))` (validated: True)
- `shg_settings_revisions_actor_id_shg_id_fkey` — `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `shg_settings_revisions_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `shg_settings_revisions_pkey` — `PRIMARY KEY (shg_id, revision)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX shg_settings_revisions_pkey ON public.shg_settings_revisions USING btree (shg_id, revision)`

**Triggers**

- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.shg_settings_revisions FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`

## shgs

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| name | text | NO | `—` |
| registration_no | text | YES | `—` |
| village | text | YES | `—` |
| district | text | YES | `—` |
| state | text | YES | `—` |
| preferred_language | text | NO | `'en'::text` |
| timezone | text | NO | `'Asia/Kolkata'::text` |
| currency | character | NO | `'INR'::bpchar` |
| working_hours_per_day | numeric | NO | `8` |
| settings | jsonb | NO | `'{"schema_version": 1}'::jsonb` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |
| settings_revision | integer | NO | `1` |

**Constraints**

- `ck_shgs_settings` — `CHECK (((jsonb_typeof(settings) = 'object'::text) AND (settings ? 'schema_version'::text)))` (validated: True)
- `shgs_settings_revision_check` — `CHECK ((settings_revision > 0))` (validated: True)
- `shgs_working_hours_per_day_check` — `CHECK (((working_hours_per_day > (0)::numeric) AND (working_hours_per_day <= (24)::numeric)))` (validated: True)
- `shgs_pkey` — `PRIMARY KEY (id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX shgs_pkey ON public.shgs USING btree (id)`

**Triggers**

- `CREATE TRIGGER trg_shgs_upd BEFORE UPDATE ON public.shgs FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER yf20_settings_record AFTER INSERT OR UPDATE ON public.shgs FOR EACH ROW EXECUTE FUNCTION yf20_settings_record()`
- `CREATE TRIGGER yf20_settings_version BEFORE INSERT OR UPDATE ON public.shgs FOR EACH ROW EXECUTE FUNCTION yf20_settings_version()`

## stakeholders

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| kind | text | NO | `—` |
| name | text | NO | `—` |
| archived_at | timestamp with time zone | YES | `—` |

**Constraints**

- `stakeholders_kind_check` — `CHECK ((kind = ANY (ARRAY['buyer'::text, 'supplier'::text, 'support'::text])))` (validated: True)
- `stakeholders_name_check` — `CHECK ((btrim(name) <> ''::text))` (validated: True)
- `stakeholders_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `stakeholders_pkey` — `PRIMARY KEY (id)` (validated: True)
- `stakeholders_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)
- `uq20_stakeholder_kind` — `UNIQUE (id, shg_id, kind)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_stakeholder_scope ON public.stakeholders USING btree (shg_id, kind, name)`
- `CREATE UNIQUE INDEX stakeholders_id_shg_id_key ON public.stakeholders USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX stakeholders_pkey ON public.stakeholders USING btree (id)`
- `CREATE UNIQUE INDEX uq20_stakeholder_kind ON public.stakeholders USING btree (id, shg_id, kind)`

**Triggers**

- None.

## stock_locations

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| name | text | NO | `—` |
| kind | text | NO | `—` |
| member_id | bigint | YES | `—` |

**Constraints**

- `stock_locations_check` — `CHECK (((kind = 'member_home'::text) = (member_id IS NOT NULL)))` (validated: True)
- `stock_locations_kind_check` — `CHECK ((kind = ANY (ARRAY['facility'::text, 'member_home'::text, 'other'::text])))` (validated: True)
- `stock_locations_name_check` — `CHECK ((btrim(name) <> ''::text))` (validated: True)
- `stock_locations_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)` (validated: True)
- `stock_locations_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `stock_locations_pkey` — `PRIMARY KEY (id)` (validated: True)
- `stock_locations_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)
- `stock_locations_shg_id_name_key` — `UNIQUE (shg_id, name)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX stock_locations_id_shg_id_key ON public.stock_locations USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX stock_locations_pkey ON public.stock_locations USING btree (id)`
- `CREATE UNIQUE INDEX stock_locations_shg_id_name_key ON public.stock_locations USING btree (shg_id, name)`

**Triggers**

- None.

## supplier_material_quotes

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| supplier_id | bigint | NO | `—` |
| material_id | bigint | NO | `—` |
| quoted_at | timestamp with time zone | NO | `now()` |
| lead_minutes | integer | YES | `—` |
| unit_price | numeric | NO | `—` |
| minimum_quantity | numeric | YES | `—` |
| pack_quantity | numeric | YES | `—` |
| supplier_kind | text | YES | `ALWAYS` |

**Constraints**

- `supplier_material_quotes_lead_minutes_check` — `CHECK ((lead_minutes >= 0))` (validated: True)
- `supplier_material_quotes_minimum_quantity_check` — `CHECK ((minimum_quantity > (0)::numeric))` (validated: True)
- `supplier_material_quotes_pack_quantity_check` — `CHECK ((pack_quantity > (0)::numeric))` (validated: True)
- `supplier_material_quotes_unit_price_check` — `CHECK ((unit_price >= (0)::numeric))` (validated: True)
- `fk20_quote_supplier_kind` — `FOREIGN KEY (supplier_id, shg_id, supplier_kind) REFERENCES stakeholders(id, shg_id, kind)` (validated: True)
- `supplier_material_quotes_material_id_shg_id_fkey` — `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)` (validated: True)
- `supplier_material_quotes_supplier_id_shg_id_fkey` — `FOREIGN KEY (supplier_id, shg_id) REFERENCES stakeholders(id, shg_id)` (validated: True)
- `supplier_material_quotes_pkey` — `PRIMARY KEY (id)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_quote_material ON public.supplier_material_quotes USING btree (shg_id, material_id, quoted_at)`
- `CREATE UNIQUE INDEX supplier_material_quotes_pkey ON public.supplier_material_quotes USING btree (id)`

**Triggers**

- None.

## users

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| full_name | text | NO | `—` |
| email | text | NO | `—` |
| phone | text | YES | `—` |
| password_hash | text | NO | `—` |
| role | text | NO | `'coordinator'::text` |
| last_login_at | timestamp with time zone | YES | `—` |
| archived_at | timestamp with time zone | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `users_role_check` — `CHECK ((role = ANY (ARRAY['coordinator'::text, 'viewer'::text])))` (validated: True)
- `users_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)` (validated: True)
- `users_pkey` — `PRIMARY KEY (id)` (validated: True)
- `users_id_shg_id_key` — `UNIQUE (id, shg_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX uq_users_email ON public.users USING btree (lower(email))`
- `CREATE UNIQUE INDEX users_id_shg_id_key ON public.users USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX users_pkey ON public.users USING btree (id)`

**Triggers**

- `CREATE TRIGGER trg_users_upd BEFORE UPDATE ON public.users FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## verified_member_earnings

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| allocation_id | bigint | NO | `—` |
| evidence_inspection_id | bigint | NO | `—` |
| compensation_snapshot | jsonb | NO | `—` |
| amount | numeric | NO | `—` |
| verified_at | timestamp with time zone | NO | `now()` |
| verified_by | bigint | NO | `—` |
| idempotency_key | text | NO | `—` |

**Constraints**

- `verified_member_earnings_amount_check` — `CHECK ((amount > (0)::numeric))` (validated: True)
- `verified_member_earnings_compensation_snapshot_check` — `CHECK ((jsonb_typeof(compensation_snapshot) = 'object'::text))` (validated: True)
- `verified_member_earnings_idempotency_key_check` — `CHECK ((btrim(idempotency_key) <> ''::text))` (validated: True)
- `verified_member_earnings_allocation_id_member_id_shg_id_fkey` — `FOREIGN KEY (allocation_id, member_id, shg_id) REFERENCES work_allocations(id, member_id, shg_id)` (validated: True)
- `verified_member_earnings_evidence_inspection_id_shg_id_fkey` — `FOREIGN KEY (evidence_inspection_id, shg_id) REFERENCES production_inspections(id, shg_id)` (validated: True)
- `verified_member_earnings_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)` (validated: True)
- `verified_member_earnings_verified_by_shg_id_fkey` — `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `verified_member_earnings_pkey` — `PRIMARY KEY (id)` (validated: True)
- `verified_member_earnings_id_shg_id_member_id_key` — `UNIQUE (id, shg_id, member_id)` (validated: True)
- `verified_member_earnings_shg_id_idempotency_key_key` — `UNIQUE (shg_id, idempotency_key)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_earnings_member ON public.verified_member_earnings USING btree (shg_id, member_id, verified_at)`
- `CREATE UNIQUE INDEX uq20_earning_inspection ON public.verified_member_earnings USING btree (allocation_id, evidence_inspection_id) WHERE (evidence_inspection_id IS NOT NULL)`
- `CREATE UNIQUE INDEX verified_member_earnings_id_shg_id_member_id_key ON public.verified_member_earnings USING btree (id, shg_id, member_id)`
- `CREATE UNIQUE INDEX verified_member_earnings_pkey ON public.verified_member_earnings USING btree (id)`
- `CREATE UNIQUE INDEX verified_member_earnings_shg_id_idempotency_key_key ON public.verified_member_earnings USING btree (shg_id, idempotency_key)`

**Triggers**

- `CREATE TRIGGER yf20_earning_evidence BEFORE INSERT ON public.verified_member_earnings FOR EACH ROW EXECUTE FUNCTION yf20_guard_earning_evidence()`
- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.verified_member_earnings FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`

## work_allocations

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| shg_id | bigint | NO | `—` |
| order_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| task_id | bigint | NO | `—` |
| availability_id | bigint | NO | `—` |
| starts_at | timestamp with time zone | NO | `—` |
| ends_at | timestamp with time zone | NO | `—` |
| assigned_qty | numeric | NO | `0` |
| assigned_hours | numeric | NO | `—` |
| pay_method | text | NO | `—` |
| pay_rate | numeric | YES | `—` |
| fixed_amount | numeric | YES | `—` |
| pay_agreed_at | timestamp with time zone | NO | `now()` |
| pay_agreed_note | text | YES | `—` |
| status | text | NO | `'planned'::text` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |
| order_item_id | bigint | NO | `—` |

**Constraints**

- `ck_wa_pay` — `CHECK ((((pay_method = ANY (ARRAY['unit'::text, 'hour'::text])) AND (pay_rate IS NOT NULL) AND (fixed_amount IS NULL)) OR ((pay_method = ANY (ARRAY['task'::text, 'agreed'::text])) AND (fixed_amount IS NOT NULL) AND (pay_rate IS NULL))))` (validated: True)
- `ck_wa_window` — `CHECK (((ends_at > starts_at) AND (assigned_hours <= (EXTRACT(epoch FROM (ends_at - starts_at)) / 3600.0))))` (validated: True)
- `work_allocations_assigned_hours_check` — `CHECK ((assigned_hours > (0)::numeric))` (validated: True)
- `work_allocations_assigned_qty_check` — `CHECK ((assigned_qty >= (0)::numeric))` (validated: True)
- `work_allocations_fixed_amount_check` — `CHECK ((fixed_amount >= (0)::numeric))` (validated: True)
- `work_allocations_pay_method_check` — `CHECK ((pay_method = ANY (ARRAY['unit'::text, 'hour'::text, 'task'::text, 'agreed'::text])))` (validated: True)
- `work_allocations_pay_rate_check` — `CHECK ((pay_rate >= (0)::numeric))` (validated: True)
- `work_allocations_status_check` — `CHECK ((status = ANY (ARRAY['planned'::text, 'active'::text, 'completed'::text, 'cancelled'::text])))` (validated: True)
- `fk_allocation_order_item` — `FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES order_items(id, order_id, shg_id)` (validated: True)
- `work_allocations_availability_id_member_id_fkey` — `FOREIGN KEY (availability_id, member_id) REFERENCES member_availability(id, member_id)` (validated: True)
- `work_allocations_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)` (validated: True)
- `work_allocations_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)` (validated: True)
- `work_allocations_task_id_fkey` — `FOREIGN KEY (task_id) REFERENCES product_tasks(id)` (validated: True)
- `work_allocations_pkey` — `PRIMARY KEY (id)` (validated: True)
- `uq20_allocation_item_scope` — `UNIQUE (id, order_item_id, shg_id)` (validated: True)
- `uq20_allocation_member` — `UNIQUE (id, member_id, shg_id)` (validated: True)
- `uq20_work_allocations_tenant` — `UNIQUE (id, shg_id)` (validated: True)
- `ex_wa_no_overlap` — `EXCLUDE USING gist (member_id WITH =, tstzrange(starts_at, ends_at, '[)'::text) WITH &&) WHERE ((status <> 'cancelled'::text))` (validated: True)

**Indexes**

- `CREATE INDEX ex_wa_no_overlap ON public.work_allocations USING gist (member_id, tstzrange(starts_at, ends_at, '[)'::text)) WHERE (status <> 'cancelled'::text)`
- `CREATE INDEX ix_allocation_order_item ON public.work_allocations USING btree (order_item_id)`
- `CREATE INDEX ix_wa_avail ON public.work_allocations USING btree (availability_id)`
- `CREATE INDEX ix_wa_order ON public.work_allocations USING btree (order_id)`
- `CREATE UNIQUE INDEX uq20_allocation_item_scope ON public.work_allocations USING btree (id, order_item_id, shg_id)`
- `CREATE UNIQUE INDEX uq20_allocation_member ON public.work_allocations USING btree (id, member_id, shg_id)`
- `CREATE UNIQUE INDEX uq20_work_allocations_tenant ON public.work_allocations USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX work_allocations_pkey ON public.work_allocations USING btree (id)`

**Triggers**

- `CREATE TRIGGER trg_alloc_checks BEFORE INSERT OR UPDATE ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION trg_alloc_checks()`
- `CREATE TRIGGER trg_wa_legacy_item BEFORE INSERT OR UPDATE OF order_item_id, order_id ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION yuktiflow_assign_legacy_item()`
- `CREATE TRIGGER trg_work_allocations_upd BEFORE UPDATE ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION set_updated_at()`

## worker_daily_participation

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| worker_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| work_date | date | NO | `—` |
| state | text | NO | `—` |
| confirmed_minutes | integer | YES | `—` |
| recorded_by | bigint | NO | `—` |
| recorded_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `worker_daily_participation_check` — `CHECK ((((state = 'join'::text) AND (confirmed_minutes IS NOT NULL) AND ((confirmed_minutes >= 1) AND (confirmed_minutes <= 1440))) OR ((state <> 'join'::text) AND (confirmed_minutes IS NULL))))` (validated: True)
- `worker_daily_participation_state_check` — `CHECK ((state = ANY (ARRAY['join'::text, 'not_join'::text, 'pending'::text])))` (validated: True)
- `worker_daily_participation_recorded_by_shg_id_fkey` — `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `worker_daily_participation_worker_id_shg_id_member_id_fkey` — `FOREIGN KEY (worker_id, shg_id, member_id) REFERENCES worker_memberships(worker_id, shg_id, member_id)` (validated: True)
- `worker_daily_participation_pkey` — `PRIMARY KEY (worker_id, shg_id, work_date)` (validated: True)

**Indexes**

- `CREATE INDEX ix20_daily_shg_date ON public.worker_daily_participation USING btree (shg_id, work_date, state)`
- `CREATE UNIQUE INDEX uq20_worker_daily_join ON public.worker_daily_participation USING btree (worker_id, work_date) WHERE (state = 'join'::text)`
- `CREATE UNIQUE INDEX worker_daily_participation_pkey ON public.worker_daily_participation USING btree (worker_id, shg_id, work_date)`

**Triggers**

- None.

## worker_memberships

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| worker_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| verified_by | bigint | NO | `—` |
| verified_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `worker_memberships_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)` (validated: True)
- `worker_memberships_verified_by_shg_id_fkey` — `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)` (validated: True)
- `worker_memberships_worker_id_fkey` — `FOREIGN KEY (worker_id) REFERENCES workers(id)` (validated: True)
- `worker_memberships_pkey` — `PRIMARY KEY (worker_id, shg_id)` (validated: True)
- `worker_memberships_member_id_key` — `UNIQUE (member_id)` (validated: True)
- `worker_memberships_worker_id_shg_id_member_id_key` — `UNIQUE (worker_id, shg_id, member_id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX worker_memberships_member_id_key ON public.worker_memberships USING btree (member_id)`
- `CREATE UNIQUE INDEX worker_memberships_pkey ON public.worker_memberships USING btree (worker_id, shg_id)`
- `CREATE UNIQUE INDEX worker_memberships_worker_id_shg_id_member_id_key ON public.worker_memberships USING btree (worker_id, shg_id, member_id)`

**Triggers**

- None.

## workers

RLS enabled: False. Forced: False.

| Column | Type | Nullable | Default or generation |
| --- | --- | --- | --- |
| id | bigint | NO | `IDENTITY` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints**

- `workers_pkey` — `PRIMARY KEY (id)` (validated: True)

**Indexes**

- `CREATE UNIQUE INDEX workers_pkey ON public.workers USING btree (id)`

**Triggers**

- None.
