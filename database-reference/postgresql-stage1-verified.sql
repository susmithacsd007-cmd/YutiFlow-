--
-- PostgreSQL database dump
--

\restrict aFLLHB9DVUzolqcTrWZW3qFdJL7qbg8UiT5l49WdydTNVhouKigdacpuuNj35EP

-- Dumped from database version 16.16
-- Dumped by pg_dump version 16.16

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: btree_gist; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public;


--
-- Name: EXTENSION btree_gist; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION btree_gist IS 'support for indexing common datatypes in GiST';


--
-- Name: approve_recovery_plan(bigint, bigint, bigint, text, text, boolean); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: log_audit(bigint, bigint, bigint, text, text, bigint, integer, text, jsonb, jsonb); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.log_audit(p_shg bigint, p_order bigint, p_actor bigint, p_action text, p_type text, p_id bigint, p_ver integer, p_reason text, p_old jsonb, p_new jsonb) RETURNS void
    LANGUAGE sql
    AS $$
  INSERT INTO audit_events(shg_id, order_id, actor_id, action, entity_type, entity_id, resulting_order_version, reason, old_values, new_values)
  VALUES (p_shg, p_order, p_actor, p_action, p_type, p_id, p_ver, p_reason, p_old, p_new) $$;


--
-- Name: material_demand_at(bigint, timestamp with time zone, boolean); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.material_demand_at(p_material bigint, p_t timestamp with time zone, p_firm_only boolean) RETURNS numeric
    LANGUAGE sql STABLE
    AS $$
  SELECT COALESCE(SUM(remaining),0) FROM v_reservation_balance
   WHERE material_id = p_material AND status = 'active' AND needed_from <= p_t AND (NOT p_firm_only OR NOT is_conditional) $$;


--
-- Name: material_supply_at(bigint, timestamp with time zone, boolean); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.material_supply_at(p_material bigint, p_t timestamp with time zone, p_incl_expected boolean) RETURNS numeric
    LANGUAGE sql STABLE
    AS $$
  SELECT COALESCE(SUM(CASE WHEN l.status = 'verified' THEN b.balance WHEN l.status = 'expected' AND p_incl_expected THEN l.qty_expected ELSE 0 END),0)
    FROM material_lots l JOIN v_lot_balance b ON b.id = l.id
   WHERE l.material_id = p_material AND l.available_at <= p_t AND l.status IN ('verified','expected') $$;


--
-- Name: reopen_settlement(bigint, text, bigint); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: reserve_material(bigint, bigint, numeric, timestamp with time zone, timestamp with time zone, boolean, bigint); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: set_updated_at(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.set_updated_at() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;


--
-- Name: settle_order(bigint, jsonb, bigint); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: trg_alloc_checks(); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: trg_audit_append_only(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.trg_audit_append_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN RAISE EXCEPTION 'audit_events is append-only'; END $$;


--
-- Name: trg_children_guard(); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: trg_material_unit(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.trg_material_unit() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NEW.stock_unit <> OLD.stock_unit AND (EXISTS (SELECT 1 FROM bom_items WHERE material_id = OLD.id) OR EXISTS (SELECT 1 FROM material_lots WHERE material_id = OLD.id)) THEN
    RAISE EXCEPTION 'stock_unit is immutable once the material is used'; END IF;
  RETURN NEW;
END $$;


--
-- Name: trg_mv_guard(); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: trg_order_guard(); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: trg_pe_guard(); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: trg_pv_guard(); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: trg_res_guard(); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: trg_task_seq(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.trg_task_seq() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NEW.predecessor_id IS NOT NULL AND (SELECT seq FROM product_tasks WHERE id = NEW.predecessor_id) >= NEW.seq THEN
    RAISE EXCEPTION 'predecessor must have a lower seq (prevents cycles)'; END IF;
  RETURN NEW;
END $$;


--
-- Name: yuktiflow_assign_default_variant(); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: yuktiflow_assign_legacy_item(); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: yuktiflow_create_default_variant(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yuktiflow_create_default_variant() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  INSERT INTO product_variants (shg_id, product_id, variant_name, is_default)
  VALUES (NEW.shg_id, NEW.id, 'Default', true);
  RETURN NEW;
END $$;


--
-- Name: yuktiflow_disruption_shg(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yuktiflow_disruption_shg() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NEW.shg_id IS NULL THEN
    SELECT shg_id INTO NEW.shg_id FROM orders WHERE id=NEW.order_id;
  END IF;
  RETURN NEW;
END $$;


--
-- Name: yuktiflow_draft_additional_items(); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: yuktiflow_lot_shg(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yuktiflow_lot_shg() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NEW.shg_id IS NULL THEN
    SELECT shg_id INTO NEW.shg_id FROM materials WHERE id=NEW.material_id;
  END IF;
  RETURN NEW;
END $$;


--
-- Name: yuktiflow_require_legacy_order(); Type: FUNCTION; Schema: public; Owner: -
--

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


--
-- Name: yuktiflow_sync_legacy_line(); Type: FUNCTION; Schema: public; Owner: -
--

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

--
-- Name: ai_tool_calls; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: ai_tool_calls_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.ai_tool_calls ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.ai_tool_calls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


--
-- Name: audit_events; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: audit_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.audit_events ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.audit_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: bom_items; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: bom_items_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.bom_items ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.bom_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: disruption_events; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: disruption_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.disruption_events ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.disruption_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: inventory_movements; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: inventory_movements_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.inventory_movements ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.inventory_movements_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: material_lots; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: material_lots_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.material_lots ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.material_lots_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: material_reservations; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: material_reservations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.material_reservations ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.material_reservations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: materials; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: materials_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.materials ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.materials_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: member_availability; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: member_availability_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.member_availability ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.member_availability_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: member_skills; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.member_skills (
    id bigint NOT NULL,
    member_id bigint NOT NULL,
    skill_name text NOT NULL,
    proficiency text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT member_skills_proficiency_check CHECK ((proficiency = ANY (ARRAY['basic'::text, 'skilled'::text, 'expert'::text])))
);


--
-- Name: member_skills_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.member_skills ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.member_skills_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: members; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: members_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.members ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.members_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: order_items; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: order_items_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.order_items ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.order_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: orders; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: orders_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.orders ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.orders_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: payments; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: payments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.payments ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.payments_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: product_attribute_sets; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: product_attribute_sets_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.product_attribute_sets ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.product_attribute_sets_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: product_tasks; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: product_tasks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.product_tasks ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.product_tasks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: product_variants; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: product_variants_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.product_variants ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.product_variants_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: product_versions; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: product_versions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.product_versions ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.product_versions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: production_events; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: production_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.production_events ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.production_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: products; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: products_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.products ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.products_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: quality_checks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.quality_checks (
    id bigint NOT NULL,
    product_version_id bigint NOT NULL,
    name text NOT NULL,
    rule_text text NOT NULL,
    rework_task_id bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: quality_checks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.quality_checks ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.quality_checks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recovery_candidates; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: recovery_candidates_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.recovery_candidates ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.recovery_candidates_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: recovery_plans; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: recovery_plans_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.recovery_plans ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.recovery_plans_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: shgs; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: shgs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.shgs ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.shgs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: users_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.users ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.users_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: v_lot_balance; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_lot_balance AS
 SELECT id,
    material_id,
    status,
    available_at,
    (COALESCE(qty_received, (0)::numeric) + COALESCE(( SELECT sum(m.qty_delta) AS sum
           FROM public.inventory_movements m
          WHERE (m.lot_id = l.id)), (0)::numeric)) AS balance
   FROM public.material_lots l;


--
-- Name: work_allocations; Type: TABLE; Schema: public; Owner: -
--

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


--
-- Name: v_order_accepted; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_order_accepted AS
 SELECT a.order_id,
    COALESCE(sum(p.accepted_qty), (0)::numeric) AS accepted_qty
   FROM ((public.work_allocations a
     JOIN public.product_tasks t ON (((t.id = a.task_id) AND t.is_final)))
     JOIN public.production_events p ON (((p.allocation_id = a.id) AND (p.voided_at IS NULL))))
  GROUP BY a.order_id;


--
-- Name: v_order_item_accepted; Type: VIEW; Schema: public; Owner: -
--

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


--
-- Name: v_reservation_balance; Type: VIEW; Schema: public; Owner: -
--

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


--
-- Name: work_allocations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.work_allocations ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.work_allocations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: ai_tool_calls ai_tool_calls_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_tool_calls
    ADD CONSTRAINT ai_tool_calls_pkey PRIMARY KEY (id);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: audit_events audit_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_events
    ADD CONSTRAINT audit_events_pkey PRIMARY KEY (id);


--
-- Name: bom_items bom_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bom_items
    ADD CONSTRAINT bom_items_pkey PRIMARY KEY (id);


--
-- Name: bom_items bom_items_product_version_id_material_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bom_items
    ADD CONSTRAINT bom_items_product_version_id_material_id_key UNIQUE (product_version_id, material_id);


--
-- Name: disruption_events disruption_events_id_order_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_id_order_id_key UNIQUE (id, order_id);


--
-- Name: disruption_events disruption_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_pkey PRIMARY KEY (id);


--
-- Name: member_availability ex_av_no_overlap; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT ex_av_no_overlap EXCLUDE USING gist (member_id WITH =, tstzrange(start_at, end_at, '[)'::text) WITH &&) WHERE ((status <> 'cancelled'::text));


--
-- Name: work_allocations ex_wa_no_overlap; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT ex_wa_no_overlap EXCLUDE USING gist (member_id WITH =, tstzrange(starts_at, ends_at, '[)'::text) WITH &&) WHERE ((status <> 'cancelled'::text));


--
-- Name: inventory_movements inventory_movements_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_pkey PRIMARY KEY (id);


--
-- Name: inventory_movements inventory_movements_reverses_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_reverses_id_key UNIQUE (reverses_id);


--
-- Name: material_lots material_lots_id_material_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT material_lots_id_material_id_key UNIQUE (id, material_id);


--
-- Name: material_lots material_lots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT material_lots_pkey PRIMARY KEY (id);


--
-- Name: material_reservations material_reservations_id_material_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_id_material_id_key UNIQUE (id, material_id);


--
-- Name: material_reservations material_reservations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_pkey PRIMARY KEY (id);


--
-- Name: materials materials_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.materials
    ADD CONSTRAINT materials_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: materials materials_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.materials
    ADD CONSTRAINT materials_pkey PRIMARY KEY (id);


--
-- Name: member_availability member_availability_id_member_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT member_availability_id_member_id_key UNIQUE (id, member_id);


--
-- Name: member_availability member_availability_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT member_availability_pkey PRIMARY KEY (id);


--
-- Name: member_skills member_skills_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_skills
    ADD CONSTRAINT member_skills_pkey PRIMARY KEY (id);


--
-- Name: members members_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.members
    ADD CONSTRAINT members_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: members members_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.members
    ADD CONSTRAINT members_pkey PRIMARY KEY (id);


--
-- Name: order_items order_items_id_order_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_items
    ADD CONSTRAINT order_items_id_order_id_shg_id_key UNIQUE (id, order_id, shg_id);


--
-- Name: order_items order_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_items
    ADD CONSTRAINT order_items_pkey PRIMARY KEY (id);


--
-- Name: orders orders_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: orders orders_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_pkey PRIMARY KEY (id);


--
-- Name: orders orders_shg_id_order_no_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_shg_id_order_no_key UNIQUE (shg_id, order_no);


--
-- Name: payments payments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_pkey PRIMARY KEY (id);


--
-- Name: product_attribute_sets product_attribute_sets_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_attribute_sets
    ADD CONSTRAINT product_attribute_sets_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: product_attribute_sets product_attribute_sets_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_attribute_sets
    ADD CONSTRAINT product_attribute_sets_pkey PRIMARY KEY (id);


--
-- Name: product_attribute_sets product_attribute_sets_shg_id_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_attribute_sets
    ADD CONSTRAINT product_attribute_sets_shg_id_name_key UNIQUE (shg_id, name);


--
-- Name: product_tasks product_tasks_id_product_version_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_tasks
    ADD CONSTRAINT product_tasks_id_product_version_id_key UNIQUE (id, product_version_id);


--
-- Name: product_tasks product_tasks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_tasks
    ADD CONSTRAINT product_tasks_pkey PRIMARY KEY (id);


--
-- Name: product_tasks product_tasks_product_version_id_seq_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_tasks
    ADD CONSTRAINT product_tasks_product_version_id_seq_key UNIQUE (product_version_id, seq);


--
-- Name: product_variants product_variants_id_product_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_variants
    ADD CONSTRAINT product_variants_id_product_id_shg_id_key UNIQUE (id, product_id, shg_id);


--
-- Name: product_variants product_variants_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_variants
    ADD CONSTRAINT product_variants_pkey PRIMARY KEY (id);


--
-- Name: product_versions product_versions_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT product_versions_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: product_versions product_versions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT product_versions_pkey PRIMARY KEY (id);


--
-- Name: production_events production_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT production_events_pkey PRIMARY KEY (id);


--
-- Name: products products_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.products
    ADD CONSTRAINT products_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: products products_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.products
    ADD CONSTRAINT products_pkey PRIMARY KEY (id);


--
-- Name: quality_checks quality_checks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quality_checks
    ADD CONSTRAINT quality_checks_pkey PRIMARY KEY (id);


--
-- Name: quality_checks quality_checks_product_version_id_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quality_checks
    ADD CONSTRAINT quality_checks_product_version_id_name_key UNIQUE (product_version_id, name);


--
-- Name: recovery_candidates recovery_candidates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_candidates
    ADD CONSTRAINT recovery_candidates_pkey PRIMARY KEY (id);


--
-- Name: recovery_candidates recovery_candidates_plan_id_label_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_candidates
    ADD CONSTRAINT recovery_candidates_plan_id_label_key UNIQUE (plan_id, label);


--
-- Name: recovery_plans recovery_plans_id_order_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_id_order_id_key UNIQUE (id, order_id);


--
-- Name: recovery_plans recovery_plans_idempotency_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_idempotency_key_key UNIQUE (idempotency_key);


--
-- Name: recovery_plans recovery_plans_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_pkey PRIMARY KEY (id);


--
-- Name: shgs shgs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.shgs
    ADD CONSTRAINT shgs_pkey PRIMARY KEY (id);


--
-- Name: material_lots uq_lot_tenant; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT uq_lot_tenant UNIQUE (id, shg_id);


--
-- Name: members uq_member_user; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.members
    ADD CONSTRAINT uq_member_user UNIQUE (user_id);


--
-- Name: product_versions uq_pv_variant_version; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT uq_pv_variant_version UNIQUE (variant_id, version_no);


--
-- Name: users users_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: work_allocations work_allocations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT work_allocations_pkey PRIMARY KEY (id);


--
-- Name: ix_allocation_order_item; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_allocation_order_item ON public.work_allocations USING btree (order_item_id);


--
-- Name: ix_audit_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_order ON public.audit_events USING btree (order_id, created_at);


--
-- Name: ix_mv_lot; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mv_lot ON public.inventory_movements USING btree (lot_id);


--
-- Name: ix_mv_res; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mv_res ON public.inventory_movements USING btree (reservation_id);


--
-- Name: ix_order_items_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_order_items_order ON public.order_items USING btree (order_id);


--
-- Name: ix_pe_alloc; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_pe_alloc ON public.production_events USING btree (allocation_id);


--
-- Name: ix_pe_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_pe_parent ON public.production_events USING btree (rework_of_id);


--
-- Name: ix_res_material; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_res_material ON public.material_reservations USING btree (material_id, status, needed_from);


--
-- Name: ix_reservation_order_item; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_reservation_order_item ON public.material_reservations USING btree (order_item_id);


--
-- Name: ix_wa_avail; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_wa_avail ON public.work_allocations USING btree (availability_id);


--
-- Name: ix_wa_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_wa_order ON public.work_allocations USING btree (order_id);


--
-- Name: uq_materials_name; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_materials_name ON public.materials USING btree (shg_id, lower(name));


--
-- Name: uq_member_skill; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_member_skill ON public.member_skills USING btree (member_id, lower(skill_name));


--
-- Name: uq_one_approved_candidate; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_one_approved_candidate ON public.recovery_candidates USING btree (plan_id) WHERE is_approved;


--
-- Name: uq_one_approved_plan; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_one_approved_plan ON public.recovery_plans USING btree (order_id, source_order_version) WHERE (status = 'approved'::text);


--
-- Name: uq_one_final_task; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_one_final_task ON public.product_tasks USING btree (product_version_id) WHERE is_final;


--
-- Name: uq_order_items_legacy; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_order_items_legacy ON public.order_items USING btree (order_id) WHERE is_legacy_line;


--
-- Name: uq_products_name; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_products_name ON public.products USING btree (shg_id, lower(name));


--
-- Name: uq_users_email; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_users_email ON public.users USING btree (lower(email));


--
-- Name: uq_variant_default; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_variant_default ON public.product_variants USING btree (product_id) WHERE is_default;


--
-- Name: uq_variant_sku; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_variant_sku ON public.product_variants USING btree (shg_id, lower(btrim(sku)));


--
-- Name: work_allocations trg_alloc_checks; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_alloc_checks BEFORE INSERT OR UPDATE ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION public.trg_alloc_checks();


--
-- Name: audit_events trg_audit_ro; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_audit_ro BEFORE DELETE OR UPDATE ON public.audit_events FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: bom_items trg_bom_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_bom_guard BEFORE INSERT OR DELETE OR UPDATE ON public.bom_items FOR EACH ROW EXECUTE FUNCTION public.trg_children_guard();


--
-- Name: bom_items trg_bom_items_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_bom_items_upd BEFORE UPDATE ON public.bom_items FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: disruption_events trg_disruption_events_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_disruption_events_upd BEFORE UPDATE ON public.disruption_events FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: disruption_events trg_disruption_tenant; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_disruption_tenant BEFORE INSERT ON public.disruption_events FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_disruption_shg();


--
-- Name: material_lots trg_lot_tenant; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_lot_tenant BEFORE INSERT ON public.material_lots FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_lot_shg();


--
-- Name: material_lots trg_material_lots_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_material_lots_upd BEFORE UPDATE ON public.material_lots FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: material_reservations trg_material_reservations_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_material_reservations_upd BEFORE UPDATE ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: materials trg_material_unit; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_material_unit BEFORE UPDATE ON public.materials FOR EACH ROW EXECUTE FUNCTION public.trg_material_unit();


--
-- Name: materials trg_materials_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_materials_upd BEFORE UPDATE ON public.materials FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: member_availability trg_member_availability_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_member_availability_upd BEFORE UPDATE ON public.member_availability FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: members trg_members_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_members_upd BEFORE UPDATE ON public.members FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: inventory_movements trg_mv_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_mv_guard BEFORE INSERT OR DELETE OR UPDATE ON public.inventory_movements FOR EACH ROW EXECUTE FUNCTION public.trg_mv_guard();


--
-- Name: orders trg_order_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_order_guard BEFORE INSERT OR UPDATE ON public.orders FOR EACH ROW EXECUTE FUNCTION public.trg_order_guard();


--
-- Name: order_items trg_order_items_draft_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_order_items_draft_guard BEFORE INSERT OR UPDATE ON public.order_items FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_draft_additional_items();


--
-- Name: orders trg_orders_legacy_line; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_orders_legacy_line AFTER INSERT OR UPDATE OF product_version_id, quantity, offered_unit_price, cost_snapshot, price_override_reason ON public.orders FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_sync_legacy_line();


--
-- Name: orders trg_orders_require_legacy; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_orders_require_legacy BEFORE UPDATE OF status ON public.orders FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_require_legacy_order();


--
-- Name: orders trg_orders_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_orders_upd BEFORE UPDATE ON public.orders FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: payments trg_payments_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_payments_upd BEFORE UPDATE ON public.payments FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: production_events trg_pe_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_pe_guard BEFORE INSERT OR DELETE OR UPDATE ON public.production_events FOR EACH ROW EXECUTE FUNCTION public.trg_pe_guard();


--
-- Name: product_tasks trg_product_tasks_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_product_tasks_upd BEFORE UPDATE ON public.product_tasks FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: product_variants trg_product_variants_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_product_variants_upd BEFORE UPDATE ON public.product_variants FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: product_versions trg_product_versions_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_product_versions_upd BEFORE UPDATE ON public.product_versions FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: products trg_products_default_variant; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_products_default_variant AFTER INSERT ON public.products FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_create_default_variant();


--
-- Name: products trg_products_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_products_upd BEFORE UPDATE ON public.products FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: product_versions trg_pv_default_variant; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_pv_default_variant BEFORE INSERT ON public.product_versions FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_assign_default_variant();


--
-- Name: product_versions trg_pv_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_pv_guard BEFORE DELETE OR UPDATE ON public.product_versions FOR EACH ROW EXECUTE FUNCTION public.trg_pv_guard();


--
-- Name: quality_checks trg_qc_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_qc_guard BEFORE INSERT OR DELETE OR UPDATE ON public.quality_checks FOR EACH ROW EXECUTE FUNCTION public.trg_children_guard();


--
-- Name: quality_checks trg_quality_checks_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_quality_checks_upd BEFORE UPDATE ON public.quality_checks FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: recovery_candidates trg_recovery_candidates_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_recovery_candidates_upd BEFORE UPDATE ON public.recovery_candidates FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: recovery_plans trg_recovery_plans_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_recovery_plans_upd BEFORE UPDATE ON public.recovery_plans FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: material_reservations trg_res_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_res_guard BEFORE UPDATE ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION public.trg_res_guard();


--
-- Name: material_reservations trg_res_legacy_item; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_res_legacy_item BEFORE INSERT OR UPDATE OF order_item_id, order_id ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_assign_legacy_item();


--
-- Name: shgs trg_shgs_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_shgs_upd BEFORE UPDATE ON public.shgs FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: product_tasks trg_task_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_task_guard BEFORE INSERT OR DELETE OR UPDATE ON public.product_tasks FOR EACH ROW EXECUTE FUNCTION public.trg_children_guard();


--
-- Name: product_tasks trg_task_seq; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_task_seq BEFORE INSERT OR UPDATE ON public.product_tasks FOR EACH ROW EXECUTE FUNCTION public.trg_task_seq();


--
-- Name: users trg_users_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_users_upd BEFORE UPDATE ON public.users FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: work_allocations trg_wa_legacy_item; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_wa_legacy_item BEFORE INSERT OR UPDATE OF order_item_id, order_id ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_assign_legacy_item();


--
-- Name: work_allocations trg_work_allocations_upd; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_work_allocations_upd BEFORE UPDATE ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();


--
-- Name: ai_tool_calls ai_tool_calls_order_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_tool_calls
    ADD CONSTRAINT ai_tool_calls_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);


--
-- Name: audit_events audit_events_actor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_events
    ADD CONSTRAINT audit_events_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.users(id);


--
-- Name: audit_events audit_events_order_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_events
    ADD CONSTRAINT audit_events_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);


--
-- Name: audit_events audit_events_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_events
    ADD CONSTRAINT audit_events_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: bom_items bom_items_material_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bom_items
    ADD CONSTRAINT bom_items_material_id_shg_id_fkey FOREIGN KEY (material_id, shg_id) REFERENCES public.materials(id, shg_id);


--
-- Name: bom_items bom_items_product_version_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bom_items
    ADD CONSTRAINT bom_items_product_version_id_shg_id_fkey FOREIGN KEY (product_version_id, shg_id) REFERENCES public.product_versions(id, shg_id);


--
-- Name: disruption_events disruption_events_affected_lot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_affected_lot_id_fkey FOREIGN KEY (affected_lot_id) REFERENCES public.material_lots(id);


--
-- Name: disruption_events disruption_events_affected_material_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_affected_material_id_fkey FOREIGN KEY (affected_material_id) REFERENCES public.materials(id);


--
-- Name: disruption_events disruption_events_affected_member_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_affected_member_id_fkey FOREIGN KEY (affected_member_id) REFERENCES public.members(id);


--
-- Name: disruption_events disruption_events_confirmed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_confirmed_by_fkey FOREIGN KEY (confirmed_by) REFERENCES public.users(id);


--
-- Name: disruption_events disruption_events_entered_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_entered_by_fkey FOREIGN KEY (entered_by) REFERENCES public.users(id);


--
-- Name: disruption_events disruption_events_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT disruption_events_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id);


--
-- Name: work_allocations fk_allocation_order_item; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT fk_allocation_order_item FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES public.order_items(id, order_id, shg_id);


--
-- Name: audit_events fk_audit_actor_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_events
    ADD CONSTRAINT fk_audit_actor_tenant FOREIGN KEY (actor_id, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: disruption_events fk_disruption_confirmed_by_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_confirmed_by_tenant FOREIGN KEY (confirmed_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: disruption_events fk_disruption_entered_by_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_entered_by_tenant FOREIGN KEY (entered_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: disruption_events fk_disruption_lot_material; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_lot_material FOREIGN KEY (affected_lot_id, affected_material_id) REFERENCES public.material_lots(id, material_id);


--
-- Name: disruption_events fk_disruption_lot_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_lot_tenant FOREIGN KEY (affected_lot_id, shg_id) REFERENCES public.material_lots(id, shg_id);


--
-- Name: disruption_events fk_disruption_material_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_material_tenant FOREIGN KEY (affected_material_id, shg_id) REFERENCES public.materials(id, shg_id);


--
-- Name: disruption_events fk_disruption_member_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_member_tenant FOREIGN KEY (affected_member_id, shg_id) REFERENCES public.members(id, shg_id);


--
-- Name: disruption_events fk_disruption_order_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT fk_disruption_order_tenant FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);


--
-- Name: material_lots fk_lot_material_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT fk_lot_material_tenant FOREIGN KEY (material_id, shg_id) REFERENCES public.materials(id, shg_id);


--
-- Name: material_lots fk_lot_verifier_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT fk_lot_verifier_tenant FOREIGN KEY (verified_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: members fk_member_user_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.members
    ADD CONSTRAINT fk_member_user_tenant FOREIGN KEY (user_id, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: orders fk_order_confirmer_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT fk_order_confirmer_tenant FOREIGN KEY (confirmed_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: orders fk_order_settler_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT fk_order_settler_tenant FOREIGN KEY (settled_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: payments fk_payment_recorder_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT fk_payment_recorder_tenant FOREIGN KEY (recorded_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: payments fk_payment_voider_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT fk_payment_voider_tenant FOREIGN KEY (voided_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: product_versions fk_pv_variant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT fk_pv_variant FOREIGN KEY (variant_id, product_id, shg_id) REFERENCES public.product_variants(id, product_id, shg_id);


--
-- Name: material_reservations fk_reservation_creator_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT fk_reservation_creator_tenant FOREIGN KEY (created_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: material_reservations fk_reservation_order_item; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT fk_reservation_order_item FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES public.order_items(id, order_id, shg_id);


--
-- Name: product_versions fk_version_publisher_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT fk_version_publisher_tenant FOREIGN KEY (published_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: inventory_movements inventory_movements_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: inventory_movements inventory_movements_lot_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_lot_id_fkey FOREIGN KEY (lot_id) REFERENCES public.material_lots(id);


--
-- Name: inventory_movements inventory_movements_production_event_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_production_event_id_fkey FOREIGN KEY (production_event_id) REFERENCES public.production_events(id);


--
-- Name: inventory_movements inventory_movements_reservation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_reservation_id_fkey FOREIGN KEY (reservation_id) REFERENCES public.material_reservations(id);


--
-- Name: inventory_movements inventory_movements_reverses_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_reverses_id_fkey FOREIGN KEY (reverses_id) REFERENCES public.inventory_movements(id);


--
-- Name: material_lots material_lots_material_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT material_lots_material_id_fkey FOREIGN KEY (material_id) REFERENCES public.materials(id);


--
-- Name: material_lots material_lots_verified_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT material_lots_verified_by_fkey FOREIGN KEY (verified_by) REFERENCES public.users(id);


--
-- Name: material_reservations material_reservations_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: material_reservations material_reservations_lot_id_material_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_lot_id_material_id_fkey FOREIGN KEY (lot_id, material_id) REFERENCES public.material_lots(id, material_id);


--
-- Name: material_reservations material_reservations_material_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_material_id_shg_id_fkey FOREIGN KEY (material_id, shg_id) REFERENCES public.materials(id, shg_id);


--
-- Name: material_reservations material_reservations_order_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);


--
-- Name: materials materials_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.materials
    ADD CONSTRAINT materials_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: member_availability member_availability_confirmed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT member_availability_confirmed_by_fkey FOREIGN KEY (confirmed_by) REFERENCES public.users(id);


--
-- Name: member_availability member_availability_member_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT member_availability_member_id_fkey FOREIGN KEY (member_id) REFERENCES public.members(id);


--
-- Name: member_skills member_skills_member_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_skills
    ADD CONSTRAINT member_skills_member_id_fkey FOREIGN KEY (member_id) REFERENCES public.members(id);


--
-- Name: members members_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.members
    ADD CONSTRAINT members_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: order_items order_items_order_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_items
    ADD CONSTRAINT order_items_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);


--
-- Name: order_items order_items_product_version_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_items
    ADD CONSTRAINT order_items_product_version_id_shg_id_fkey FOREIGN KEY (product_version_id, shg_id) REFERENCES public.product_versions(id, shg_id);


--
-- Name: orders orders_confirmed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_confirmed_by_fkey FOREIGN KEY (confirmed_by) REFERENCES public.users(id);


--
-- Name: orders orders_product_version_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_product_version_id_shg_id_fkey FOREIGN KEY (product_version_id, shg_id) REFERENCES public.product_versions(id, shg_id);


--
-- Name: orders orders_settled_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_settled_by_fkey FOREIGN KEY (settled_by) REFERENCES public.users(id);


--
-- Name: orders orders_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.orders
    ADD CONSTRAINT orders_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: payments payments_member_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_member_id_shg_id_fkey FOREIGN KEY (member_id, shg_id) REFERENCES public.members(id, shg_id);


--
-- Name: payments payments_order_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);


--
-- Name: payments payments_recorded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_recorded_by_fkey FOREIGN KEY (recorded_by) REFERENCES public.users(id);


--
-- Name: payments payments_voided_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_voided_by_fkey FOREIGN KEY (voided_by) REFERENCES public.users(id);


--
-- Name: product_attribute_sets product_attribute_sets_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_attribute_sets
    ADD CONSTRAINT product_attribute_sets_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: product_tasks product_tasks_predecessor_id_product_version_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_tasks
    ADD CONSTRAINT product_tasks_predecessor_id_product_version_id_fkey FOREIGN KEY (predecessor_id, product_version_id) REFERENCES public.product_tasks(id, product_version_id);


--
-- Name: product_tasks product_tasks_product_version_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_tasks
    ADD CONSTRAINT product_tasks_product_version_id_fkey FOREIGN KEY (product_version_id) REFERENCES public.product_versions(id);


--
-- Name: product_variants product_variants_attribute_set_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_variants
    ADD CONSTRAINT product_variants_attribute_set_id_shg_id_fkey FOREIGN KEY (attribute_set_id, shg_id) REFERENCES public.product_attribute_sets(id, shg_id);


--
-- Name: product_variants product_variants_product_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_variants
    ADD CONSTRAINT product_variants_product_id_shg_id_fkey FOREIGN KEY (product_id, shg_id) REFERENCES public.products(id, shg_id);


--
-- Name: product_versions product_versions_product_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT product_versions_product_id_shg_id_fkey FOREIGN KEY (product_id, shg_id) REFERENCES public.products(id, shg_id);


--
-- Name: product_versions product_versions_published_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_versions
    ADD CONSTRAINT product_versions_published_by_fkey FOREIGN KEY (published_by) REFERENCES public.users(id);


--
-- Name: production_events production_events_allocation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT production_events_allocation_id_fkey FOREIGN KEY (allocation_id) REFERENCES public.work_allocations(id);


--
-- Name: production_events production_events_recorded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT production_events_recorded_by_fkey FOREIGN KEY (recorded_by) REFERENCES public.users(id);


--
-- Name: production_events production_events_rework_of_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT production_events_rework_of_id_fkey FOREIGN KEY (rework_of_id) REFERENCES public.production_events(id);


--
-- Name: production_events production_events_voided_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT production_events_voided_by_fkey FOREIGN KEY (voided_by) REFERENCES public.users(id);


--
-- Name: products products_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.products
    ADD CONSTRAINT products_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: quality_checks quality_checks_product_version_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quality_checks
    ADD CONSTRAINT quality_checks_product_version_id_fkey FOREIGN KEY (product_version_id) REFERENCES public.product_versions(id);


--
-- Name: quality_checks quality_checks_rework_task_id_product_version_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quality_checks
    ADD CONSTRAINT quality_checks_rework_task_id_product_version_id_fkey FOREIGN KEY (rework_task_id, product_version_id) REFERENCES public.product_tasks(id, product_version_id);


--
-- Name: recovery_candidates recovery_candidates_plan_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_candidates
    ADD CONSTRAINT recovery_candidates_plan_id_fkey FOREIGN KEY (plan_id) REFERENCES public.recovery_plans(id);


--
-- Name: recovery_plans recovery_plans_approved_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES public.users(id);


--
-- Name: recovery_plans recovery_plans_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: recovery_plans recovery_plans_disruption_id_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_disruption_id_order_id_fkey FOREIGN KEY (disruption_id, order_id) REFERENCES public.disruption_events(id, order_id);


--
-- Name: recovery_plans recovery_plans_order_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT recovery_plans_order_id_fkey FOREIGN KEY (order_id) REFERENCES public.orders(id);


--
-- Name: users users_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: work_allocations work_allocations_availability_id_member_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT work_allocations_availability_id_member_id_fkey FOREIGN KEY (availability_id, member_id) REFERENCES public.member_availability(id, member_id);


--
-- Name: work_allocations work_allocations_member_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT work_allocations_member_id_shg_id_fkey FOREIGN KEY (member_id, shg_id) REFERENCES public.members(id, shg_id);


--
-- Name: work_allocations work_allocations_order_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT work_allocations_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);


--
-- Name: work_allocations work_allocations_task_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT work_allocations_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.product_tasks(id);


--
-- PostgreSQL database dump complete
--

\unrestrict aFLLHB9DVUzolqcTrWZW3qFdJL7qbg8UiT5l49WdydTNVhouKigdacpuuNj35EP

