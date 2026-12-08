# YuktiFlow MVP data dictionary

65 business tables observed on PostgreSQL 16.16 at yf20_018_finished_stock.

For referenced foreign keys, the default delete and update action is NO ACTION unless the catalog definition specifies otherwise.

## ai_tool_calls

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CREATE UNIQUE INDEX ai_tool_calls_pkey ON public.ai_tool_calls USING btree (id)`
- `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `PRIMARY KEY (id)`

## allocation_compensation_proposals

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| allocation_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| proposed_by | bigint | NO | `—` |
| reason | text | NO | `—` |
| proposed_method | text | NO | `—` |
| proposed_rate | numeric | NO | `—` |
| recorded_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK ((btrim(reason) <> ''::text))`
- `CHECK ((proposed_method = ANY (ARRAY['unit'::text, 'hour'::text, 'task'::text, 'agreed'::text])))`
- `CHECK ((proposed_rate >= (0)::numeric))`
- `CREATE INDEX ix20_compensation_proposal_allocation ON public.allocation_compensation_proposals USING btree (shg_id, allocation_id)`
- `CREATE TRIGGER yf20_compensation_proposal_immutable BEFORE DELETE OR UPDATE ON public.allocation_compensation_proposals FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE UNIQUE INDEX allocation_compensation_proposals_pkey ON public.allocation_compensation_proposals USING btree (id)`
- `CREATE UNIQUE INDEX uq20_comp_proposal_member ON public.allocation_compensation_proposals USING btree (id, shg_id, member_id)`
- `FOREIGN KEY (allocation_id, member_id, shg_id) REFERENCES work_allocations(id, member_id, shg_id)`
- `FOREIGN KEY (proposed_by, shg_id) REFERENCES users(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id, member_id)`

## audit_events

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CREATE INDEX ix_audit_order ON public.audit_events USING btree (order_id, created_at)`
- `CREATE TRIGGER trg_audit_ro BEFORE DELETE OR UPDATE ON public.audit_events FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE UNIQUE INDEX audit_events_pkey ON public.audit_events USING btree (id)`
- `FOREIGN KEY (actor_id) REFERENCES users(id)`
- `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (id)`

## bom_items

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| product_version_id | bigint | NO | `—` |
| material_id | bigint | NO | `—` |
| qty_per_basis | numeric | NO | `—` |
| basis | text | NO | `'unit'::text` |
| waste_factor | numeric | NO | `0` |
| unit_cost | numeric | NO | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK ((basis = ANY (ARRAY['unit'::text, 'batch'::text])))`
- `CHECK ((qty_per_basis > (0)::numeric))`
- `CHECK ((unit_cost >= (0)::numeric))`
- `CHECK ((waste_factor >= (0)::numeric))`
- `CREATE TRIGGER trg_bom_guard BEFORE INSERT OR DELETE OR UPDATE ON public.bom_items FOR EACH ROW EXECUTE FUNCTION trg_children_guard()`
- `CREATE TRIGGER trg_bom_items_upd BEFORE UPDATE ON public.bom_items FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE UNIQUE INDEX bom_items_pkey ON public.bom_items USING btree (id)`
- `CREATE UNIQUE INDEX bom_items_product_version_id_material_id_key ON public.bom_items USING btree (product_version_id, material_id)`
- `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)`
- `FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (product_version_id, material_id)`

## business_event_outbox

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| event_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| published_at | timestamp with time zone | YES | `—` |
| attempts | integer | NO | `0` |

**Constraints, indexes and triggers**

- `CHECK ((attempts >= 0))`
- `CREATE INDEX ix20_outbox_pending ON public.business_event_outbox USING btree (event_id) WHERE (published_at IS NULL)`
- `CREATE UNIQUE INDEX business_event_outbox_pkey ON public.business_event_outbox USING btree (event_id)`
- `FOREIGN KEY (event_id, shg_id) REFERENCES business_events(id, shg_id)`
- `PRIMARY KEY (event_id)`

## business_events

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| event_type | text | NO | `—` |
| occurred_at | timestamp with time zone | NO | `now()` |
| order_id | bigint | YES | `—` |
| actor_id | bigint | YES | `—` |
| deduplication_key | text | NO | `—` |
| payload | jsonb | NO | `—` |

**Constraints, indexes and triggers**

- `CHECK ((btrim(deduplication_key) <> ''::text))`
- `CHECK ((btrim(event_type) <> ''::text))`
- `CHECK ((jsonb_typeof(payload) = 'object'::text))`
- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.business_events FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_outbox AFTER INSERT ON public.business_events FOR EACH ROW EXECUTE FUNCTION yf20_enqueue_event()`
- `CREATE UNIQUE INDEX business_events_id_shg_id_key ON public.business_events USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX business_events_pkey ON public.business_events USING btree (id)`
- `CREATE UNIQUE INDEX business_events_shg_id_deduplication_key_key ON public.business_events USING btree (shg_id, deduplication_key)`
- `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (shg_id, deduplication_key)`

## cash_commitments

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| amount | numeric | NO | `—` |
| recorded_by | bigint | NO | `—` |
| evidence_ref | text | NO | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK ((amount > (0)::numeric))`
- `CHECK ((btrim(evidence_ref) <> ''::text))`
- `CREATE TRIGGER aa_yf20_cash_budget BEFORE INSERT ON public.cash_commitments FOR EACH ROW EXECUTE FUNCTION yf20_cash_budget_guard()`
- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.cash_commitments FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE UNIQUE INDEX cash_commitments_id_shg_id_key ON public.cash_commitments USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX cash_commitments_pkey ON public.cash_commitments USING btree (id)`
- `CREATE UNIQUE INDEX cash_commitments_shg_id_evidence_ref_key ON public.cash_commitments USING btree (shg_id, evidence_ref)`
- `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (shg_id, evidence_ref)`

## cash_entries

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| kind | text | NO | `—` |
| amount | numeric | NO | `—` |
| order_id | bigint | YES | `—` |
| commitment_id | bigint | YES | `—` |
| reverses_id | bigint | YES | `—` |
| verified_by | bigint | NO | `—` |
| verified_at | timestamp with time zone | NO | `now()` |
| evidence_ref | text | NO | `—` |

**Constraints, indexes and triggers**

- `CHECK (((amount >= (0)::numeric) AND ((amount > (0)::numeric) OR (kind = 'opening'::text))))`
- `CHECK (((kind <> 'opening'::text) OR (reverses_id IS NULL)))`
- `CHECK (((kind = 'expense_payment'::text) = (commitment_id IS NOT NULL)))`
- `CHECK (((kind = ANY (ARRAY['customer_advance'::text, 'customer_receipt'::text])) = (order_id IS NOT NULL)))`
- `CHECK ((btrim(evidence_ref) <> ''::text))`
- `CHECK ((kind = ANY (ARRAY['opening'::text, 'customer_advance'::text, 'customer_receipt'::text, 'expense_payment'::text])))`
- `CHECK ((reverses_id IS DISTINCT FROM id))`
- `CREATE INDEX ix20_cash_commitment ON public.cash_entries USING btree (commitment_id)`
- `CREATE INDEX ix20_cash_order ON public.cash_entries USING btree (order_id)`
- `CREATE TRIGGER aa_yf20_cash_budget BEFORE INSERT ON public.cash_entries FOR EACH ROW EXECUTE FUNCTION yf20_cash_budget_guard()`
- `CREATE TRIGGER yf20_cash_entry_guard BEFORE INSERT ON public.cash_entries FOR EACH ROW EXECUTE FUNCTION yf20_cash_entry_guard()`
- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.cash_entries FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE UNIQUE INDEX cash_entries_id_shg_id_key ON public.cash_entries USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX cash_entries_pkey ON public.cash_entries USING btree (id)`
- `CREATE UNIQUE INDEX cash_entries_reverses_id_key ON public.cash_entries USING btree (reverses_id)`
- `CREATE UNIQUE INDEX cash_entries_shg_id_evidence_ref_key ON public.cash_entries USING btree (shg_id, evidence_ref)`
- `CREATE UNIQUE INDEX uq20_cash_opening ON public.cash_entries USING btree (shg_id) WHERE (kind = 'opening'::text)`
- `FOREIGN KEY (commitment_id, shg_id) REFERENCES cash_commitments(id, shg_id)`
- `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `FOREIGN KEY (reverses_id, shg_id) REFERENCES cash_entries(id, shg_id)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (reverses_id)`
- `UNIQUE (shg_id, evidence_ref)`

## compensation_member_consents

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| proposal_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| consented_by | bigint | NO | `—` |
| consented_at | timestamp with time zone | NO | `now()` |
| evidence_ref | text | NO | `—` |

**Constraints, indexes and triggers**

- `CHECK ((btrim(evidence_ref) <> ''::text))`
- `CREATE TRIGGER yf20_compensation_member_guard BEFORE INSERT ON public.compensation_member_consents FOR EACH ROW EXECUTE FUNCTION yf20_compensation_member_guard()`
- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.compensation_member_consents FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE UNIQUE INDEX compensation_member_consents_pkey ON public.compensation_member_consents USING btree (proposal_id)`
- `FOREIGN KEY (consented_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (proposal_id, shg_id, member_id) REFERENCES allocation_compensation_proposals(id, shg_id, member_id)`
- `PRIMARY KEY (proposal_id)`

## disruption_events

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK (((confidence >= (0)::numeric) AND (confidence <= (1)::numeric)))`
- `CHECK (((jsonb_typeof(extracted) = 'object'::text) AND (extracted ? 'schema_version'::text)))`
- `CHECK (((source <> 'ai_extracted'::text) OR (status <> 'applied'::text) OR (confirmed_by IS NOT NULL)))`
- `CHECK (((status = ANY (ARRAY['pending'::text, 'rejected'::text])) OR ((confirmed_by IS NOT NULL) AND (confirmed_at IS NOT NULL))))`
- `CHECK ((source = ANY (ARRAY['form'::text, 'ai_extracted'::text])))`
- `CHECK ((status = ANY (ARRAY['pending'::text, 'confirmed'::text, 'rejected'::text, 'applied'::text])))`
- `CHECK ((type = ANY (ARRAY['material_delay'::text, 'material_shortage'::text, 'member_unavailable'::text, 'quality_failure'::text, 'deadline_change'::text, 'quantity_change'::text, 'other'::text])))`
- `CREATE TRIGGER trg_disruption_events_upd BEFORE UPDATE ON public.disruption_events FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER trg_disruption_tenant BEFORE INSERT ON public.disruption_events FOR EACH ROW EXECUTE FUNCTION yuktiflow_disruption_shg()`
- `CREATE UNIQUE INDEX disruption_events_id_order_id_key ON public.disruption_events USING btree (id, order_id)`
- `CREATE UNIQUE INDEX disruption_events_pkey ON public.disruption_events USING btree (id)`
- `CREATE UNIQUE INDEX uq20_disruption_events_tenant ON public.disruption_events USING btree (id, shg_id)`
- `FOREIGN KEY (affected_lot_id) REFERENCES material_lots(id)`
- `FOREIGN KEY (affected_lot_id, affected_material_id) REFERENCES material_lots(id, material_id)`
- `FOREIGN KEY (affected_lot_id, shg_id) REFERENCES material_lots(id, shg_id)`
- `FOREIGN KEY (affected_material_id) REFERENCES materials(id)`
- `FOREIGN KEY (affected_material_id, shg_id) REFERENCES materials(id, shg_id)`
- `FOREIGN KEY (affected_member_id) REFERENCES members(id)`
- `FOREIGN KEY (affected_member_id, shg_id) REFERENCES members(id, shg_id)`
- `FOREIGN KEY (confirmed_by) REFERENCES users(id)`
- `FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (entered_by) REFERENCES users(id)`
- `FOREIGN KEY (entered_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (order_id) REFERENCES orders(id)`
- `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, order_id)`
- `UNIQUE (id, shg_id)`

## equipment

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| location_id | bigint | NO | `—` |
| name | text | NO | `—` |

**Constraints, indexes and triggers**

- `CHECK ((btrim(name) <> ''::text))`
- `CREATE UNIQUE INDEX equipment_id_shg_id_key ON public.equipment USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX equipment_location_id_name_key ON public.equipment USING btree (location_id, name)`
- `CREATE UNIQUE INDEX equipment_pkey ON public.equipment USING btree (id)`
- `FOREIGN KEY (location_id, shg_id) REFERENCES stock_locations(id, shg_id)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (location_id, name)`

## equipment_reservations

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| equipment_id | bigint | NO | `—` |
| batch_id | bigint | NO | `—` |
| order_item_id | bigint | NO | `—` |
| product_version_id | bigint | NO | `—` |
| starts_at | timestamp with time zone | NO | `—` |
| ends_at | timestamp with time zone | NO | `—` |
| cancelled_at | timestamp with time zone | YES | `—` |

**Constraints, indexes and triggers**

- `CHECK ((ends_at > starts_at))`
- `CREATE INDEX equipment_reservations_equipment_id_tstzrange_excl ON public.equipment_reservations USING gist (equipment_id, tstzrange(starts_at, ends_at, '[)'::text)) WHERE (cancelled_at IS NULL)`
- `CREATE INDEX ix20_equipment_batch ON public.equipment_reservations USING btree (batch_id)`
- `CREATE UNIQUE INDEX equipment_reservations_pkey ON public.equipment_reservations USING btree (id)`
- `EXCLUDE USING gist (equipment_id WITH =, tstzrange(starts_at, ends_at, '[)'::text) WITH &&) WHERE ((cancelled_at IS NULL))`
- `FOREIGN KEY (batch_id, order_item_id, product_version_id, shg_id) REFERENCES production_batches(id, order_item_id, product_version_id, shg_id)`
- `FOREIGN KEY (equipment_id, shg_id) REFERENCES equipment(id, shg_id)`
- `PRIMARY KEY (id)`

## financial_policies

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| shg_id | bigint | NO | `—` |
| version | integer | NO | `—` |
| pricing_method | text | YES | `—` |
| profit_target | numeric | YES | `—` |
| minimum_voters | integer | YES | `—` |
| minimum_yes_fraction | numeric | YES | `—` |
| created_by | bigint | NO | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK (((minimum_voters IS NULL) = (minimum_yes_fraction IS NULL)))`
- `CHECK (((minimum_yes_fraction > (0)::numeric) AND (minimum_yes_fraction <= (1)::numeric)))`
- `CHECK (((pricing_method IS NULL) = (profit_target IS NULL)))`
- `CHECK (((profit_target >= (0)::numeric) AND ((pricing_method <> 'margin'::text) OR (profit_target < (1)::numeric))))`
- `CHECK ((minimum_voters > 0))`
- `CHECK ((pricing_method = ANY (ARRAY['margin'::text, 'markup'::text])))`
- `CHECK ((version > 0))`
- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.financial_policies FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE UNIQUE INDEX financial_policies_pkey ON public.financial_policies USING btree (shg_id, version)`
- `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (shg_id, version)`

## finished_stock_lots

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| product_version_id | bigint | NO | `—` |
| inspection_id | bigint | NO | `—` |
| location_id | bigint | NO | `—` |
| quantity | numeric | NO | `—` |
| expires_at | timestamp with time zone | YES | `—` |
| recorded_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK ((expires_at > recorded_at))`
- `CHECK ((quantity > (0)::numeric))`
- `CREATE INDEX ix20_finished_location ON public.finished_stock_lots USING btree (shg_id, location_id, product_version_id)`
- `CREATE TRIGGER yf20_finished_lot_immutable BEFORE DELETE OR UPDATE ON public.finished_stock_lots FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_finished_stock_evidence BEFORE INSERT ON public.finished_stock_lots FOR EACH ROW EXECUTE FUNCTION yf20_finished_stock_evidence()`
- `CREATE UNIQUE INDEX finished_stock_lots_id_product_version_id_shg_id_key ON public.finished_stock_lots USING btree (id, product_version_id, shg_id)`
- `CREATE UNIQUE INDEX finished_stock_lots_inspection_id_key ON public.finished_stock_lots USING btree (inspection_id)`
- `CREATE UNIQUE INDEX finished_stock_lots_pkey ON public.finished_stock_lots USING btree (id)`
- `FOREIGN KEY (inspection_id, shg_id) REFERENCES production_inspections(id, shg_id)`
- `FOREIGN KEY (location_id, shg_id) REFERENCES stock_locations(id, shg_id)`
- `FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, product_version_id, shg_id)`
- `UNIQUE (inspection_id)`

## finished_stock_reservations

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| order_item_id | bigint | NO | `—` |
| product_version_id | bigint | NO | `—` |
| lot_id | bigint | NO | `—` |
| quantity | numeric | NO | `—` |
| released_quantity | numeric | NO | `0` |

**Constraints, indexes and triggers**

- `CHECK (((released_quantity >= (0)::numeric) AND (released_quantity <= quantity)))`
- `CHECK ((quantity > (0)::numeric))`
- `CREATE INDEX ix20_finished_reservation_lot ON public.finished_stock_reservations USING btree (lot_id)`
- `CREATE TRIGGER yf20_finished_claim_guard BEFORE INSERT OR DELETE OR UPDATE ON public.finished_stock_reservations FOR EACH ROW EXECUTE FUNCTION yf20_finished_claim_guard()`
- `CREATE UNIQUE INDEX finished_stock_reservations_id_order_item_id_shg_id_key ON public.finished_stock_reservations USING btree (id, order_item_id, shg_id)`
- `CREATE UNIQUE INDEX finished_stock_reservations_order_item_id_lot_id_key ON public.finished_stock_reservations USING btree (order_item_id, lot_id)`
- `CREATE UNIQUE INDEX finished_stock_reservations_pkey ON public.finished_stock_reservations USING btree (id)`
- `FOREIGN KEY (lot_id, product_version_id, shg_id) REFERENCES finished_stock_lots(id, product_version_id, shg_id)`
- `FOREIGN KEY (order_item_id, product_version_id, shg_id) REFERENCES order_items(id, product_version_id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, order_item_id, shg_id)`
- `UNIQUE (order_item_id, lot_id)`

## inventory_movements

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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
| claim_activity_id | bigint | YES | `—` |

**Constraints, indexes and triggers**

- `CHECK ((((type = ANY (ARRAY['consume'::text, 'waste'::text])) AND (qty_delta < (0)::numeric)) OR ((type = 'reversal'::text) AND (qty_delta > (0)::numeric)) OR (type = 'adjust'::text)))`
- `CHECK (((type = 'reversal'::text) = (reverses_id IS NOT NULL)))`
- `CHECK ((qty_delta <> (0)::numeric))`
- `CHECK ((type = ANY (ARRAY['consume'::text, 'waste'::text, 'adjust'::text, 'reversal'::text])))`
- `CREATE INDEX ix20_inventory_movements_scope ON public.inventory_movements USING btree (shg_id, lot_id)`
- `CREATE INDEX ix_mv_lot ON public.inventory_movements USING btree (lot_id)`
- `CREATE INDEX ix_mv_res ON public.inventory_movements USING btree (reservation_id)`
- `CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.inventory_movements FOR EACH ROW EXECUTE FUNCTION yf20_inherit_tenant('lot_id', 'material_lots')`
- `CREATE TRIGGER ab_yf20_commitment_protection BEFORE INSERT ON public.inventory_movements FOR EACH ROW EXECUTE FUNCTION yf20_protect_lot_commitments()`
- `CREATE TRIGGER trg_mv_guard BEFORE INSERT OR DELETE OR UPDATE ON public.inventory_movements FOR EACH ROW EXECUTE FUNCTION trg_mv_guard()`
- `CREATE UNIQUE INDEX inventory_movements_claim_activity_id_key ON public.inventory_movements USING btree (claim_activity_id)`
- `CREATE UNIQUE INDEX inventory_movements_pkey ON public.inventory_movements USING btree (id)`
- `CREATE UNIQUE INDEX inventory_movements_reverses_id_key ON public.inventory_movements USING btree (reverses_id)`
- `CREATE UNIQUE INDEX uq20_inventory_movements_tenant ON public.inventory_movements USING btree (id, shg_id)`
- `FOREIGN KEY (claim_activity_id, shg_id) REFERENCES material_lot_activity(id, shg_id)`
- `FOREIGN KEY (created_by) REFERENCES users(id)`
- `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (lot_id) REFERENCES material_lots(id)`
- `FOREIGN KEY (lot_id, shg_id) REFERENCES material_lots(id, shg_id)`
- `FOREIGN KEY (production_event_id) REFERENCES production_events(id)`
- `FOREIGN KEY (production_event_id, shg_id) REFERENCES production_events(id, shg_id)`
- `FOREIGN KEY (reservation_id) REFERENCES material_reservations(id)`
- `FOREIGN KEY (reservation_id, shg_id) REFERENCES material_reservations(id, shg_id)`
- `FOREIGN KEY (reverses_id) REFERENCES inventory_movements(id)`
- `FOREIGN KEY (reverses_id, shg_id) REFERENCES inventory_movements(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (claim_activity_id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (reverses_id)`

## material_lot_activity

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| reservation_id | bigint | NO | `—` |
| lot_id | bigint | NO | `—` |
| kind | text | NO | `—` |
| quantity | numeric | NO | `—` |
| actor_id | bigint | NO | `—` |
| recorded_at | timestamp with time zone | NO | `now()` |
| event_key | text | NO | `—` |
| reason | text | NO | `—` |

**Constraints, indexes and triggers**

- `CHECK ((btrim(event_key) <> ''::text))`
- `CHECK ((btrim(reason) <> ''::text))`
- `CHECK ((kind = ANY (ARRAY['consume'::text, 'release'::text, 'damage'::text])))`
- `CHECK ((quantity > (0)::numeric))`
- `CREATE INDEX ix20_lot_activity_claim ON public.material_lot_activity USING btree (reservation_id, lot_id)`
- `CREATE TRIGGER yf20_check_lot_activity BEFORE INSERT ON public.material_lot_activity FOR EACH ROW EXECUTE FUNCTION yf20_check_lot_activity()`
- `CREATE TRIGGER yf20_lot_activity_history BEFORE DELETE OR UPDATE ON public.material_lot_activity FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_post_lot_activity AFTER INSERT ON public.material_lot_activity FOR EACH ROW EXECUTE FUNCTION yf20_post_lot_activity()`
- `CREATE UNIQUE INDEX material_lot_activity_id_shg_id_key ON public.material_lot_activity USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX material_lot_activity_pkey ON public.material_lot_activity USING btree (id)`
- `CREATE UNIQUE INDEX material_lot_activity_shg_id_event_key_key ON public.material_lot_activity USING btree (shg_id, event_key)`
- `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (reservation_id, lot_id, shg_id) REFERENCES material_lot_commitments(reservation_id, lot_id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (shg_id, event_key)`

## material_lot_commitments

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| shg_id | bigint | NO | `—` |
| reservation_id | bigint | NO | `—` |
| material_id | bigint | NO | `—` |
| lot_id | bigint | NO | `—` |
| quantity | numeric | NO | `—` |
| recorded_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK ((quantity > (0)::numeric))`
- `CREATE INDEX ix20_commitment_lot ON public.material_lot_commitments USING btree (lot_id)`
- `CREATE TRIGGER yf20_lot_commitment BEFORE INSERT ON public.material_lot_commitments FOR EACH ROW EXECUTE FUNCTION yf20_guard_lot_commitment()`
- `CREATE TRIGGER yf20_resource_history BEFORE DELETE OR UPDATE ON public.material_lot_commitments FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE UNIQUE INDEX material_lot_commitments_pkey ON public.material_lot_commitments USING btree (reservation_id, lot_id)`
- `CREATE UNIQUE INDEX uq20_lot_commitment_scope ON public.material_lot_commitments USING btree (reservation_id, lot_id, shg_id)`
- `FOREIGN KEY (lot_id, material_id, shg_id) REFERENCES material_lots(id, material_id, shg_id)`
- `FOREIGN KEY (reservation_id, material_id, shg_id) REFERENCES material_reservations(id, material_id, shg_id)`
- `PRIMARY KEY (reservation_id, lot_id)`
- `UNIQUE (reservation_id, lot_id, shg_id)`

## material_lots

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK ((((status = ANY (ARRAY['expected'::text, 'cancelled'::text])) AND (qty_received IS NULL)) OR ((status = 'received'::text) AND (qty_received IS NOT NULL) AND (received_at IS NOT NULL)) OR ((status = 'verified'::text) AND (qty_received IS NOT NULL) AND (received_at IS NOT NULL) AND (verified_at IS NOT NULL) AND (verified_by IS NOT NULL))))`
- `CHECK ((eta_source = ANY (ARRAY['supplier'::text, 'coordinator'::text])))`
- `CHECK ((qty_expected >= (0)::numeric))`
- `CHECK ((qty_received >= (0)::numeric))`
- `CHECK ((quality_status = ANY (ARRAY['pending'::text, 'accepted'::text, 'rejected'::text])))`
- `CHECK ((status = ANY (ARRAY['expected'::text, 'received'::text, 'verified'::text, 'cancelled'::text])))`
- `CHECK ((unit_cost >= (0)::numeric))`
- `CREATE TRIGGER trg_lot_tenant BEFORE INSERT ON public.material_lots FOR EACH ROW EXECUTE FUNCTION yuktiflow_lot_shg()`
- `CREATE TRIGGER trg_material_lots_upd BEFORE UPDATE ON public.material_lots FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE UNIQUE INDEX material_lots_id_material_id_key ON public.material_lots USING btree (id, material_id)`
- `CREATE UNIQUE INDEX material_lots_pkey ON public.material_lots USING btree (id)`
- `CREATE UNIQUE INDEX uq20_lot_material_scope ON public.material_lots USING btree (id, material_id, shg_id)`
- `CREATE UNIQUE INDEX uq_lot_tenant ON public.material_lots USING btree (id, shg_id)`
- `FOREIGN KEY (location_id, shg_id) REFERENCES stock_locations(id, shg_id)`
- `FOREIGN KEY (material_id) REFERENCES materials(id)`
- `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)`
- `FOREIGN KEY (verified_by) REFERENCES users(id)`
- `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, material_id)`
- `UNIQUE (id, material_id, shg_id)`
- `UNIQUE (id, shg_id)`

## material_reservations

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK (((needed_until IS NULL) OR (needed_until > needed_from)))`
- `CHECK ((qty_released <= qty_reserved))`
- `CHECK ((qty_released >= (0)::numeric))`
- `CHECK ((qty_reserved > (0)::numeric))`
- `CHECK ((status = ANY (ARRAY['active'::text, 'fulfilled'::text, 'released'::text, 'cancelled'::text])))`
- `CREATE INDEX ix_res_material ON public.material_reservations USING btree (material_id, status, needed_from)`
- `CREATE INDEX ix_reservation_order_item ON public.material_reservations USING btree (order_item_id)`
- `CREATE TRIGGER trg_material_reservations_upd BEFORE UPDATE ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER trg_res_guard BEFORE UPDATE ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION trg_res_guard()`
- `CREATE TRIGGER trg_res_legacy_item BEFORE INSERT OR UPDATE OF order_item_id, order_id ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION yuktiflow_assign_legacy_item()`
- `CREATE TRIGGER yf20_guard_claimed_reservation BEFORE UPDATE ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION yf20_guard_claimed_reservation()`
- `CREATE TRIGGER yf20_guard_order_release BEFORE INSERT ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION yf20_guard_order_release()`
- `CREATE UNIQUE INDEX material_reservations_id_material_id_key ON public.material_reservations USING btree (id, material_id)`
- `CREATE UNIQUE INDEX material_reservations_pkey ON public.material_reservations USING btree (id)`
- `CREATE UNIQUE INDEX uq20_material_reservations_tenant ON public.material_reservations USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX uq20_res_material_scope ON public.material_reservations USING btree (id, material_id, shg_id)`
- `FOREIGN KEY (created_by) REFERENCES users(id)`
- `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (lot_id, material_id) REFERENCES material_lots(id, material_id)`
- `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)`
- `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES order_items(id, order_id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, material_id)`
- `UNIQUE (id, material_id, shg_id)`
- `UNIQUE (id, shg_id)`

## materials

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| name | text | NO | `—` |
| category | text | YES | `—` |
| stock_unit | text | NO | `—` |
| archived_at | timestamp with time zone | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CREATE TRIGGER trg_material_unit BEFORE UPDATE ON public.materials FOR EACH ROW EXECUTE FUNCTION trg_material_unit()`
- `CREATE TRIGGER trg_materials_upd BEFORE UPDATE ON public.materials FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE UNIQUE INDEX materials_id_shg_id_key ON public.materials USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX materials_pkey ON public.materials USING btree (id)`
- `CREATE UNIQUE INDEX uq_materials_name ON public.materials USING btree (shg_id, lower(name))`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`

## member_availability

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK (((hours > (0)::numeric) AND (hours <= (EXTRACT(epoch FROM (end_at - start_at)) / 3600.0))))`
- `CHECK (((status <> 'confirmed'::text) OR ((confirmed_by IS NOT NULL) AND (confirmed_at IS NOT NULL))))`
- `CHECK ((end_at > start_at))`
- `CHECK ((status = ANY (ARRAY['proposed'::text, 'confirmed'::text, 'cancelled'::text])))`
- `CREATE INDEX ex_av_no_overlap ON public.member_availability USING gist (member_id, tstzrange(start_at, end_at, '[)'::text)) WHERE (status <> 'cancelled'::text)`
- `CREATE INDEX ix20_member_availability_scope ON public.member_availability USING btree (shg_id, member_id)`
- `CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.member_availability FOR EACH ROW EXECUTE FUNCTION yf20_inherit_tenant('member_id', 'members')`
- `CREATE TRIGGER trg_member_availability_upd BEFORE UPDATE ON public.member_availability FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE UNIQUE INDEX member_availability_id_member_id_key ON public.member_availability USING btree (id, member_id)`
- `CREATE UNIQUE INDEX member_availability_pkey ON public.member_availability USING btree (id)`
- `CREATE UNIQUE INDEX uq20_member_availability_tenant ON public.member_availability USING btree (id, shg_id)`
- `EXCLUDE USING gist (member_id WITH =, tstzrange(start_at, end_at, '[)'::text) WITH &&) WHERE ((status <> 'cancelled'::text))`
- `FOREIGN KEY (confirmed_by) REFERENCES users(id)`
- `FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (member_id) REFERENCES members(id)`
- `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, member_id)`
- `UNIQUE (id, shg_id)`

## member_skills

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| member_id | bigint | NO | `—` |
| skill_name | text | NO | `—` |
| proficiency | text | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK ((proficiency = ANY (ARRAY['basic'::text, 'skilled'::text, 'expert'::text])))`
- `CREATE UNIQUE INDEX member_skills_pkey ON public.member_skills USING btree (id)`
- `CREATE UNIQUE INDEX uq_member_skill ON public.member_skills USING btree (member_id, lower(skill_name))`
- `FOREIGN KEY (member_id) REFERENCES members(id)`
- `PRIMARY KEY (id)`

## members

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK ((work_mode = ANY (ARRAY['home'::text, 'centre'::text, 'hybrid'::text])))`
- `CREATE TRIGGER trg_members_upd BEFORE UPDATE ON public.members FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE UNIQUE INDEX members_id_shg_id_key ON public.members USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX members_pkey ON public.members USING btree (id)`
- `CREATE UNIQUE INDEX uq_member_user ON public.members USING btree (user_id)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `FOREIGN KEY (user_id, shg_id) REFERENCES users(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (user_id)`

## onboarding_sessions

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK ((((confirmed_at IS NULL) AND (shg_id IS NULL) AND (confirmed_by IS NULL)) OR ((confirmed_at IS NOT NULL) AND (shg_id IS NOT NULL) AND (confirmed_by IS NOT NULL) AND ((confirmed_at >= created_at) AND (confirmed_at <= expires_at)))))`
- `CHECK ((expires_at > created_at))`
- `CHECK ((jsonb_typeof(answers) = 'object'::text))`
- `CHECK ((octet_length(resume_token_hash) = 32))`
- `CHECK ((questionnaire_version > 0))`
- `CHECK ((revision > 0))`
- `CREATE UNIQUE INDEX onboarding_sessions_pkey ON public.onboarding_sessions USING btree (id)`
- `CREATE UNIQUE INDEX onboarding_sessions_resume_token_hash_key ON public.onboarding_sessions USING btree (resume_token_hash)`
- `CREATE UNIQUE INDEX onboarding_sessions_shg_id_key ON public.onboarding_sessions USING btree (shg_id)`
- `FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (id)`
- `UNIQUE (resume_token_hash)`
- `UNIQUE (shg_id)`

## operation_requests

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| shg_id | bigint | NO | `—` |
| actor_id | bigint | NO | `—` |
| operation | text | NO | `—` |
| request_key | text | NO | `—` |
| payload_hash | bytea | NO | `—` |
| response | jsonb | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK ((btrim(operation) <> ''::text))`
- `CHECK ((btrim(request_key) <> ''::text))`
- `CHECK ((octet_length(payload_hash) = 32))`
- `CREATE UNIQUE INDEX operation_requests_pkey ON public.operation_requests USING btree (shg_id, actor_id, operation, request_key)`
- `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)`
- `PRIMARY KEY (shg_id, actor_id, operation, request_key)`

## order_item_deliveries

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| order_id | bigint | NO | `—` |
| order_item_id | bigint | NO | `—` |
| quantity | numeric | NO | `—` |
| dispatched_at | timestamp with time zone | NO | `—` |
| acknowledged_at | timestamp with time zone | YES | `—` |
| dispatched_by | bigint | NO | `—` |
| finished_reservation_id | bigint | YES | `—` |

**Constraints, indexes and triggers**

- `CHECK (((acknowledged_at IS NULL) OR (acknowledged_at >= dispatched_at)))`
- `CHECK ((quantity > (0)::numeric))`
- `CREATE INDEX ix20_deliveries_order ON public.order_item_deliveries USING btree (order_id, order_item_id)`
- `CREATE INDEX ix20_delivery_finished_reservation ON public.order_item_deliveries USING btree (finished_reservation_id)`
- `CREATE TRIGGER yf20_delivery_quantity_guard BEFORE INSERT OR DELETE OR UPDATE ON public.order_item_deliveries FOR EACH ROW EXECUTE FUNCTION yf20_delivery_quantity_guard()`
- `CREATE TRIGGER yf20_finished_dispatch_guard BEFORE INSERT ON public.order_item_deliveries FOR EACH ROW EXECUTE FUNCTION yf20_finished_dispatch_guard()`
- `CREATE UNIQUE INDEX order_item_deliveries_pkey ON public.order_item_deliveries USING btree (id)`
- `FOREIGN KEY (dispatched_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (finished_reservation_id, order_item_id, shg_id) REFERENCES finished_stock_reservations(id, order_item_id, shg_id)`
- `FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES order_items(id, order_id, shg_id)`
- `PRIMARY KEY (id)`

## order_items

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| order_id | bigint | NO | `—` |
| product_version_id | bigint | NO | `—` |
| quantity | numeric | NO | `—` |
| offered_unit_price | numeric | NO | `—` |
| customisation_details | jsonb | NO | `'{}'::jsonb` |
| cost_snapshot | jsonb | YES | `—` |
| price_override_reason | text | YES | `—` |
| is_legacy_line | boolean | NO | `false` |

**Constraints, indexes and triggers**

- `CHECK (((jsonb_typeof(cost_snapshot) = 'object'::text) AND (cost_snapshot ? 'schema_version'::text)))`
- `CHECK ((jsonb_typeof(customisation_details) = 'object'::text))`
- `CHECK ((offered_unit_price >= (0)::numeric))`
- `CHECK ((quantity > (0)::numeric))`
- `CREATE INDEX ix_order_items_order ON public.order_items USING btree (order_id)`
- `CREATE TRIGGER trg_order_items_draft_guard BEFORE INSERT OR UPDATE ON public.order_items FOR EACH ROW EXECUTE FUNCTION yuktiflow_draft_additional_items()`
- `CREATE TRIGGER yf20_supplemental_draft_delete BEFORE DELETE ON public.order_items FOR EACH ROW EXECUTE FUNCTION yf20_guard_order_line_delete()`
- `CREATE UNIQUE INDEX order_items_id_order_id_shg_id_key ON public.order_items USING btree (id, order_id, shg_id)`
- `CREATE UNIQUE INDEX order_items_pkey ON public.order_items USING btree (id)`
- `CREATE UNIQUE INDEX uq20_item_version_scope ON public.order_items USING btree (id, product_version_id, shg_id)`
- `CREATE UNIQUE INDEX uq_order_items_legacy ON public.order_items USING btree (order_id) WHERE is_legacy_line`
- `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, order_id, shg_id)`
- `UNIQUE (id, product_version_id, shg_id)`

## order_quote_revisions

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| shg_id | bigint | NO | `—` |
| order_id | bigint | NO | `—` |
| revision | integer | NO | `—` |
| order_version | integer | NO | `—` |
| snapshot | jsonb | NO | `—` |
| created_by | bigint | NO | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK ((jsonb_typeof(snapshot) = 'object'::text))`
- `CHECK ((order_version > 0))`
- `CHECK ((revision > 0))`
- `CREATE TRIGGER yf20_evidence_immutable BEFORE DELETE OR UPDATE ON public.order_quote_revisions FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE UNIQUE INDEX order_quote_revisions_pkey ON public.order_quote_revisions USING btree (order_id, revision)`
- `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `PRIMARY KEY (order_id, revision)`

## orders

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK (((cost_snapshot IS NULL) OR ((jsonb_typeof(cost_snapshot) = 'object'::text) AND (cost_snapshot ? 'schema_version'::text))))`
- `CHECK (((settled_at IS NULL) OR ((settlement IS NOT NULL) AND (settled_by IS NOT NULL))))`
- `CHECK (((settlement IS NULL) OR ((jsonb_typeof(settlement) = 'object'::text) AND (settlement ? 'schema_version'::text))))`
- `CHECK (((status = ANY (ARRAY['draft'::text, 'checked'::text, 'cancelled'::text])) OR (confirmed_at IS NOT NULL)))`
- `CHECK ((current_version >= 1))`
- `CHECK ((offered_unit_price >= (0)::numeric))`
- `CHECK ((quantity > (0)::numeric))`
- `CHECK ((status = ANY (ARRAY['draft'::text, 'checked'::text, 'confirmed'::text, 'in_production'::text, 'ready'::text, 'delivered'::text, 'closed'::text, 'cancelled'::text])))`
- `CREATE TRIGGER trg_order_guard BEFORE INSERT OR UPDATE ON public.orders FOR EACH ROW EXECUTE FUNCTION trg_order_guard()`
- `CREATE TRIGGER trg_orders_legacy_line AFTER INSERT OR UPDATE OF product_version_id, quantity, offered_unit_price, cost_snapshot, price_override_reason ON public.orders FOR EACH ROW EXECUTE FUNCTION yuktiflow_sync_legacy_line()`
- `CREATE TRIGGER trg_orders_require_legacy BEFORE UPDATE OF status ON public.orders FOR EACH ROW EXECUTE FUNCTION yuktiflow_require_legacy_order()`
- `CREATE TRIGGER trg_orders_upd BEFORE UPDATE ON public.orders FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER yf20_finished_cancellation BEFORE UPDATE OF status ON public.orders FOR EACH ROW EXECUTE FUNCTION yf20_guard_finished_cancellation()`
- `CREATE TRIGGER yf20_guard_order_release BEFORE UPDATE OF status ON public.orders FOR EACH ROW EXECUTE FUNCTION yf20_guard_order_release()`
- `CREATE UNIQUE INDEX orders_id_shg_id_key ON public.orders USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX orders_pkey ON public.orders USING btree (id)`
- `CREATE UNIQUE INDEX orders_shg_id_order_no_key ON public.orders USING btree (shg_id, order_no)`
- `FOREIGN KEY (confirmed_by) REFERENCES users(id)`
- `FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id)`
- `FOREIGN KEY (settled_by) REFERENCES users(id)`
- `FOREIGN KEY (settled_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (shg_id, order_no)`

## payments

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK (((party = 'member'::text) = (member_id IS NOT NULL)))`
- `CHECK (((voided_at IS NULL) = (voided_by IS NULL)))`
- `CHECK ((amount > (0)::numeric))`
- `CHECK ((kind = ANY (ARRAY['advance'::text, 'payment'::text])))`
- `CHECK ((method = ANY (ARRAY['cash'::text, 'bank'::text, 'upi'::text, 'other'::text])))`
- `CHECK ((party = ANY (ARRAY['member'::text, 'customer'::text])))`
- `CREATE TRIGGER trg_payments_upd BEFORE UPDATE ON public.payments FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER yf20_legacy_member_payment BEFORE INSERT OR DELETE OR UPDATE ON public.payments FOR EACH ROW EXECUTE FUNCTION yf20_guard_legacy_member_payment()`
- `CREATE UNIQUE INDEX payments_pkey ON public.payments USING btree (id)`
- `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `FOREIGN KEY (recorded_by) REFERENCES users(id)`
- `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (voided_by) REFERENCES users(id)`
- `FOREIGN KEY (voided_by, shg_id) REFERENCES users(id, shg_id)`
- `PRIMARY KEY (id)`

## payout_eligible_members

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| proposal_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |

**Constraints, indexes and triggers**

- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.payout_eligible_members FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_payout_freeze BEFORE INSERT ON public.payout_eligible_members FOR EACH ROW EXECUTE FUNCTION yf20_guard_payout_snapshot()`
- `CREATE UNIQUE INDEX payout_eligible_members_pkey ON public.payout_eligible_members USING btree (proposal_id, member_id)`
- `CREATE UNIQUE INDEX payout_eligible_members_proposal_id_member_id_shg_id_key ON public.payout_eligible_members USING btree (proposal_id, member_id, shg_id)`
- `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `FOREIGN KEY (proposal_id, shg_id) REFERENCES payout_proposals(id, shg_id)`
- `PRIMARY KEY (proposal_id, member_id)`
- `UNIQUE (proposal_id, member_id, shg_id)`

## payout_items

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| proposal_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| earning_id | bigint | YES | `—` |
| kind | text | NO | `—` |
| amount | numeric | NO | `—` |

**Constraints, indexes and triggers**

- `CHECK (((kind = 'earning'::text) = (earning_id IS NOT NULL)))`
- `CHECK ((amount > (0)::numeric))`
- `CHECK ((kind = ANY (ARRAY['earning'::text, 'advance'::text, 'profit'::text])))`
- `CREATE INDEX ix20_payout_items_proposal ON public.payout_items USING btree (proposal_id)`
- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.payout_items FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_payout_freeze BEFORE INSERT ON public.payout_items FOR EACH ROW EXECUTE FUNCTION yf20_guard_payout_snapshot()`
- `CREATE UNIQUE INDEX payout_items_earning_id_key ON public.payout_items USING btree (earning_id)`
- `CREATE UNIQUE INDEX payout_items_id_shg_id_key ON public.payout_items USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX payout_items_pkey ON public.payout_items USING btree (id)`
- `FOREIGN KEY (earning_id, shg_id, member_id) REFERENCES verified_member_earnings(id, shg_id, member_id)`
- `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `FOREIGN KEY (proposal_id, shg_id) REFERENCES payout_proposals(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (earning_id)`
- `UNIQUE (id, shg_id)`

## payout_proposals

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| policy_version | integer | NO | `—` |
| proposed_by | bigint | NO | `—` |
| proposed_at | timestamp with time zone | NO | `now()` |
| approved_at | timestamp with time zone | YES | `—` |
| resolution_reference | text | YES | `—` |

**Constraints, indexes and triggers**

- `CHECK ((((approved_at IS NULL) AND (resolution_reference IS NULL)) OR ((approved_at IS NOT NULL) AND (resolution_reference IS NOT NULL) AND (btrim(resolution_reference) <> ''::text))))`
- `CREATE TRIGGER aa_yf20_cash_budget BEFORE UPDATE OF approved_at ON public.payout_proposals FOR EACH ROW EXECUTE FUNCTION yf20_cash_budget_guard()`
- `CREATE TRIGGER yf20_payout_approval BEFORE INSERT OR DELETE OR UPDATE ON public.payout_proposals FOR EACH ROW EXECUTE FUNCTION yf20_guard_payout_proposal()`
- `CREATE UNIQUE INDEX payout_proposals_id_shg_id_key ON public.payout_proposals USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX payout_proposals_pkey ON public.payout_proposals USING btree (id)`
- `FOREIGN KEY (proposed_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (shg_id, policy_version) REFERENCES financial_policies(shg_id, version)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`

## payout_transactions

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK (((method <> 'upi'::text) OR ((external_reference IS NOT NULL) AND (btrim(external_reference) <> ''::text))))`
- `CHECK ((amount > (0)::numeric))`
- `CHECK ((btrim(idempotency_key) <> ''::text))`
- `CHECK ((method = ANY (ARRAY['cash'::text, 'upi'::text])))`
- `CHECK ((octet_length(payload_hash) = 32))`
- `CREATE INDEX ix20_payout_transaction_item ON public.payout_transactions USING btree (payout_item_id)`
- `CREATE TRIGGER aa_yf20_cash_budget BEFORE INSERT ON public.payout_transactions FOR EACH ROW EXECUTE FUNCTION yf20_cash_budget_guard()`
- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.payout_transactions FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_payout_balance BEFORE INSERT ON public.payout_transactions FOR EACH ROW EXECUTE FUNCTION yf20_guard_payout_transaction()`
- `CREATE UNIQUE INDEX payout_transactions_id_payout_item_id_shg_id_key ON public.payout_transactions USING btree (id, payout_item_id, shg_id)`
- `CREATE UNIQUE INDEX payout_transactions_pkey ON public.payout_transactions USING btree (id)`
- `CREATE UNIQUE INDEX payout_transactions_reverses_id_key ON public.payout_transactions USING btree (reverses_id)`
- `CREATE UNIQUE INDEX payout_transactions_shg_id_idempotency_key_key ON public.payout_transactions USING btree (shg_id, idempotency_key)`
- `CREATE UNIQUE INDEX uq20_payout_upi_reference ON public.payout_transactions USING btree (shg_id, external_reference) WHERE ((method = 'upi'::text) AND (reverses_id IS NULL))`
- `FOREIGN KEY (payout_item_id, shg_id) REFERENCES payout_items(id, shg_id)`
- `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (reverses_id, payout_item_id, shg_id) REFERENCES payout_transactions(id, payout_item_id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, payout_item_id, shg_id)`
- `UNIQUE (reverses_id)`
- `UNIQUE (shg_id, idempotency_key)`

## payout_votes

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| proposal_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| approves | boolean | NO | `—` |
| recorded_by | bigint | NO | `—` |
| recorded_at | timestamp with time zone | NO | `now()` |
| source | text | NO | `—` |

**Constraints, indexes and triggers**

- `CHECK ((btrim(source) <> ''::text))`
- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.payout_votes FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_payout_freeze BEFORE INSERT ON public.payout_votes FOR EACH ROW EXECUTE FUNCTION yf20_guard_payout_snapshot()`
- `CREATE UNIQUE INDEX payout_votes_pkey ON public.payout_votes USING btree (proposal_id, member_id)`
- `FOREIGN KEY (proposal_id, member_id, shg_id) REFERENCES payout_eligible_members(proposal_id, member_id, shg_id)`
- `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)`
- `PRIMARY KEY (proposal_id, member_id)`

## procurement_lines

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| purchase_id | bigint | NO | `—` |
| material_id | bigint | NO | `—` |
| quantity | numeric | NO | `—` |
| unit_price | numeric | NO | `—` |
| expected_at | timestamp with time zone | YES | `—` |

**Constraints, indexes and triggers**

- `CHECK ((quantity > (0)::numeric))`
- `CHECK ((unit_price >= (0)::numeric))`
- `CREATE UNIQUE INDEX procurement_lines_id_material_id_shg_id_key ON public.procurement_lines USING btree (id, material_id, shg_id)`
- `CREATE UNIQUE INDEX procurement_lines_pkey ON public.procurement_lines USING btree (id)`
- `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)`
- `FOREIGN KEY (purchase_id, shg_id) REFERENCES procurement_orders(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, material_id, shg_id)`

## procurement_orders

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| supplier_id | bigint | NO | `—` |
| reference | text | NO | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| supplier_kind | text | YES | `ALWAYS` |

**Constraints, indexes and triggers**

- `CREATE UNIQUE INDEX procurement_orders_id_shg_id_key ON public.procurement_orders USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX procurement_orders_pkey ON public.procurement_orders USING btree (id)`
- `CREATE UNIQUE INDEX procurement_orders_shg_id_reference_key ON public.procurement_orders USING btree (shg_id, reference)`
- `FOREIGN KEY (supplier_id, shg_id) REFERENCES stakeholders(id, shg_id)`
- `FOREIGN KEY (supplier_id, shg_id, supplier_kind) REFERENCES stakeholders(id, shg_id, kind)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (shg_id, reference)`

## procurement_receipts

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| purchase_line_id | bigint | NO | `—` |
| material_id | bigint | NO | `—` |
| lot_id | bigint | NO | `—` |
| verified_by | bigint | NO | `—` |
| verified_at | timestamp with time zone | NO | `now()` |
| received_quantity | numeric | NO | `—` |

**Constraints, indexes and triggers**

- `CHECK ((received_quantity > (0)::numeric))`
- `CREATE INDEX ix20_receipt_line ON public.procurement_receipts USING btree (purchase_line_id)`
- `CREATE TRIGGER yf20_receipt_immutable BEFORE DELETE OR UPDATE ON public.procurement_receipts FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_receipt_quantity BEFORE INSERT ON public.procurement_receipts FOR EACH ROW EXECUTE FUNCTION yf20_receipt_quantity()`
- `CREATE UNIQUE INDEX procurement_receipts_lot_id_key ON public.procurement_receipts USING btree (lot_id)`
- `CREATE UNIQUE INDEX procurement_receipts_pkey ON public.procurement_receipts USING btree (id)`
- `FOREIGN KEY (lot_id, material_id, shg_id) REFERENCES material_lots(id, material_id, shg_id)`
- `FOREIGN KEY (purchase_line_id, material_id, shg_id) REFERENCES procurement_lines(id, material_id, shg_id)`
- `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (lot_id)`

## product_attribute_sets

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| name | text | NO | `—` |
| definitions | jsonb | NO | `'{}'::jsonb` |
| allowed_combinations | jsonb | NO | `'[]'::jsonb` |

**Constraints, indexes and triggers**

- `CHECK ((btrim(name) <> ''::text))`
- `CHECK ((jsonb_typeof(allowed_combinations) = 'array'::text))`
- `CHECK ((jsonb_typeof(definitions) = 'object'::text))`
- `CREATE UNIQUE INDEX product_attribute_sets_id_shg_id_key ON public.product_attribute_sets USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX product_attribute_sets_pkey ON public.product_attribute_sets USING btree (id)`
- `CREATE UNIQUE INDEX product_attribute_sets_shg_id_name_key ON public.product_attribute_sets USING btree (shg_id, name)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (shg_id, name)`

## product_tasks

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK ((((duration_basis = 'per_unit'::text) AND (hours_per_unit IS NOT NULL) AND (hours_per_unit >= (0)::numeric) AND (hours_per_batch IS NULL) AND (fixed_duration_hours IS NULL)) OR ((duration_basis = 'per_batch'::text) AND (hours_per_batch IS NOT NULL) AND (hours_per_batch >= (0)::numeric) AND (hours_per_unit IS NULL) AND (fixed_duration_hours IS NULL)) OR ((duration_basis = 'fixed'::text) AND (fixed_duration_hours IS NOT NULL) AND (fixed_duration_hours >= (0)::numeric) AND (hours_per_unit IS NULL) AND (hours_per_batch IS NULL))))`
- `CHECK (((default_pay_method IS NULL) OR (default_pay_method = 'agreed'::text) OR ((default_pay_method = ANY (ARRAY['unit'::text, 'hour'::text])) AND (default_pay_rate IS NOT NULL)) OR ((default_pay_method = 'task'::text) AND (default_fixed_amount IS NOT NULL))))`
- `CHECK (((kind = 'active'::text) OR ((duration_basis = 'fixed'::text) AND (default_pay_method IS NULL) AND (required_skill IS NULL))))`
- `CHECK ((default_fixed_amount >= (0)::numeric))`
- `CHECK ((default_pay_method = ANY (ARRAY['unit'::text, 'hour'::text, 'task'::text, 'agreed'::text])))`
- `CHECK ((default_pay_rate >= (0)::numeric))`
- `CHECK ((duration_basis = ANY (ARRAY['per_unit'::text, 'per_batch'::text, 'fixed'::text])))`
- `CHECK ((kind = ANY (ARRAY['active'::text, 'passive'::text])))`
- `CHECK ((min_lag_hours >= (0)::numeric))`
- `CHECK ((predecessor_id IS DISTINCT FROM id))`
- `CHECK ((seq > 0))`
- `CHECK ((setup_hours >= (0)::numeric))`
- `CREATE TRIGGER trg_product_tasks_upd BEFORE UPDATE ON public.product_tasks FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER trg_task_guard BEFORE INSERT OR DELETE OR UPDATE ON public.product_tasks FOR EACH ROW EXECUTE FUNCTION trg_children_guard()`
- `CREATE TRIGGER trg_task_seq BEFORE INSERT OR UPDATE ON public.product_tasks FOR EACH ROW EXECUTE FUNCTION trg_task_seq()`
- `CREATE UNIQUE INDEX product_tasks_id_product_version_id_key ON public.product_tasks USING btree (id, product_version_id)`
- `CREATE UNIQUE INDEX product_tasks_pkey ON public.product_tasks USING btree (id)`
- `CREATE UNIQUE INDEX product_tasks_product_version_id_seq_key ON public.product_tasks USING btree (product_version_id, seq)`
- `CREATE UNIQUE INDEX uq_one_final_task ON public.product_tasks USING btree (product_version_id) WHERE is_final`
- `FOREIGN KEY (predecessor_id, product_version_id) REFERENCES product_tasks(id, product_version_id)`
- `FOREIGN KEY (product_version_id) REFERENCES product_versions(id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, product_version_id)`
- `UNIQUE (product_version_id, seq)`

## product_variants

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK ((btrim(sku) <> ''::text))`
- `CHECK ((btrim(variant_name) <> ''::text))`
- `CHECK ((jsonb_typeof(attributes) = 'object'::text))`
- `CREATE TRIGGER trg_product_variants_upd BEFORE UPDATE ON public.product_variants FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE UNIQUE INDEX product_variants_id_product_id_shg_id_key ON public.product_variants USING btree (id, product_id, shg_id)`
- `CREATE UNIQUE INDEX product_variants_pkey ON public.product_variants USING btree (id)`
- `CREATE UNIQUE INDEX uq_variant_default ON public.product_variants USING btree (product_id) WHERE is_default`
- `CREATE UNIQUE INDEX uq_variant_sku ON public.product_variants USING btree (shg_id, lower(btrim(sku)))`
- `FOREIGN KEY (attribute_set_id, shg_id) REFERENCES product_attribute_sets(id, shg_id)`
- `FOREIGN KEY (product_id, shg_id) REFERENCES products(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, product_id, shg_id)`

## product_versions

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK (((pricing_method = 'markup'::text) OR (target_margin < (1)::numeric)))`
- `CHECK (((status = 'draft'::text) OR (published_at IS NOT NULL)))`
- `CHECK ((batch_size > (0)::numeric))`
- `CHECK ((overhead_per_order >= (0)::numeric))`
- `CHECK ((overhead_per_unit >= (0)::numeric))`
- `CHECK ((packaging_per_unit >= (0)::numeric))`
- `CHECK ((pricing_method = ANY (ARRAY['margin'::text, 'markup'::text])))`
- `CHECK ((status = ANY (ARRAY['draft'::text, 'published'::text])))`
- `CHECK ((target_margin >= (0)::numeric))`
- `CHECK ((version_no >= 1))`
- `CREATE TRIGGER trg_product_versions_upd BEFORE UPDATE ON public.product_versions FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER trg_pv_default_variant BEFORE INSERT ON public.product_versions FOR EACH ROW EXECUTE FUNCTION yuktiflow_assign_default_variant()`
- `CREATE TRIGGER trg_pv_guard BEFORE DELETE OR UPDATE ON public.product_versions FOR EACH ROW EXECUTE FUNCTION trg_pv_guard()`
- `CREATE UNIQUE INDEX product_versions_id_shg_id_key ON public.product_versions USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX product_versions_pkey ON public.product_versions USING btree (id)`
- `CREATE UNIQUE INDEX uq_pv_variant_version ON public.product_versions USING btree (variant_id, version_no)`
- `FOREIGN KEY (product_id, shg_id) REFERENCES products(id, shg_id)`
- `FOREIGN KEY (published_by) REFERENCES users(id)`
- `FOREIGN KEY (published_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (variant_id, product_id, shg_id) REFERENCES product_variants(id, product_id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (variant_id, version_no)`

## production_batches

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| order_item_id | bigint | NO | `—` |
| product_version_id | bigint | NO | `—` |
| reference | text | NO | `—` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CREATE UNIQUE INDEX production_batches_id_order_item_id_product_version_id_shg__key ON public.production_batches USING btree (id, order_item_id, product_version_id, shg_id)`
- `CREATE UNIQUE INDEX production_batches_pkey ON public.production_batches USING btree (id)`
- `CREATE UNIQUE INDEX production_batches_shg_id_reference_key ON public.production_batches USING btree (shg_id, reference)`
- `FOREIGN KEY (order_item_id, product_version_id, shg_id) REFERENCES order_items(id, product_version_id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, order_item_id, product_version_id, shg_id)`
- `UNIQUE (shg_id, reference)`

## production_collections

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| report_id | bigint | NO | `—` |
| batch_id | bigint | NO | `—` |
| quantity | numeric | NO | `—` |
| collected_by | bigint | NO | `—` |
| collected_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK ((quantity > (0)::numeric))`
- `CREATE INDEX ix20_collection_report ON public.production_collections USING btree (report_id)`
- `CREATE TRIGGER yf20_collection_limit BEFORE INSERT ON public.production_collections FOR EACH ROW EXECUTE FUNCTION yf20_check_production_evidence()`
- `CREATE TRIGGER yf20_evidence_immutable BEFORE DELETE OR UPDATE ON public.production_collections FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE UNIQUE INDEX production_collections_id_batch_id_shg_id_key ON public.production_collections USING btree (id, batch_id, shg_id)`
- `CREATE UNIQUE INDEX production_collections_pkey ON public.production_collections USING btree (id)`
- `FOREIGN KEY (collected_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (report_id, batch_id, shg_id) REFERENCES production_reports(id, batch_id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, batch_id, shg_id)`

## production_events

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK ((((voided_at IS NULL) AND (voided_by IS NULL) AND (void_reason IS NULL)) OR ((voided_at IS NOT NULL) AND (voided_by IS NOT NULL) AND (length(btrim(void_reason)) > 0))))`
- `CHECK ((accepted_qty >= (0)::numeric))`
- `CHECK ((hours_worked >= (0)::numeric))`
- `CHECK ((rejected_qty >= (0)::numeric))`
- `CHECK ((reported_qty = ((accepted_qty + rejected_qty) + rework_qty)))`
- `CHECK ((reported_qty >= (0)::numeric))`
- `CHECK ((rework_qty >= (0)::numeric))`
- `CREATE INDEX ix20_production_events_scope ON public.production_events USING btree (shg_id, allocation_id)`
- `CREATE INDEX ix_pe_alloc ON public.production_events USING btree (allocation_id)`
- `CREATE INDEX ix_pe_parent ON public.production_events USING btree (rework_of_id)`
- `CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.production_events FOR EACH ROW EXECUTE FUNCTION yf20_inherit_tenant('allocation_id', 'work_allocations')`
- `CREATE TRIGGER ab_yf20_no_mixed_evidence BEFORE INSERT ON public.production_events FOR EACH ROW EXECUTE FUNCTION yf20_prevent_mixed_evidence()`
- `CREATE TRIGGER trg_pe_guard BEFORE INSERT OR DELETE OR UPDATE ON public.production_events FOR EACH ROW EXECUTE FUNCTION trg_pe_guard()`
- `CREATE UNIQUE INDEX production_events_pkey ON public.production_events USING btree (id)`
- `CREATE UNIQUE INDEX uq20_production_events_tenant ON public.production_events USING btree (id, shg_id)`
- `FOREIGN KEY (allocation_id) REFERENCES work_allocations(id)`
- `FOREIGN KEY (allocation_id, shg_id) REFERENCES work_allocations(id, shg_id)`
- `FOREIGN KEY (recorded_by) REFERENCES users(id)`
- `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (rework_of_id) REFERENCES production_events(id)`
- `FOREIGN KEY (rework_of_id, shg_id) REFERENCES production_events(id, shg_id)`
- `FOREIGN KEY (voided_by) REFERENCES users(id)`
- `FOREIGN KEY (voided_by, shg_id) REFERENCES users(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`

## production_inspections

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK ((((accepted + rejected) + rework) > (0)::numeric))`
- `CHECK ((accepted >= (0)::numeric))`
- `CHECK ((reinspection_of_id IS DISTINCT FROM id))`
- `CHECK ((rejected >= (0)::numeric))`
- `CHECK ((rework >= (0)::numeric))`
- `CREATE INDEX ix20_inspection_collection ON public.production_inspections USING btree (collection_id)`
- `CREATE INDEX ix20_inspection_parent ON public.production_inspections USING btree (reinspection_of_id)`
- `CREATE TRIGGER yf20_evidence_immutable BEFORE DELETE OR UPDATE ON public.production_inspections FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_inspection_limit BEFORE INSERT ON public.production_inspections FOR EACH ROW EXECUTE FUNCTION yf20_check_production_evidence()`
- `CREATE UNIQUE INDEX production_inspections_id_batch_id_shg_id_key ON public.production_inspections USING btree (id, batch_id, shg_id)`
- `CREATE UNIQUE INDEX production_inspections_pkey ON public.production_inspections USING btree (id)`
- `CREATE UNIQUE INDEX uq20_inspection_tenant ON public.production_inspections USING btree (id, shg_id)`
- `FOREIGN KEY (collection_id, batch_id, shg_id) REFERENCES production_collections(id, batch_id, shg_id)`
- `FOREIGN KEY (inspected_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (reinspection_of_id, batch_id, shg_id) REFERENCES production_inspections(id, batch_id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, batch_id, shg_id)`
- `UNIQUE (id, shg_id)`

## production_reports

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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
| business_event_key | text | NO | `—` |
| report_mode | text | NO | `'incremental'::text` |

**Constraints, indexes and triggers**

- `CHECK ((btrim(business_event_key) <> ''::text))`
- `CHECK ((btrim(idempotency_key) <> ''::text))`
- `CHECK ((octet_length(payload_hash) = 32))`
- `CHECK ((quantity > (0)::numeric))`
- `CHECK ((report_mode = ANY (ARRAY['incremental'::text, 'complete'::text])))`
- `CREATE INDEX ix20_reports_alloc ON public.production_reports USING btree (allocation_id)`
- `CREATE TRIGGER yf20_evidence_immutable BEFORE DELETE OR UPDATE ON public.production_reports FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE TRIGGER yf20_report_quantity BEFORE INSERT ON public.production_reports FOR EACH ROW EXECUTE FUNCTION yf20_guard_report_quantity()`
- `CREATE UNIQUE INDEX production_reports_id_batch_id_shg_id_key ON public.production_reports USING btree (id, batch_id, shg_id)`
- `CREATE UNIQUE INDEX production_reports_id_shg_id_key ON public.production_reports USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX production_reports_pkey ON public.production_reports USING btree (id)`
- `CREATE UNIQUE INDEX production_reports_shg_id_idempotency_key_key ON public.production_reports USING btree (shg_id, idempotency_key)`
- `CREATE UNIQUE INDEX uq20_report_business_event ON public.production_reports USING btree (shg_id, business_event_key)`
- `FOREIGN KEY (allocation_id, order_item_id, shg_id) REFERENCES work_allocations(id, order_item_id, shg_id)`
- `FOREIGN KEY (batch_id, order_item_id, product_version_id, shg_id) REFERENCES production_batches(id, order_item_id, product_version_id, shg_id)`
- `FOREIGN KEY (reported_by, shg_id) REFERENCES users(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, batch_id, shg_id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (shg_id, business_event_key)`
- `UNIQUE (shg_id, idempotency_key)`

## products

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| name | text | NO | `—` |
| category | text | YES | `—` |
| description | text | YES | `—` |
| archived_at | timestamp with time zone | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CREATE TRIGGER trg_products_default_variant AFTER INSERT ON public.products FOR EACH ROW EXECUTE FUNCTION yuktiflow_create_default_variant()`
- `CREATE TRIGGER trg_products_upd BEFORE UPDATE ON public.products FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE UNIQUE INDEX products_id_shg_id_key ON public.products USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX products_pkey ON public.products USING btree (id)`
- `CREATE UNIQUE INDEX uq_products_name ON public.products USING btree (shg_id, lower(name))`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`

## quality_checks

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| product_version_id | bigint | NO | `—` |
| name | text | NO | `—` |
| rule_text | text | NO | `—` |
| rework_task_id | bigint | YES | `—` |
| created_at | timestamp with time zone | NO | `now()` |
| updated_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CREATE TRIGGER trg_qc_guard BEFORE INSERT OR DELETE OR UPDATE ON public.quality_checks FOR EACH ROW EXECUTE FUNCTION trg_children_guard()`
- `CREATE TRIGGER trg_quality_checks_upd BEFORE UPDATE ON public.quality_checks FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE UNIQUE INDEX quality_checks_pkey ON public.quality_checks USING btree (id)`
- `CREATE UNIQUE INDEX quality_checks_product_version_id_name_key ON public.quality_checks USING btree (product_version_id, name)`
- `FOREIGN KEY (product_version_id) REFERENCES product_versions(id)`
- `FOREIGN KEY (rework_task_id, product_version_id) REFERENCES product_tasks(id, product_version_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (product_version_id, name)`

## recovery_candidates

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK (((NOT is_approved) OR (feasibility <> 'infeasible'::text)))`
- `CHECK (((jsonb_typeof(scenario_inputs) = 'object'::text) AND (scenario_inputs ? 'schema_version'::text) AND (assumptions ? 'schema_version'::text)))`
- `CHECK ((feasibility = ANY (ARRAY['feasible'::text, 'conditional'::text, 'infeasible'::text])))`
- `CHECK ((max_on_time_qty >= (0)::numeric))`
- `CREATE INDEX ix20_recovery_candidates_scope ON public.recovery_candidates USING btree (shg_id, plan_id)`
- `CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.recovery_candidates FOR EACH ROW EXECUTE FUNCTION yf20_inherit_tenant('plan_id', 'recovery_plans')`
- `CREATE TRIGGER trg_recovery_candidates_upd BEFORE UPDATE ON public.recovery_candidates FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE UNIQUE INDEX recovery_candidates_pkey ON public.recovery_candidates USING btree (id)`
- `CREATE UNIQUE INDEX recovery_candidates_plan_id_label_key ON public.recovery_candidates USING btree (plan_id, label)`
- `CREATE UNIQUE INDEX uq20_recovery_candidates_tenant ON public.recovery_candidates USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX uq_one_approved_candidate ON public.recovery_candidates USING btree (plan_id) WHERE is_approved`
- `FOREIGN KEY (plan_id) REFERENCES recovery_plans(id)`
- `FOREIGN KEY (plan_id, shg_id) REFERENCES recovery_plans(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (plan_id, label)`

## recovery_plans

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK (((status <> 'approved'::text) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL) AND (idempotency_key IS NOT NULL))))`
- `CHECK ((status = ANY (ARRAY['open'::text, 'approved'::text, 'stale'::text, 'rejected'::text])))`
- `CREATE INDEX ix20_recovery_plans_scope ON public.recovery_plans USING btree (shg_id, order_id)`
- `CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.recovery_plans FOR EACH ROW EXECUTE FUNCTION yf20_inherit_tenant('order_id', 'orders')`
- `CREATE TRIGGER trg_recovery_plans_upd BEFORE UPDATE ON public.recovery_plans FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER yf20_recovery_cutover BEFORE INSERT OR UPDATE ON public.recovery_plans FOR EACH ROW EXECUTE FUNCTION yf20_guard_recovery_cutover()`
- `CREATE UNIQUE INDEX recovery_plans_id_order_id_key ON public.recovery_plans USING btree (id, order_id)`
- `CREATE UNIQUE INDEX recovery_plans_idempotency_key_key ON public.recovery_plans USING btree (idempotency_key)`
- `CREATE UNIQUE INDEX recovery_plans_pkey ON public.recovery_plans USING btree (id)`
- `CREATE UNIQUE INDEX uq20_recovery_plans_tenant ON public.recovery_plans USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX uq_one_approved_plan ON public.recovery_plans USING btree (order_id, source_order_version) WHERE (status = 'approved'::text)`
- `FOREIGN KEY (approved_by) REFERENCES users(id)`
- `FOREIGN KEY (approved_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (created_by) REFERENCES users(id)`
- `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (disruption_id, order_id) REFERENCES disruption_events(id, order_id)`
- `FOREIGN KEY (disruption_id, shg_id) REFERENCES disruption_events(id, shg_id)`
- `FOREIGN KEY (order_id) REFERENCES orders(id)`
- `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, order_id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (idempotency_key)`

## recovery_resource_snapshots

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| plan_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| resource_type | text | NO | `—` |
| resource_key | text | NO | `—` |
| state_hash | bytea | NO | `—` |

**Constraints, indexes and triggers**

- `CHECK ((btrim(resource_key) <> ''::text))`
- `CHECK ((btrim(resource_type) <> ''::text))`
- `CHECK ((octet_length(state_hash) = 32))`
- `CREATE TRIGGER yf20_resource_history BEFORE DELETE OR UPDATE ON public.recovery_resource_snapshots FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE UNIQUE INDEX recovery_resource_snapshots_pkey ON public.recovery_resource_snapshots USING btree (plan_id, resource_type, resource_key)`
- `FOREIGN KEY (plan_id, shg_id) REFERENCES recovery_plans(id, shg_id)`
- `PRIMARY KEY (plan_id, resource_type, resource_key)`

## shg_role_assignments

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| shg_id | bigint | NO | `—` |
| user_id | bigint | NO | `—` |
| role | text | NO | `—` |
| granted_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK ((btrim(role) <> ''::text))`
- `CREATE UNIQUE INDEX shg_role_assignments_pkey ON public.shg_role_assignments USING btree (shg_id, user_id, role)`
- `FOREIGN KEY (user_id, shg_id) REFERENCES users(id, shg_id)`
- `PRIMARY KEY (shg_id, user_id, role)`

## shg_settings_revisions

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| shg_id | bigint | NO | `—` |
| revision | integer | NO | `—` |
| snapshot | jsonb | NO | `—` |
| actor_id | bigint | YES | `—` |
| recorded_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK ((jsonb_typeof(snapshot) = 'object'::text))`
- `CHECK ((revision > 0))`
- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.shg_settings_revisions FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE UNIQUE INDEX shg_settings_revisions_pkey ON public.shg_settings_revisions USING btree (shg_id, revision)`
- `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (shg_id, revision)`

## shgs

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK (((jsonb_typeof(settings) = 'object'::text) AND (settings ? 'schema_version'::text)))`
- `CHECK (((working_hours_per_day > (0)::numeric) AND (working_hours_per_day <= (24)::numeric)))`
- `CHECK ((settings_revision > 0))`
- `CREATE TRIGGER trg_shgs_upd BEFORE UPDATE ON public.shgs FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER yf20_settings_record AFTER INSERT OR UPDATE ON public.shgs FOR EACH ROW EXECUTE FUNCTION yf20_settings_record()`
- `CREATE TRIGGER yf20_settings_version BEFORE INSERT OR UPDATE ON public.shgs FOR EACH ROW EXECUTE FUNCTION yf20_settings_version()`
- `CREATE UNIQUE INDEX shgs_pkey ON public.shgs USING btree (id)`
- `PRIMARY KEY (id)`

## stakeholders

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| kind | text | NO | `—` |
| name | text | NO | `—` |
| archived_at | timestamp with time zone | YES | `—` |

**Constraints, indexes and triggers**

- `CHECK ((btrim(name) <> ''::text))`
- `CHECK ((kind = ANY (ARRAY['buyer'::text, 'supplier'::text, 'support'::text])))`
- `CREATE INDEX ix20_stakeholder_scope ON public.stakeholders USING btree (shg_id, kind, name)`
- `CREATE UNIQUE INDEX stakeholders_id_shg_id_key ON public.stakeholders USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX stakeholders_pkey ON public.stakeholders USING btree (id)`
- `CREATE UNIQUE INDEX uq20_stakeholder_kind ON public.stakeholders USING btree (id, shg_id, kind)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (id, shg_id, kind)`

## stock_locations

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| name | text | NO | `—` |
| kind | text | NO | `—` |
| member_id | bigint | YES | `—` |

**Constraints, indexes and triggers**

- `CHECK (((kind = 'member_home'::text) = (member_id IS NOT NULL)))`
- `CHECK ((btrim(name) <> ''::text))`
- `CHECK ((kind = ANY (ARRAY['facility'::text, 'member_home'::text, 'other'::text])))`
- `CREATE UNIQUE INDEX stock_locations_id_shg_id_key ON public.stock_locations USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX stock_locations_pkey ON public.stock_locations USING btree (id)`
- `CREATE UNIQUE INDEX stock_locations_shg_id_name_key ON public.stock_locations USING btree (shg_id, name)`
- `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`
- `UNIQUE (shg_id, name)`

## supplier_material_quotes

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| supplier_id | bigint | NO | `—` |
| material_id | bigint | NO | `—` |
| quoted_at | timestamp with time zone | NO | `now()` |
| lead_minutes | integer | YES | `—` |
| unit_price | numeric | NO | `—` |
| minimum_quantity | numeric | YES | `—` |
| pack_quantity | numeric | YES | `—` |
| supplier_kind | text | YES | `ALWAYS` |

**Constraints, indexes and triggers**

- `CHECK ((lead_minutes >= 0))`
- `CHECK ((minimum_quantity > (0)::numeric))`
- `CHECK ((pack_quantity > (0)::numeric))`
- `CHECK ((unit_price >= (0)::numeric))`
- `CREATE INDEX ix20_quote_material ON public.supplier_material_quotes USING btree (shg_id, material_id, quoted_at)`
- `CREATE UNIQUE INDEX supplier_material_quotes_pkey ON public.supplier_material_quotes USING btree (id)`
- `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)`
- `FOREIGN KEY (supplier_id, shg_id) REFERENCES stakeholders(id, shg_id)`
- `FOREIGN KEY (supplier_id, shg_id, supplier_kind) REFERENCES stakeholders(id, shg_id, kind)`
- `PRIMARY KEY (id)`

## users

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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

**Constraints, indexes and triggers**

- `CHECK ((role = ANY (ARRAY['coordinator'::text, 'viewer'::text])))`
- `CREATE TRIGGER trg_users_upd BEFORE UPDATE ON public.users FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE UNIQUE INDEX uq_users_email ON public.users USING btree (lower(email))`
- `CREATE UNIQUE INDEX users_id_shg_id_key ON public.users USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX users_pkey ON public.users USING btree (id)`
- `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id)`

## verified_member_earnings

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| shg_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| allocation_id | bigint | NO | `—` |
| evidence_inspection_id | bigint | NO | `—` |
| compensation_snapshot | jsonb | NO | `—` |
| amount | numeric | NO | `—` |
| verified_at | timestamp with time zone | NO | `now()` |
| verified_by | bigint | NO | `—` |
| idempotency_key | text | NO | `—` |

**Constraints, indexes and triggers**

- `CHECK ((amount > (0)::numeric))`
- `CHECK ((btrim(idempotency_key) <> ''::text))`
- `CHECK ((jsonb_typeof(compensation_snapshot) = 'object'::text))`
- `CREATE INDEX ix20_earnings_member ON public.verified_member_earnings USING btree (shg_id, member_id, verified_at)`
- `CREATE TRIGGER yf20_earning_evidence BEFORE INSERT ON public.verified_member_earnings FOR EACH ROW EXECUTE FUNCTION yf20_guard_earning_evidence()`
- `CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.verified_member_earnings FOR EACH ROW EXECUTE FUNCTION trg_audit_append_only()`
- `CREATE UNIQUE INDEX uq20_earning_inspection ON public.verified_member_earnings USING btree (allocation_id, evidence_inspection_id) WHERE (evidence_inspection_id IS NOT NULL)`
- `CREATE UNIQUE INDEX verified_member_earnings_id_shg_id_member_id_key ON public.verified_member_earnings USING btree (id, shg_id, member_id)`
- `CREATE UNIQUE INDEX verified_member_earnings_pkey ON public.verified_member_earnings USING btree (id)`
- `CREATE UNIQUE INDEX verified_member_earnings_shg_id_idempotency_key_key ON public.verified_member_earnings USING btree (shg_id, idempotency_key)`
- `FOREIGN KEY (allocation_id, member_id, shg_id) REFERENCES work_allocations(id, member_id, shg_id)`
- `FOREIGN KEY (evidence_inspection_id, shg_id) REFERENCES production_inspections(id, shg_id)`
- `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, shg_id, member_id)`
- `UNIQUE (shg_id, idempotency_key)`

## work_allocations

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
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
| product_version_id | bigint | NO | `—` |

**Constraints, indexes and triggers**

- `CHECK ((((pay_method = ANY (ARRAY['unit'::text, 'hour'::text])) AND (pay_rate IS NOT NULL) AND (fixed_amount IS NULL)) OR ((pay_method = ANY (ARRAY['task'::text, 'agreed'::text])) AND (fixed_amount IS NOT NULL) AND (pay_rate IS NULL))))`
- `CHECK (((ends_at > starts_at) AND (assigned_hours <= (EXTRACT(epoch FROM (ends_at - starts_at)) / 3600.0))))`
- `CHECK ((assigned_hours > (0)::numeric))`
- `CHECK ((assigned_qty >= (0)::numeric))`
- `CHECK ((fixed_amount >= (0)::numeric))`
- `CHECK ((pay_method = ANY (ARRAY['unit'::text, 'hour'::text, 'task'::text, 'agreed'::text])))`
- `CHECK ((pay_rate >= (0)::numeric))`
- `CHECK ((status = ANY (ARRAY['planned'::text, 'active'::text, 'completed'::text, 'cancelled'::text])))`
- `CREATE INDEX ex_wa_no_overlap ON public.work_allocations USING gist (member_id, tstzrange(starts_at, ends_at, '[)'::text)) WHERE (status <> 'cancelled'::text)`
- `CREATE INDEX ix_allocation_order_item ON public.work_allocations USING btree (order_item_id)`
- `CREATE INDEX ix_wa_avail ON public.work_allocations USING btree (availability_id)`
- `CREATE INDEX ix_wa_order ON public.work_allocations USING btree (order_id)`
- `CREATE TRIGGER aa_yf20_agreed_compensation BEFORE DELETE OR UPDATE ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION yf20_guard_agreed_compensation()`
- `CREATE TRIGGER trg_alloc_checks BEFORE INSERT OR UPDATE ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION trg_alloc_checks()`
- `CREATE TRIGGER trg_wa_legacy_item BEFORE INSERT OR UPDATE OF order_item_id, order_id ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION yuktiflow_assign_legacy_item()`
- `CREATE TRIGGER trg_work_allocations_upd BEFORE UPDATE ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION set_updated_at()`
- `CREATE TRIGGER yf20_guard_order_release BEFORE INSERT ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION yf20_guard_order_release()`
- `CREATE UNIQUE INDEX uq20_allocation_item_scope ON public.work_allocations USING btree (id, order_item_id, shg_id)`
- `CREATE UNIQUE INDEX uq20_allocation_member ON public.work_allocations USING btree (id, member_id, shg_id)`
- `CREATE UNIQUE INDEX uq20_work_allocations_tenant ON public.work_allocations USING btree (id, shg_id)`
- `CREATE UNIQUE INDEX work_allocations_pkey ON public.work_allocations USING btree (id)`
- `EXCLUDE USING gist (member_id WITH =, tstzrange(starts_at, ends_at, '[)'::text) WITH &&) WHERE ((status <> 'cancelled'::text))`
- `FOREIGN KEY (availability_id, member_id) REFERENCES member_availability(id, member_id)`
- `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES order_items(id, order_id, shg_id)`
- `FOREIGN KEY (order_item_id, product_version_id, shg_id) REFERENCES order_items(id, product_version_id, shg_id)`
- `FOREIGN KEY (task_id) REFERENCES product_tasks(id)`
- `FOREIGN KEY (task_id, product_version_id) REFERENCES product_tasks(id, product_version_id)`
- `PRIMARY KEY (id)`
- `UNIQUE (id, member_id, shg_id)`
- `UNIQUE (id, order_item_id, shg_id)`
- `UNIQUE (id, shg_id)`

## worker_daily_participation

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| worker_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| work_date | date | NO | `—` |
| state | text | NO | `—` |
| confirmed_minutes | integer | YES | `—` |
| recorded_by | bigint | NO | `—` |
| recorded_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CHECK ((((state = 'join'::text) AND (confirmed_minutes IS NOT NULL) AND ((confirmed_minutes >= 1) AND (confirmed_minutes <= 1440))) OR ((state <> 'join'::text) AND (confirmed_minutes IS NULL))))`
- `CHECK ((state = ANY (ARRAY['join'::text, 'not_join'::text, 'pending'::text])))`
- `CREATE INDEX ix20_daily_shg_date ON public.worker_daily_participation USING btree (shg_id, work_date, state)`
- `CREATE UNIQUE INDEX uq20_worker_daily_join ON public.worker_daily_participation USING btree (worker_id, work_date) WHERE (state = 'join'::text)`
- `CREATE UNIQUE INDEX worker_daily_participation_pkey ON public.worker_daily_participation USING btree (worker_id, shg_id, work_date)`
- `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (worker_id, shg_id, member_id) REFERENCES worker_memberships(worker_id, shg_id, member_id)`
- `PRIMARY KEY (worker_id, shg_id, work_date)`

## worker_memberships

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| worker_id | bigint | NO | `—` |
| shg_id | bigint | NO | `—` |
| member_id | bigint | NO | `—` |
| verified_by | bigint | NO | `—` |
| verified_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CREATE UNIQUE INDEX worker_memberships_member_id_key ON public.worker_memberships USING btree (member_id)`
- `CREATE UNIQUE INDEX worker_memberships_pkey ON public.worker_memberships USING btree (worker_id, shg_id)`
- `CREATE UNIQUE INDEX worker_memberships_worker_id_shg_id_member_id_key ON public.worker_memberships USING btree (worker_id, shg_id, member_id)`
- `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)`
- `FOREIGN KEY (worker_id) REFERENCES workers(id)`
- `PRIMARY KEY (worker_id, shg_id)`
- `UNIQUE (member_id)`
- `UNIQUE (worker_id, shg_id, member_id)`

## workers

| Column | SQL type | Nullable | Default / generation |
| --- | --- | --- | --- |
| id | bigint | NO | `identity` |
| created_at | timestamp with time zone | NO | `now()` |

**Constraints, indexes and triggers**

- `CREATE UNIQUE INDEX workers_pkey ON public.workers USING btree (id)`
- `PRIMARY KEY (id)`

