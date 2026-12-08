--
-- PostgreSQL database dump
--

\restrict JUbmIgsfCae6zJUGzVbEYBsYPRm7Q9Symc1orR0ZTfy0IqeqEOB9C6bkO16IYAR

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
    SET search_path TO 'pg_catalog', 'public'
    AS $$
            SELECT coalesce(sum(CASE WHEN l.status='verified' THEN b.balance
                                     WHEN l.status='expected' AND p_incl_expected THEN l.qty_expected
                                     ELSE 0 END),0)
              FROM public.material_lots l JOIN public.v_lot_balance b ON b.id=l.id
             WHERE l.material_id=p_material AND l.available_at<=p_t
                 AND (l.expires_at IS NULL OR l.expires_at>p_t)
                 AND coalesce(l.quality_status,'accepted')='accepted'
                 AND l.status IN ('verified','expected')
        $$;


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
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE o public.orders%ROWTYPE; t public.product_tasks%ROWTYPE; a public.member_availability%ROWTYPE; used numeric; item_version bigint;
        BEGIN
          SELECT * INTO o FROM public.orders WHERE id=NEW.order_id AND shg_id=NEW.shg_id;
          IF o.settled_at IS NOT NULL THEN
            RAISE EXCEPTION 'order % is settled; reopen settlement first',o.id;
          END IF;
          IF NEW.order_item_id IS NULL THEN
            SELECT id INTO NEW.order_item_id FROM public.order_items
              WHERE order_id=NEW.order_id AND shg_id=NEW.shg_id AND is_legacy_line;
          END IF;
          SELECT product_version_id INTO item_version FROM public.order_items
            WHERE id=NEW.order_item_id AND order_id=NEW.order_id AND shg_id=NEW.shg_id;
          SELECT * INTO t FROM public.product_tasks WHERE id=NEW.task_id;
          IF item_version IS NULL OR item_version IS DISTINCT FROM t.product_version_id
             OR (NEW.product_version_id IS NOT NULL AND NEW.product_version_id<>item_version) THEN
            RAISE EXCEPTION USING ERRCODE='23503', MESSAGE='Task does not belong to the order item manufacturing version';
          END IF;
          NEW.product_version_id := item_version;
          IF t.kind='passive' THEN RAISE EXCEPTION 'passive tasks take no labour allocation'; END IF;
          IF NEW.status='cancelled' THEN RETURN NEW; END IF;
          SELECT * INTO a FROM public.member_availability WHERE id=NEW.availability_id FOR UPDATE;
          IF a.status<>'confirmed' THEN RAISE EXCEPTION 'availability window % is not confirmed',a.id; END IF;
          IF NEW.starts_at<a.start_at OR NEW.ends_at>a.end_at THEN
            RAISE EXCEPTION 'allocation lies outside its availability window';
          END IF;
          SELECT coalesce(sum(assigned_hours),0) INTO used FROM public.work_allocations
            WHERE availability_id=NEW.availability_id AND status<>'cancelled' AND id<>NEW.id;
          IF used+NEW.assigned_hours>a.hours THEN
            RAISE EXCEPTION 'capacity exceeded: window has % h, already % h, requested % h',a.hours,used,NEW.assigned_hours;
          END IF;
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
-- Name: yf20_auth_account(text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_auth_account(p_email text) RETURNS TABLE(id bigint, shg_id bigint, full_name text, password_hash text, role text, archived_at timestamp with time zone)
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public'
    AS $$
            SELECT u.id,u.shg_id,u.full_name,u.password_hash,u.role,u.archived_at
            FROM public.users u
            WHERE lower(u.email)=p_email AND u.role='coordinator' AND u.archived_at IS NULL
        $$;


--
-- Name: yf20_cancel_unstarted_order(bigint, integer, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_cancel_unstarted_order(p_order bigint, p_version integer, p_reason text) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                ord public.orders%ROWTYPE; entry record; remaining numeric; released_count integer:=0;
        BEGIN
          SELECT * INTO ord FROM public.orders WHERE id=p_order AND shg_id=scope FOR UPDATE;
          IF NOT FOUND OR ord.current_version<>p_version OR ord.status NOT IN ('draft','checked','confirmed')
              OR ord.settled_at IS NOT NULL OR btrim(p_reason)='' THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Order changed or cannot be cancelled';
          END IF;
          IF EXISTS(SELECT 1 FROM public.work_allocations WHERE order_id=p_order AND status<>'cancelled')
             OR EXISTS(SELECT 1 FROM public.payments WHERE order_id=p_order AND voided_at IS NULL)
             OR EXISTS(SELECT 1 FROM public.order_item_deliveries WHERE order_id=p_order)
             OR EXISTS(SELECT 1 FROM public.production_events e JOIN public.work_allocations w ON w.id=e.allocation_id
                       WHERE w.order_id=p_order)
             OR EXISTS(SELECT 1 FROM public.production_batches b JOIN public.order_items i ON i.id=b.order_item_id
                       WHERE i.order_id=p_order)
             OR EXISTS(SELECT 1 FROM public.order_items WHERE order_id=p_order AND NOT is_legacy_line) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Order has commitments requiring manual reconciliation';
          END IF;
          PERFORM 1 FROM public.materials m WHERE m.id IN (SELECT material_id FROM public.material_reservations
               WHERE order_id=p_order AND shg_id=scope AND status='active') ORDER BY m.id FOR UPDATE;
          PERFORM 1 FROM public.material_lots l WHERE l.id IN (
               SELECT c.lot_id FROM public.material_lot_commitments c JOIN public.material_reservations r
                 ON r.id=c.reservation_id WHERE r.order_id=p_order AND r.shg_id=scope AND r.status='active')
               ORDER BY l.id FOR UPDATE;
          PERFORM 1 FROM public.material_reservations WHERE order_id=p_order AND shg_id=scope AND status='active'
               ORDER BY id FOR UPDATE;
          FOR entry IN SELECT c.* FROM public.v_lot_claim_balance c JOIN public.material_reservations r
               ON r.id=c.reservation_id WHERE r.order_id=p_order AND r.shg_id=scope AND r.status='active'
               AND c.remaining>0 ORDER BY c.reservation_id,c.lot_id
          LOOP
            INSERT INTO public.material_lot_activity(shg_id,reservation_id,lot_id,kind,quantity,actor_id,event_key,reason)
            VALUES(scope,entry.reservation_id,entry.lot_id,'release',entry.remaining,actor,
                   'cancel:'||p_order||':'||p_version||':'||entry.reservation_id||':'||entry.lot_id,p_reason);
          END LOOP;
          FOR entry IN SELECT id FROM public.material_reservations WHERE order_id=p_order AND shg_id=scope AND status='active'
          LOOP
            SELECT b.remaining INTO remaining FROM public.v_reservation_balance b WHERE b.id=entry.id;
            UPDATE public.material_reservations SET qty_released=qty_released+remaining,status='released' WHERE id=entry.id;
            released_count:=released_count+1;
          END LOOP;
          UPDATE public.orders SET status='cancelled',current_version=current_version+1 WHERE id=p_order;
          PERFORM public.log_audit(scope,p_order,actor,'order.cancelled','order',p_order,p_version+1,p_reason,
                                    jsonb_build_object('status',ord.status),jsonb_build_object('releasedReservationCount',released_count));
          RETURN released_count;
        END $$;


--
-- Name: yf20_cash_budget_guard(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_cash_budget_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE accounts record; need numeric; relevant_time timestamptz;
        BEGIN
          -- A shared per-SHG lock coordinates approval, posting and expense commitments.
          PERFORM pg_advisory_xact_lock(hashtextextended('yf20:cash:'||NEW.shg_id,0));
          SELECT * INTO accounts FROM public.v_cash_available WHERE shg_id=NEW.shg_id;
          IF TG_TABLE_NAME='cash_entries' THEN
            IF NEW.kind='opening' THEN RETURN NEW; END IF;
            IF accounts.opened_at IS NULL OR NEW.verified_at<accounts.opened_at OR NEW.verified_at>clock_timestamp() THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Cash posting requires a recorded opening and a valid date';
            END IF;
            IF NEW.kind='expense_payment' AND NEW.reverses_id IS NULL AND NEW.amount>accounts.recorded_cash THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Expense payment exceeds recorded cash';
            END IF;
            IF NEW.kind IN ('customer_advance','customer_receipt') AND NEW.reverses_id IS NOT NULL
                AND NEW.amount>accounts.available_cash THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Receipt reversal would consume committed funds';
            END IF;
          ELSIF TG_TABLE_NAME='cash_commitments' THEN
            IF accounts.opened_at IS NULL OR NEW.amount>accounts.available_cash THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Expense commitment exceeds available cash';
            END IF;
          ELSIF accounts.opened_at IS NOT NULL THEN
            IF TG_TABLE_NAME='payout_proposals' AND OLD.approved_at IS NULL AND NEW.approved_at IS NOT NULL THEN
              SELECT coalesce(sum(amount),0) INTO need FROM public.payout_items WHERE proposal_id=NEW.id;
              IF need>accounts.available_cash THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payout approval exceeds available cash';
              END IF;
            ELSIF TG_TABLE_NAME='payout_transactions' THEN
              relevant_time:=NEW.occurred_at;
              IF relevant_time<accounts.opened_at OR relevant_time>clock_timestamp()
                 OR (NEW.reverses_id IS NULL AND NEW.amount>accounts.recorded_cash) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payout date or recorded cash is invalid';
              END IF;
            END IF;
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_cash_entry_guard(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_cash_entry_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE cap numeric; posted numeric; original public.cash_entries%ROWTYPE;
        BEGIN
          IF NEW.commitment_id IS NOT NULL THEN
            SELECT amount INTO cap FROM public.cash_commitments
              WHERE id=NEW.commitment_id AND shg_id=NEW.shg_id FOR UPDATE;
          END IF;
          IF NEW.reverses_id IS NOT NULL THEN
            SELECT * INTO original FROM public.cash_entries WHERE id=NEW.reverses_id AND shg_id=NEW.shg_id;
            IF NOT FOUND OR original.reverses_id IS NOT NULL OR
                 (original.kind,original.amount,original.order_id,original.commitment_id)
                 IS DISTINCT FROM (NEW.kind,NEW.amount,NEW.order_id,NEW.commitment_id)
                 OR original.verified_at>NEW.verified_at THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Reversal must exactly match the original cash entry';
            END IF;
          ELSIF NEW.commitment_id IS NOT NULL THEN
            SELECT coalesce(sum(CASE WHEN reverses_id IS NULL THEN amount ELSE -amount END),0)
              INTO posted FROM public.cash_entries WHERE commitment_id=NEW.commitment_id;
            IF posted+NEW.amount>cap THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Expense payment exceeds commitment';
            END IF;
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_check_lot_activity(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_check_lot_activity() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE lot public.material_lots%ROWTYPE; claim numeric; state text;
        BEGIN
          SELECT * INTO lot FROM public.material_lots WHERE id=NEW.lot_id FOR UPDATE;
          SELECT status INTO state FROM public.material_reservations
            WHERE id=NEW.reservation_id AND shg_id=NEW.shg_id FOR UPDATE;
          SELECT remaining INTO claim FROM public.v_lot_claim_balance
            WHERE lot_id=NEW.lot_id AND reservation_id=NEW.reservation_id AND shg_id=NEW.shg_id;
          IF state IS DISTINCT FROM 'active' OR claim IS NULL OR NEW.quantity>claim THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Activity exceeds an active lot claim';
          END IF;
          IF NEW.kind='consume' AND
            (lot.status IS DISTINCT FROM 'verified' OR coalesce(lot.quality_status,'accepted')<>'accepted'
             OR lot.available_at>now() OR lot.expires_at<=now()) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Lot is not eligible for consumption';
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_check_production_evidence(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_check_production_evidence() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE capacity numeric; used numeric; parent_collection bigint;
        BEGIN
          IF TG_TABLE_NAME='production_collections' THEN
            SELECT quantity INTO capacity FROM public.production_reports WHERE id=NEW.report_id FOR UPDATE;
            SELECT coalesce(sum(quantity),0) INTO used FROM public.production_collections WHERE report_id=NEW.report_id;
            IF used+NEW.quantity>capacity THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Collection exceeds reported quantity'; END IF;
          ELSE
            SELECT quantity INTO capacity FROM public.production_collections WHERE id=NEW.collection_id FOR UPDATE;
            IF NEW.reinspection_of_id IS NULL THEN
              SELECT coalesce(sum(accepted+rejected+rework),0) INTO used FROM public.production_inspections
                WHERE collection_id=NEW.collection_id AND reinspection_of_id IS NULL;
            ELSE
              SELECT rework,collection_id INTO capacity,parent_collection FROM public.production_inspections WHERE id=NEW.reinspection_of_id;
              IF parent_collection IS DISTINCT FROM NEW.collection_id THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Reinspection must refer to the same collection';
              END IF;
              SELECT coalesce(sum(accepted+rejected+rework),0) INTO used FROM public.production_inspections
                WHERE reinspection_of_id=NEW.reinspection_of_id;
            END IF;
            IF used+NEW.accepted+NEW.rejected+NEW.rework>capacity THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Inspection exceeds eligible physical quantity';
            END IF;
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_claim_order_lot(bigint, bigint, bigint, numeric); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_claim_order_lot(p_order bigint, p_reservation bigint, p_lot bigint, p_quantity numeric) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); state text; material bigint;
        BEGIN
          PERFORM public.yf20_transaction_actor();
          IF p_quantity<=0 OR p_quantity<>round(p_quantity,4) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid claim quantity';
          END IF;
          SELECT status INTO state FROM public.orders WHERE id=p_order AND shg_id=scope FOR UPDATE;
          SELECT material_id INTO material FROM public.material_reservations
            WHERE id=p_reservation AND order_id=p_order AND shg_id=scope;
          IF state IS NULL OR state NOT IN ('confirmed','in_production') OR material IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid order or reservation for lot claiming';
          END IF;
          INSERT INTO public.material_lot_commitments(shg_id,reservation_id,material_id,lot_id,quantity)
            VALUES(scope,p_reservation,material,p_lot,p_quantity);
        END $$;


--
-- Name: yf20_compensation_member_guard(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_compensation_member_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE registered timestamptz;
        BEGIN
          SELECT p.recorded_at INTO registered FROM public.allocation_compensation_proposals p
           JOIN public.members m ON m.id=p.member_id AND m.shg_id=p.shg_id
           JOIN public.users u ON u.id=m.user_id AND u.shg_id=m.shg_id AND u.archived_at IS NULL
           WHERE p.id=NEW.proposal_id AND p.shg_id=NEW.shg_id
             AND m.id=NEW.member_id AND u.id=NEW.consented_by;
          IF registered IS NULL OR NEW.consented_at<registered OR NEW.consented_at>clock_timestamp() THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Consent requires the linked active member account after the proposal';
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_delivery_quantity_guard(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_delivery_quantity_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE cap numeric; shipped numeric;
        BEGIN
          IF TG_OP='DELETE' THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Delivery records must be retained';
          ELSIF TG_OP='UPDATE' THEN
            IF (to_jsonb(NEW)-'acknowledged_at') IS DISTINCT FROM (to_jsonb(OLD)-'acknowledged_at')
              OR (OLD.acknowledged_at IS NOT NULL AND NEW.acknowledged_at IS DISTINCT FROM OLD.acknowledged_at) THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Only first delivery acknowledgment is editable';
            END IF;
            RETURN NEW;
          END IF;
          SELECT i.quantity INTO cap FROM public.order_items i JOIN public.orders o ON o.id=i.order_id
             WHERE i.id=NEW.order_item_id AND i.order_id=NEW.order_id AND i.shg_id=NEW.shg_id
             AND o.status IN ('confirmed','in_production','ready','delivered') FOR UPDATE OF i;
          SELECT coalesce(sum(quantity),0) INTO shipped FROM public.order_item_deliveries WHERE order_item_id=NEW.order_item_id;
          IF cap IS NULL OR NEW.quantity+shipped>cap THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Delivery exceeds order item quantity or inactive order';
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_enqueue_event(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_enqueue_event() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
            INSERT INTO public.business_event_outbox(event_id,shg_id) VALUES (NEW.id,NEW.shg_id);
            RETURN NEW;
        END $$;


--
-- Name: yf20_finished_claim_guard(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_finished_claim_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE stock public.finished_stock_lots%ROWTYPE; committed numeric; parent_status text;
        BEGIN
          IF TG_OP='DELETE' THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Retain finished stock claims'; END IF;
          IF TG_OP='UPDATE' THEN
             SELECT coalesce(sum(quantity),0) INTO committed FROM public.order_item_deliveries WHERE finished_reservation_id=OLD.id;
             IF (to_jsonb(NEW)-'released_quantity') IS DISTINCT FROM (to_jsonb(OLD)-'released_quantity')
                OR NEW.released_quantity<OLD.released_quantity OR NEW.quantity-NEW.released_quantity<committed THEN
                  RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Cannot release dispatched stock or rewrite claim';
             END IF;
             RETURN NEW;
          END IF;
          SELECT o.status INTO parent_status FROM public.order_items i JOIN public.orders o ON o.id=i.order_id
             WHERE i.id=NEW.order_item_id AND i.shg_id=NEW.shg_id FOR SHARE OF o;
          IF parent_status IS NULL OR parent_status='cancelled' THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Cancelled or missing order cannot reserve finished stock';
          END IF;
          SELECT * INTO stock FROM public.finished_stock_lots WHERE id=NEW.lot_id AND shg_id=NEW.shg_id FOR UPDATE;
          SELECT coalesce(sum(quantity-released_quantity),0) INTO committed FROM public.finished_stock_reservations WHERE lot_id=NEW.lot_id;
          IF stock.id IS NULL OR stock.expires_at<=now() OR NEW.quantity>stock.quantity-committed
             OR NEW.released_quantity<>0 THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Finished stock is unavailable for reservation';
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_finished_dispatch_guard(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_finished_dispatch_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE cap numeric; expiry timestamptz; shipped numeric;
        BEGIN
          SELECT r.quantity-r.released_quantity,l.expires_at INTO cap,expiry
            FROM public.finished_stock_reservations r JOIN public.finished_stock_lots l ON l.id=r.lot_id
            WHERE r.id=NEW.finished_reservation_id AND r.shg_id=NEW.shg_id AND r.order_item_id=NEW.order_item_id
            FOR UPDATE OF r;
          SELECT coalesce(sum(quantity),0) INTO shipped FROM public.order_item_deliveries
            WHERE finished_reservation_id=NEW.finished_reservation_id;
          IF cap IS NULL OR expiry<=greatest(now(),NEW.dispatched_at) OR shipped+NEW.quantity>cap THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Dispatch requires sufficient reserved finished stock';
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_finished_stock_evidence(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_finished_stock_evidence() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
          IF NOT EXISTS (
             SELECT 1 FROM public.production_inspections i JOIN public.production_collections c ON c.id=i.collection_id
             JOIN public.production_reports r ON r.id=c.report_id
             JOIN public.work_allocations w ON w.id=r.allocation_id
             JOIN public.product_tasks t ON t.id=w.task_id
             WHERE i.id=NEW.inspection_id AND i.shg_id=NEW.shg_id AND i.accepted>=NEW.quantity
               AND t.is_final AND w.product_version_id=NEW.product_version_id
          ) THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Finished stock requires final accepted output'; END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_guard_agreed_compensation(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_agreed_compensation() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
            IF TG_OP='DELETE' THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Agreed allocations are retained; cancel instead';
            END IF;
            IF (OLD.member_id,OLD.task_id,OLD.order_item_id,OLD.pay_method,OLD.pay_rate,OLD.fixed_amount,
                OLD.assigned_qty,OLD.assigned_hours,OLD.pay_agreed_at,OLD.pay_agreed_note)
                IS DISTINCT FROM
               (NEW.member_id,NEW.task_id,NEW.order_item_id,NEW.pay_method,NEW.pay_rate,NEW.fixed_amount,
                NEW.assigned_qty,NEW.assigned_hours,NEW.pay_agreed_at,NEW.pay_agreed_note) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Agreed allocation compensation is immutable';
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf20_guard_claimed_reservation(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_claimed_reservation() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE held numeric; consumed numeric;
        BEGIN
          SELECT coalesce(sum(remaining),0) INTO held FROM public.v_lot_claim_balance WHERE reservation_id=OLD.id;
          SELECT qty_consumed INTO consumed FROM public.v_reservation_balance WHERE id=OLD.id;
          IF held>0 AND (NEW.status<>'active' OR NEW.qty_reserved-NEW.qty_released-consumed<held) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Release individual lot claims before closing the reservation';
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_guard_earning_evidence(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_earning_evidence() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM public.production_inspections i
                JOIN public.production_collections c ON c.id=i.collection_id AND c.shg_id=i.shg_id
                JOIN public.production_reports r ON r.id=c.report_id AND r.shg_id=c.shg_id
                WHERE i.id=NEW.evidence_inspection_id AND i.shg_id=NEW.shg_id
                    AND r.allocation_id=NEW.allocation_id AND i.accepted>0
            ) THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Verified accepted work evidence is required'; END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf20_guard_execution_evidence(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_execution_evidence() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE parent public.recovery_plans%ROWTYPE;
        BEGIN
            SELECT * INTO parent FROM public.recovery_plans
            WHERE id=NEW.plan_id AND shg_id=NEW.shg_id FOR UPDATE;
            IF NOT FOUND OR parent.status <> 'open'
                OR NEW.verified_fingerprint IS DISTINCT FROM parent.input_fingerprint
                OR NEW.verified_fingerprint IS DISTINCT FROM public.yf20_recovery_fingerprint(NEW.shg_id,parent.order_id)
                OR NOT EXISTS (SELECT 1 FROM public.recovery_candidates
                    WHERE id=NEW.candidate_id AND plan_id=NEW.plan_id AND shg_id=NEW.shg_id
                    AND feasibility <> 'infeasible') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Recovery evidence requires a current feasible candidate';
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf20_guard_finished_cancellation(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_finished_cancellation() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
          IF NEW.status='cancelled' AND OLD.status<>'cancelled' AND EXISTS (
             SELECT 1 FROM public.finished_stock_reservations r JOIN public.order_items i ON i.id=r.order_item_id
             WHERE i.order_id=NEW.id AND r.quantity-r.released_quantity>0
          ) THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Reconcile finished stock commitments before cancellation'; END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_guard_legacy_member_payment(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_legacy_member_payment() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
            IF TG_OP='INSERT' THEN
                IF NEW.party <> 'member' THEN RETURN NEW; END IF;
            ELSIF TG_OP='UPDATE' THEN
                IF OLD.party <> 'member' AND NEW.party <> 'member' THEN RETURN NEW; END IF;
            ELSIF OLD.party <> 'member' THEN RETURN OLD;
            END IF;
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Legacy member payments are read-only';
        END $$;


--
-- Name: yf20_guard_lot_commitment(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_lot_commitment() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE lot public.material_lots%ROWTYPE; res public.material_reservations%ROWTYPE;
                available numeric; lot_held numeric; reservation_held numeric;
        BEGIN
          SELECT * INTO lot FROM public.material_lots WHERE id=NEW.lot_id FOR UPDATE;
          SELECT * INTO res FROM public.material_reservations WHERE id=NEW.reservation_id FOR UPDATE;
          IF lot.id IS NULL OR res.id IS NULL OR lot.shg_id<>NEW.shg_id OR res.shg_id<>NEW.shg_id
             OR lot.material_id<>NEW.material_id OR res.material_id<>NEW.material_id THEN
              RAISE EXCEPTION USING ERRCODE='23503', MESSAGE='Invalid lot and reservation scope';
          END IF;
          IF res.status<>'active' OR lot.status<>'verified' OR lot.available_at>least(now(),res.needed_from)
             OR lot.quality_status IN ('rejected','pending')
             OR (lot.expires_at IS NOT NULL AND lot.expires_at<=greatest(now(),coalesce(res.needed_until,res.needed_from)))
             OR (res.lot_id IS NOT NULL AND res.lot_id<>lot.id) THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Lot is not eligible for this reservation';
          END IF;
          SELECT balance INTO available FROM public.v_lot_balance WHERE id=lot.id;
          SELECT coalesce(sum(c.remaining),0) INTO lot_held FROM public.v_lot_claim_balance c
            JOIN public.material_reservations r ON r.id=c.reservation_id WHERE c.lot_id=lot.id AND r.status='active';
          SELECT coalesce(sum(remaining),0) INTO reservation_held FROM public.v_lot_claim_balance WHERE reservation_id=res.id;
          IF lot_held+NEW.quantity>available OR reservation_held+NEW.quantity>
                (SELECT remaining FROM public.v_reservation_balance WHERE id=res.id) THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Commitment exceeds balance or reserved quantity';
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_guard_order_line_delete(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_order_line_delete() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE order_status text;
        BEGIN
            SELECT status INTO order_status FROM public.orders
                WHERE id=OLD.order_id AND shg_id=OLD.shg_id FOR UPDATE;
            IF OLD.is_legacy_line OR order_status IS DISTINCT FROM 'draft' THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Only supplemental draft items can be removed';
            END IF;
            RETURN OLD;
        END $$;


--
-- Name: yf20_guard_order_release(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_order_release() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE state text;
        BEGIN
          IF TG_TABLE_NAME='orders' THEN
            IF NEW.status='cancelled' AND OLD.status<>'cancelled' AND
               (EXISTS(SELECT 1 FROM public.material_reservations WHERE order_id=NEW.id AND status='active')
                OR EXISTS(SELECT 1 FROM public.work_allocations WHERE order_id=NEW.id AND status<>'cancelled')) THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Release order commitments before cancellation';
            END IF;
          ELSE
            SELECT status INTO state FROM public.orders WHERE id=NEW.order_id AND shg_id=NEW.shg_id FOR SHARE;
            IF state='cancelled' THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Cancelled orders cannot acquire commitments';
            END IF;
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_guard_payout_proposal(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_payout_proposal() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE quorum integer; threshold numeric; votes integer; yes_votes integer;
        BEGIN
            IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND OLD.approved_at IS NOT NULL) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payout proposal history is immutable';
            END IF;
            IF TG_OP='UPDATE' AND (NEW.id,NEW.shg_id,NEW.policy_version,NEW.proposed_by,NEW.proposed_at)
                IS DISTINCT FROM (OLD.id,OLD.shg_id,OLD.policy_version,OLD.proposed_by,OLD.proposed_at) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payout proposal identity and policy are immutable';
            END IF;
            IF NEW.approved_at IS NULL THEN RETURN NEW; END IF;
            IF TG_OP='INSERT' THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payout needs recorded votes'; END IF;
            SELECT minimum_voters,minimum_yes_fraction INTO quorum,threshold FROM public.financial_policies
                WHERE shg_id=NEW.shg_id AND version=NEW.policy_version;
            SELECT count(*),count(*) FILTER(WHERE approves) INTO votes,yes_votes FROM public.payout_votes WHERE proposal_id=NEW.id;
            IF quorum IS NULL OR votes<quorum OR yes_votes < votes*threshold
               OR NOT EXISTS (SELECT 1 FROM public.payout_items WHERE proposal_id=NEW.id) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Configured payout approval requirements are unmet';
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf20_guard_payout_snapshot(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_payout_snapshot() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE approved timestamptz; evidence_amount numeric;
        BEGIN
            SELECT approved_at INTO approved FROM public.payout_proposals
                WHERE id=NEW.proposal_id AND shg_id=NEW.shg_id FOR UPDATE;
            IF approved IS NOT NULL THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Approved payout snapshots are frozen'; END IF;
            IF TG_TABLE_NAME='payout_items' AND to_jsonb(NEW)->>'earning_id' IS NOT NULL THEN
                SELECT amount INTO evidence_amount FROM public.verified_member_earnings
                    WHERE id=(to_jsonb(NEW)->>'earning_id')::bigint;
                IF (to_jsonb(NEW)->>'amount')::numeric > evidence_amount THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payout exceeds verified earning';
                END IF;
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf20_guard_payout_transaction(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_payout_transaction() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE approved timestamptz; cap numeric; net numeric; original public.payout_transactions%ROWTYPE;
        BEGIN
            SELECT item.amount,proposal.approved_at INTO cap,approved
                FROM public.payout_items item JOIN public.payout_proposals proposal ON proposal.id=item.proposal_id
                WHERE item.id=NEW.payout_item_id AND item.shg_id=NEW.shg_id FOR UPDATE OF item;
            IF approved IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Collective approval is required'; END IF;
            IF NEW.reverses_id IS NOT NULL THEN
                SELECT * INTO original FROM public.payout_transactions WHERE id=NEW.reverses_id
                    AND shg_id=NEW.shg_id AND payout_item_id=NEW.payout_item_id;
                IF NOT FOUND OR original.reverses_id IS NOT NULL OR original.amount<>NEW.amount
                    OR original.method<>NEW.method OR original.occurred_at>NEW.occurred_at THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid payment reversal';
                END IF;
            ELSE
                SELECT coalesce(sum(CASE WHEN reverses_id IS NULL THEN amount ELSE -amount END),0) INTO net
                    FROM public.payout_transactions WHERE payout_item_id=NEW.payout_item_id;
                IF net+NEW.amount>cap THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payment exceeds approved balance'; END IF;
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf20_guard_recovery_cutover(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_recovery_cutover() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
            IF NEW.status='approved' AND (TG_OP='INSERT' OR OLD.status IS DISTINCT FROM 'approved') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Recovery approval requires server-side revalidation and atomic application';
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf20_guard_report_quantity(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_guard_report_quantity() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE cap numeric; reported numeric; legacy numeric;
        BEGIN
            IF NEW.business_event_key LIKE 'legacy:%' THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Legacy event keys are reserved';
            END IF;
            SELECT assigned_qty INTO cap FROM public.work_allocations
              WHERE id=NEW.allocation_id AND shg_id=NEW.shg_id AND status<>'cancelled' FOR UPDATE;
            SELECT coalesce(sum(quantity),0) INTO reported FROM public.production_reports
              WHERE allocation_id=NEW.allocation_id;
            SELECT coalesce(sum(reported_qty),0) INTO legacy FROM public.production_events
              WHERE allocation_id=NEW.allocation_id AND voided_at IS NULL AND rework_of_id IS NULL;
            IF legacy>0 THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Use one evidence workflow per allocation';
            END IF;
            IF cap IS NULL OR cap <= reported THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='No remaining reportable allocation quantity';
            END IF;
            IF NEW.report_mode='complete' THEN NEW.quantity := cap-reported; END IF;
            IF NEW.quantity > cap-reported THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Report exceeds remaining allocation quantity';
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf20_inherit_tenant(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_inherit_tenant() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $_$
        DECLARE scope_id bigint;
        BEGIN
            EXECUTE format('SELECT shg_id FROM public.%I WHERE id = $1', TG_ARGV[1])
                INTO scope_id USING (to_jsonb(NEW)->>TG_ARGV[0])::bigint;
            IF scope_id IS NULL OR (NEW.shg_id IS NOT NULL AND NEW.shg_id <> scope_id) THEN
                RAISE EXCEPTION USING ERRCODE='23503', MESSAGE='Invalid parent SHG scope';
            END IF;
            NEW.shg_id := scope_id;
            RETURN NEW;
        END $_$;


--
-- Name: yf20_move_lot(bigint, bigint, bigint, text, bigint, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_move_lot(p_lot bigint, p_source bigint, p_target bigint, p_action text, p_order bigint, p_reason text) RETURNS numeric
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
            lot public.material_lots%ROWTYPE; source public.stock_locations%ROWTYPE;
            target public.stock_locations%ROWTYPE; state text; balance numeric; has_claim boolean;
        BEGIN
            IF p_action NOT IN ('transfer','handover','return') OR p_source=p_target OR btrim(p_reason)='' THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid custody action';
            END IF;
            IF p_order IS NOT NULL THEN
              SELECT status INTO state FROM public.orders WHERE id=p_order AND shg_id=scope FOR UPDATE;
              IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23503', MESSAGE='Unknown order'; END IF;
            END IF;
            SELECT * INTO lot FROM public.material_lots WHERE id=p_lot AND shg_id=scope FOR UPDATE;
            SELECT * INTO source FROM public.stock_locations WHERE id=p_source AND shg_id=scope;
            SELECT * INTO target FROM public.stock_locations WHERE id=p_target AND shg_id=scope;
            IF lot.id IS NULL OR lot.status<>'verified' OR lot.location_id IS DISTINCT FROM p_source
               OR source.id IS NULL OR target.id IS NULL THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Lot or stock location changed';
            END IF;
            SELECT b.balance INTO balance FROM public.v_lot_balance b WHERE id=lot.id;
            IF balance<=0 THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='No physical stock to move'; END IF;
            IF EXISTS(SELECT 1 FROM public.v_lot_claim_balance c JOIN public.material_reservations r
                       ON r.id=c.reservation_id WHERE c.lot_id=p_lot AND c.remaining>0 AND r.status='active'
                       AND r.order_id IS DISTINCT FROM p_order)
                OR EXISTS(SELECT 1 FROM public.material_reservations r WHERE r.lot_id=p_lot AND r.status='active'
                       AND r.order_id IS DISTINCT FROM p_order) THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Lot is committed to another order';
            END IF;
            SELECT EXISTS(SELECT 1 FROM public.v_lot_claim_balance c JOIN public.material_reservations r
                       ON r.id=c.reservation_id WHERE c.lot_id=p_lot AND c.remaining>0 AND r.status='active')
              OR EXISTS(SELECT 1 FROM public.material_reservations r WHERE r.lot_id=p_lot AND r.status='active')
              INTO has_claim;
            IF p_action='handover' THEN
              IF source.kind='member_home' OR target.kind<>'member_home' OR p_order IS NULL
                 OR state NOT IN ('confirmed','in_production') OR NOT has_claim
                 OR coalesce(lot.quality_status,'accepted')<>'accepted' OR lot.available_at>now() OR lot.expires_at<=now()
                 OR NOT EXISTS(SELECT 1 FROM public.work_allocations WHERE order_id=p_order AND shg_id=scope
                    AND member_id=target.member_id AND status IN ('planned','active')) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Handover requires an eligible lot and a matching allocation';
              END IF;
            ELSIF p_action='return' THEN
              IF source.kind<>'member_home' OR target.kind='member_home' THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Return must move stock from member custody';
              END IF;
            ELSIF source.kind='member_home' OR target.kind='member_home' OR has_claim THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Transfer requires uncommitted stock outside member custody';
            END IF;
            UPDATE public.material_lots SET location_id=p_target WHERE id=p_lot AND shg_id=scope;
            PERFORM public.log_audit(scope,p_order,actor,'inventory.'||p_action,'material_lot',p_lot,NULL,p_reason,
                  jsonb_build_object('locationId',p_source,'quantity',balance),
                  jsonb_build_object('locationId',p_target,'quantity',balance));
            RETURN balance;
        END $$;


--
-- Name: yf20_order_lot_activity(bigint, bigint, bigint, text, numeric, text, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_order_lot_activity(p_order bigint, p_reservation bigint, p_lot bigint, p_kind text, p_quantity numeric, p_event text, p_reason text) RETURNS bigint
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                order_state text; result bigint; previous public.material_lot_activity%ROWTYPE;
        BEGIN
          IF p_kind NOT IN ('consume','damage') OR p_quantity<=0
             OR p_quantity<>round(p_quantity,4) OR btrim(p_event)='' OR btrim(p_reason)='' THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid material activity';
          END IF;
          SELECT status INTO order_state FROM public.orders WHERE id=p_order AND shg_id=scope FOR UPDATE;
          IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM public.material_reservations
                          WHERE id=p_reservation AND order_id=p_order AND shg_id=scope) THEN
            RAISE EXCEPTION USING ERRCODE='23503', MESSAGE='Reservation is outside this order';
          END IF;
          SELECT * INTO previous FROM public.material_lot_activity WHERE shg_id=scope AND event_key=p_event;
          IF FOUND THEN
            IF (previous.reservation_id,previous.lot_id,previous.kind,previous.quantity,previous.actor_id,previous.reason)
                IS DISTINCT FROM (p_reservation,p_lot,p_kind,p_quantity,actor,p_reason) THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Material event key already has different input';
            END IF;
            RETURN previous.id;
          END IF;
          IF order_state NOT IN ('confirmed','in_production') THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Order cannot post material activity';
          END IF;
          INSERT INTO public.material_lot_activity(shg_id,reservation_id,lot_id,kind,quantity,actor_id,event_key,reason)
            VALUES(scope,p_reservation,p_lot,p_kind,p_quantity,actor,p_event,p_reason) RETURNING id INTO result;
          RETURN result;
        END $$;


--
-- Name: yf20_post_lot_activity(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_post_lot_activity() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
          IF NEW.kind='release' THEN
            UPDATE public.material_reservations SET qty_released=qty_released+NEW.quantity
              WHERE id=NEW.reservation_id AND shg_id=NEW.shg_id;
          ELSE
            INSERT INTO public.inventory_movements(shg_id,lot_id,reservation_id,type,qty_delta,reason,
                                                   created_by,claim_activity_id)
            VALUES(NEW.shg_id,NEW.lot_id,NEW.reservation_id,CASE WHEN NEW.kind='damage' THEN 'waste' ELSE 'consume' END,
                   -NEW.quantity,NEW.reason,NEW.actor_id,NEW.id);
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_prevent_mixed_evidence(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_prevent_mixed_evidence() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
            PERFORM 1 FROM public.work_allocations WHERE id=NEW.allocation_id FOR UPDATE;
            IF EXISTS(SELECT 1 FROM public.production_reports WHERE allocation_id=NEW.allocation_id) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Use one evidence workflow per allocation';
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf20_protect_lot_commitments(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_protect_lot_commitments() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE held numeric; balance numeric; activity public.material_lot_activity%ROWTYPE;
        BEGIN
          PERFORM 1 FROM public.material_lots WHERE id=NEW.lot_id FOR UPDATE;
          IF NEW.claim_activity_id IS NOT NULL THEN
            SELECT * INTO activity FROM public.material_lot_activity WHERE id=NEW.claim_activity_id;
            IF NOT FOUND OR (NEW.shg_id,NEW.reservation_id,NEW.lot_id,NEW.qty_delta,NEW.created_by,NEW.type)
                 IS DISTINCT FROM
                 (activity.shg_id,activity.reservation_id,activity.lot_id,-activity.quantity,activity.actor_id,
                    CASE WHEN activity.kind='damage' THEN 'waste' ELSE 'consume' END)
               OR activity.kind='release' THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Mismatch between stock movement and claim activity';
            END IF;
          ELSIF EXISTS(SELECT 1 FROM public.material_lot_commitments
                WHERE lot_id=NEW.lot_id AND reservation_id=NEW.reservation_id)
             OR EXISTS(SELECT 1 FROM public.inventory_movements WHERE id=NEW.reverses_id AND claim_activity_id IS NOT NULL) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Use the lot claim workflow for this movement';
          END IF;
          IF NEW.qty_delta>=0 THEN RETURN NEW; END IF;
          SELECT coalesce(sum(c.remaining),0) INTO held FROM public.v_lot_claim_balance c
            JOIN public.material_reservations r ON r.id=c.reservation_id
            WHERE c.lot_id=NEW.lot_id AND r.status='active';
          SELECT v.balance INTO balance FROM public.v_lot_balance v WHERE v.id=NEW.lot_id;
          IF held>0 AND balance+NEW.qty_delta<held THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Movement would consume committed stock';
          END IF;
          RETURN NEW;
        END $$;


--
-- Name: yf20_receipt_quantity(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_receipt_quantity() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE lot public.material_lots%ROWTYPE; ordered numeric; already_received numeric;
        BEGIN
            SELECT * INTO lot FROM public.material_lots WHERE id=NEW.lot_id AND shg_id=NEW.shg_id FOR UPDATE;
            SELECT quantity INTO ordered FROM public.procurement_lines
                WHERE id=NEW.purchase_line_id AND shg_id=NEW.shg_id FOR UPDATE;
            IF lot.status IS DISTINCT FROM 'verified' OR lot.qty_received IS NULL OR lot.qty_received<=0
               OR lot.verified_by IS DISTINCT FROM NEW.verified_by THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Receipt requires a physically verified lot';
            END IF;
            SELECT coalesce(sum(received_quantity),0) INTO already_received FROM public.procurement_receipts
                WHERE purchase_line_id=NEW.purchase_line_id;
            IF already_received+lot.qty_received>ordered THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Receipt exceeds ordered quantity';
            END IF;
            NEW.received_quantity := lot.qty_received;
            RETURN NEW;
        END $$;


--
-- Name: yf20_recovery_fingerprint(bigint, bigint); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_recovery_fingerprint(p_shg bigint, p_order bigint) RETURNS text
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'public'
    SET "TimeZone" TO 'UTC'
    AS $$
          SELECT encode(sha256(convert_to(jsonb_build_object('version',1,'order',p_order,
                     'resources',(SELECT jsonb_object_agg(name,entries) FROM (SELECT 'orders',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.orders WHERE shg_id=p_shg) x) s UNION ALL SELECT 'order_items',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.order_items WHERE shg_id=p_shg) x) s UNION ALL SELECT 'order_quote_revisions',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.order_quote_revisions WHERE shg_id=p_shg) x) s UNION ALL SELECT 'product_versions',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.product_versions WHERE shg_id=p_shg) x) s UNION ALL SELECT 'bom_items',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.bom_items WHERE shg_id=p_shg) x) s UNION ALL SELECT 'work_allocations',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.work_allocations WHERE shg_id=p_shg) x) s UNION ALL SELECT 'member_availability',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.member_availability WHERE shg_id=p_shg) x) s UNION ALL SELECT 'worker_memberships',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.worker_memberships WHERE shg_id=p_shg) x) s UNION ALL SELECT 'worker_daily_participation',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.worker_daily_participation WHERE shg_id=p_shg) x) s UNION ALL SELECT 'material_lots',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.material_lots WHERE shg_id=p_shg) x) s UNION ALL SELECT 'material_reservations',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.material_reservations WHERE shg_id=p_shg) x) s UNION ALL SELECT 'material_lot_commitments',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.material_lot_commitments WHERE shg_id=p_shg) x) s UNION ALL SELECT 'material_lot_activity',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.material_lot_activity WHERE shg_id=p_shg) x) s UNION ALL SELECT 'inventory_movements',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.inventory_movements WHERE shg_id=p_shg) x) s UNION ALL SELECT 'equipment',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.equipment WHERE shg_id=p_shg) x) s UNION ALL SELECT 'equipment_reservations',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.equipment_reservations WHERE shg_id=p_shg) x) s UNION ALL SELECT 'stock_locations',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.stock_locations WHERE shg_id=p_shg) x) s UNION ALL SELECT 'financial_policies',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.financial_policies WHERE shg_id=p_shg) x) s UNION ALL SELECT 'payout_proposals',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.payout_proposals WHERE shg_id=p_shg) x) s UNION ALL SELECT 'payout_votes',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.payout_votes WHERE shg_id=p_shg) x) s UNION ALL SELECT 'payout_eligible_members',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.payout_eligible_members WHERE shg_id=p_shg) x) s UNION ALL SELECT 'payout_items',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.payout_items WHERE shg_id=p_shg) x) s UNION ALL SELECT 'payout_transactions',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.payout_transactions WHERE shg_id=p_shg) x) s UNION ALL SELECT 'payments',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.payments WHERE shg_id=p_shg) x) s UNION ALL SELECT 'verified_member_earnings',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.verified_member_earnings WHERE shg_id=p_shg) x) s UNION ALL SELECT 'disruption_events',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.disruption_events WHERE shg_id=p_shg) x) s UNION ALL SELECT 'procurement_lines',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.procurement_lines WHERE shg_id=p_shg) x) s UNION ALL SELECT 'procurement_receipts',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT * FROM public.procurement_receipts WHERE shg_id=p_shg) x) s UNION ALL SELECT 'settings',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT settings_revision,settings,timezone,working_hours_per_day FROM public.shgs WHERE id=p_shg) x) s UNION ALL SELECT 'member_eligibility',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT id,work_mode,archived_at FROM public.members WHERE shg_id=p_shg) x) s UNION ALL SELECT 'member_skills',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT k.* FROM public.member_skills k JOIN public.members m ON m.id=k.member_id WHERE m.shg_id=p_shg) x) s UNION ALL SELECT 'product_tasks',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT t.* FROM public.product_tasks t JOIN public.product_versions v
                        ON v.id=t.product_version_id WHERE v.shg_id=p_shg) x) s UNION ALL SELECT 'cross_group_busy',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM (SELECT p.worker_id,p.work_date,p.state,p.confirmed_minutes
                           FROM public.worker_daily_participation p
                           WHERE EXISTS(SELECT 1 FROM public.worker_memberships m
                                        WHERE m.worker_id=p.worker_id AND m.shg_id=p_shg)) x) s) AS resource(name,entries)))::text,
                     'UTF8')),'hex')
          WHERE EXISTS(SELECT 1 FROM public.orders WHERE id=p_order AND shg_id=p_shg)
        $$;


--
-- Name: yf20_register_financial_evidence(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_register_financial_evidence() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE evidence text; previous text;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Financial records with evidence must be preserved';
            END IF;
            evidence := nullif(lower(btrim(to_jsonb(NEW)->>TG_ARGV[0])), '');
            IF TG_OP = 'UPDATE' THEN
                previous := nullif(lower(btrim(to_jsonb(OLD)->>TG_ARGV[0])), '');
                IF previous IS NOT NULL AND
                   (previous IS DISTINCT FROM evidence OR OLD.shg_id <> NEW.shg_id OR OLD.id <> NEW.id) THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Financial evidence identity is immutable';
                END IF;
                IF previous IS NOT DISTINCT FROM evidence THEN RETURN NEW; END IF;
            END IF;
            IF evidence IS NOT NULL THEN
                INSERT INTO public.financial_evidence_keys(shg_id,evidence_key,source,source_id)
                VALUES (NEW.shg_id, evidence, TG_TABLE_NAME, NEW.id);
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf20_settings_record(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_settings_record() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
            IF TG_OP='INSERT' OR NEW.settings_revision<>OLD.settings_revision THEN
                INSERT INTO public.shg_settings_revisions(shg_id,revision,snapshot)
                    VALUES(NEW.id,NEW.settings_revision,to_jsonb(NEW));
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf20_settings_version(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_settings_version() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
            IF TG_OP='INSERT' THEN
                NEW.settings_revision := 1;
            ELSIF (to_jsonb(NEW)-'updated_at'-'settings_revision') IS DISTINCT FROM
                  (to_jsonb(OLD)-'updated_at'-'settings_revision') THEN
                NEW.settings_revision := OLD.settings_revision+1;
            ELSE
                NEW.settings_revision := OLD.settings_revision;
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf20_tenant_id(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_tenant_id() RETURNS bigint
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
            SELECT nullif(current_setting('yuktiflow.shg_id',true),'')::bigint
          $$;


--
-- Name: yf20_transaction_actor(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf20_transaction_actor() RETURNS bigint
    LANGUAGE plpgsql STABLE
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        DECLARE actor bigint := nullif(current_setting('yuktiflow.actor_id',true),'')::bigint;
        BEGIN
          IF NOT EXISTS(SELECT 1 FROM public.users WHERE id=actor AND shg_id=public.yf20_tenant_id()
                         AND role='coordinator' AND archived_at IS NULL) THEN
            RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Active scoped coordinator required';
          END IF;
          RETURN actor;
        END $$;


--
-- Name: yf21_compensation_decision(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf21_compensation_decision() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
            IF TG_TABLE_NAME='payout_proposals' THEN
                IF NEW.compensation_proposal_id IS DISTINCT FROM OLD.compensation_proposal_id THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Collective vote subject is immutable';
                END IF;
            ELSIF NOT EXISTS (
                SELECT 1 FROM public.payout_proposals p
                WHERE p.id=NEW.collective_proposal_id AND p.shg_id=NEW.shg_id
                  AND p.compensation_proposal_id=NEW.proposal_id
                  AND p.approved_at IS NOT NULL AND p.approved_at<=NEW.authorized_at
                  AND p.resolution_reference=NEW.approval_reference
            ) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Adjustment requires a collective decision for this proposal';
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf21_freeze_consented_candidate(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf21_freeze_consented_candidate() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
            IF TG_TABLE_NAME='recovery_candidate_consents' THEN
                PERFORM 1 FROM public.recovery_candidates
                    WHERE id=NEW.candidate_id AND plan_id=NEW.plan_id AND shg_id=NEW.shg_id FOR UPDATE;
            ELSIF EXISTS (
                SELECT 1 FROM public.recovery_candidate_consents WHERE candidate_id=OLD.id
            ) AND (to_jsonb(NEW)-'updated_at'-'is_approved') IS DISTINCT FROM
                  (to_jsonb(OLD)-'updated_at'-'is_approved') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Consented recovery candidate is immutable';
            END IF;
            RETURN NEW;
        END $$;


--
-- Name: yf21_recovery_execution_links(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.yf21_recovery_execution_links() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM public.recovery_candidate_consents c
                JOIN public.recovery_plans p ON p.id=c.plan_id AND p.shg_id=c.shg_id
                JOIN public.business_events e ON e.id=NEW.execution_event_id
                    AND e.shg_id=p.shg_id AND e.order_id=p.order_id
                    AND e.actor_id=NEW.approved_by AND e.event_type='recovery.executed'
                WHERE c.id=NEW.consent_id AND c.candidate_id=NEW.candidate_id
                    AND c.plan_id=NEW.plan_id AND c.shg_id=NEW.shg_id
                    AND c.evidence_ref=NEW.confirmation_reference AND c.recorded_at<=NEW.executed_at AND e.occurred_at=NEW.executed_at
                    AND e.payload->'candidate_id'=to_jsonb(NEW.candidate_id)
                    AND e.payload->'plan_id'=to_jsonb(NEW.plan_id)
                    AND e.payload->>'fingerprint'=NEW.verified_fingerprint
            ) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Recovery evidence requires matching consent and execution event';
            END IF;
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
-- Name: allocation_compensation_proposals; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.allocation_compensation_proposals (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    allocation_id bigint NOT NULL,
    member_id bigint NOT NULL,
    proposed_by bigint NOT NULL,
    reason text NOT NULL,
    proposed_method text NOT NULL,
    proposed_rate numeric(12,4) NOT NULL,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT allocation_compensation_proposals_proposed_method_check CHECK ((proposed_method = ANY (ARRAY['unit'::text, 'hour'::text, 'task'::text, 'agreed'::text]))),
    CONSTRAINT allocation_compensation_proposals_proposed_rate_check CHECK ((proposed_rate >= (0)::numeric)),
    CONSTRAINT allocation_compensation_proposals_reason_check CHECK ((btrim(reason) <> ''::text))
);


--
-- Name: allocation_compensation_proposals_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.allocation_compensation_proposals ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.allocation_compensation_proposals_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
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
-- Name: business_event_outbox; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.business_event_outbox (
    event_id bigint NOT NULL,
    shg_id bigint NOT NULL,
    published_at timestamp with time zone,
    attempts integer DEFAULT 0 NOT NULL,
    CONSTRAINT business_event_outbox_attempts_check CHECK ((attempts >= 0))
);


--
-- Name: business_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.business_events (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    event_type text NOT NULL,
    occurred_at timestamp with time zone DEFAULT now() NOT NULL,
    order_id bigint,
    actor_id bigint,
    deduplication_key text NOT NULL,
    payload jsonb NOT NULL,
    CONSTRAINT business_events_deduplication_key_check CHECK ((btrim(deduplication_key) <> ''::text)),
    CONSTRAINT business_events_event_type_check CHECK ((btrim(event_type) <> ''::text)),
    CONSTRAINT business_events_payload_check CHECK ((jsonb_typeof(payload) = 'object'::text))
);


--
-- Name: business_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.business_events ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.business_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: cash_commitments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.cash_commitments (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    amount numeric(16,2) NOT NULL,
    recorded_by bigint NOT NULL,
    evidence_ref text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT cash_commitments_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT cash_commitments_evidence_ref_check CHECK ((btrim(evidence_ref) <> ''::text))
);


--
-- Name: cash_commitments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.cash_commitments ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.cash_commitments_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: cash_entries; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.cash_entries (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    kind text NOT NULL,
    amount numeric(16,2) NOT NULL,
    order_id bigint,
    commitment_id bigint,
    reverses_id bigint,
    verified_by bigint NOT NULL,
    verified_at timestamp with time zone DEFAULT now() NOT NULL,
    evidence_ref text NOT NULL,
    CONSTRAINT cash_entries_check CHECK (((amount >= (0)::numeric) AND ((amount > (0)::numeric) OR (kind = 'opening'::text)))),
    CONSTRAINT cash_entries_check1 CHECK (((kind = ANY (ARRAY['customer_advance'::text, 'customer_receipt'::text])) = (order_id IS NOT NULL))),
    CONSTRAINT cash_entries_check2 CHECK (((kind = 'expense_payment'::text) = (commitment_id IS NOT NULL))),
    CONSTRAINT cash_entries_check3 CHECK ((reverses_id IS DISTINCT FROM id)),
    CONSTRAINT cash_entries_check4 CHECK (((kind <> 'opening'::text) OR (reverses_id IS NULL))),
    CONSTRAINT cash_entries_evidence_ref_check CHECK ((btrim(evidence_ref) <> ''::text)),
    CONSTRAINT cash_entries_kind_check CHECK ((kind = ANY (ARRAY['opening'::text, 'customer_advance'::text, 'customer_receipt'::text, 'expense_payment'::text])))
);


--
-- Name: cash_entries_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.cash_entries ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.cash_entries_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: compensation_adjustment_authorizations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.compensation_adjustment_authorizations (
    proposal_id bigint NOT NULL,
    shg_id bigint NOT NULL,
    member_id bigint NOT NULL,
    authorized_by bigint NOT NULL,
    authorized_at timestamp with time zone DEFAULT now() NOT NULL,
    approval_reference text NOT NULL,
    collective_proposal_id bigint,
    CONSTRAINT compensation_adjustment_authorizations_approval_reference_check CHECK ((btrim(approval_reference) <> ''::text))
);


--
-- Name: compensation_member_consents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.compensation_member_consents (
    proposal_id bigint NOT NULL,
    shg_id bigint NOT NULL,
    member_id bigint NOT NULL,
    consented_by bigint NOT NULL,
    consented_at timestamp with time zone DEFAULT now() NOT NULL,
    evidence_ref text NOT NULL,
    CONSTRAINT compensation_member_consents_evidence_ref_check CHECK ((btrim(evidence_ref) <> ''::text))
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
-- Name: equipment; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.equipment (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    location_id bigint NOT NULL,
    name text NOT NULL,
    CONSTRAINT equipment_name_check CHECK ((btrim(name) <> ''::text))
);


--
-- Name: equipment_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.equipment ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.equipment_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: equipment_reservations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.equipment_reservations (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    equipment_id bigint NOT NULL,
    batch_id bigint NOT NULL,
    order_item_id bigint NOT NULL,
    product_version_id bigint NOT NULL,
    starts_at timestamp with time zone NOT NULL,
    ends_at timestamp with time zone NOT NULL,
    cancelled_at timestamp with time zone,
    CONSTRAINT equipment_reservations_check CHECK ((ends_at > starts_at))
);


--
-- Name: equipment_reservations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.equipment_reservations ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.equipment_reservations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: financial_evidence_keys; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.financial_evidence_keys (
    shg_id bigint NOT NULL,
    evidence_key text NOT NULL,
    source text NOT NULL,
    source_id bigint NOT NULL,
    CONSTRAINT financial_evidence_keys_evidence_key_check CHECK ((evidence_key <> ''::text)),
    CONSTRAINT financial_evidence_keys_source_check CHECK ((source = ANY (ARRAY['cash_entries'::text, 'payout_transactions'::text, 'payments'::text])))
);


--
-- Name: financial_policies; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.financial_policies (
    shg_id bigint NOT NULL,
    version integer NOT NULL,
    pricing_method text,
    profit_target numeric(12,6),
    minimum_voters integer,
    minimum_yes_fraction numeric(7,6),
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT financial_policies_check CHECK (((profit_target >= (0)::numeric) AND ((pricing_method <> 'margin'::text) OR (profit_target < (1)::numeric)))),
    CONSTRAINT financial_policies_check1 CHECK (((minimum_voters IS NULL) = (minimum_yes_fraction IS NULL))),
    CONSTRAINT financial_policies_check2 CHECK (((pricing_method IS NULL) = (profit_target IS NULL))),
    CONSTRAINT financial_policies_minimum_voters_check CHECK ((minimum_voters > 0)),
    CONSTRAINT financial_policies_minimum_yes_fraction_check CHECK (((minimum_yes_fraction > (0)::numeric) AND (minimum_yes_fraction <= (1)::numeric))),
    CONSTRAINT financial_policies_pricing_method_check CHECK ((pricing_method = ANY (ARRAY['margin'::text, 'markup'::text]))),
    CONSTRAINT financial_policies_version_check CHECK ((version > 0))
);


--
-- Name: finished_stock_lots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.finished_stock_lots (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    product_version_id bigint NOT NULL,
    inspection_id bigint NOT NULL,
    location_id bigint NOT NULL,
    quantity numeric(14,3) NOT NULL,
    expires_at timestamp with time zone,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT finished_stock_lots_check CHECK ((expires_at > recorded_at)),
    CONSTRAINT finished_stock_lots_quantity_check CHECK ((quantity > (0)::numeric))
);


--
-- Name: finished_stock_lots_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.finished_stock_lots ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.finished_stock_lots_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: finished_stock_reservations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.finished_stock_reservations (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    order_item_id bigint NOT NULL,
    product_version_id bigint NOT NULL,
    lot_id bigint NOT NULL,
    quantity numeric(14,3) NOT NULL,
    released_quantity numeric(14,3) DEFAULT 0 NOT NULL,
    CONSTRAINT finished_stock_reservations_check CHECK (((released_quantity >= (0)::numeric) AND (released_quantity <= quantity))),
    CONSTRAINT finished_stock_reservations_quantity_check CHECK ((quantity > (0)::numeric))
);


--
-- Name: finished_stock_reservations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.finished_stock_reservations ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.finished_stock_reservations_id_seq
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
    shg_id bigint NOT NULL,
    claim_activity_id bigint,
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
-- Name: material_lot_activity; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.material_lot_activity (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    reservation_id bigint NOT NULL,
    lot_id bigint NOT NULL,
    kind text NOT NULL,
    quantity numeric(14,4) NOT NULL,
    actor_id bigint NOT NULL,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    event_key text NOT NULL,
    reason text NOT NULL,
    CONSTRAINT material_lot_activity_event_key_check CHECK ((btrim(event_key) <> ''::text)),
    CONSTRAINT material_lot_activity_kind_check CHECK ((kind = ANY (ARRAY['consume'::text, 'release'::text, 'damage'::text]))),
    CONSTRAINT material_lot_activity_quantity_check CHECK ((quantity > (0)::numeric)),
    CONSTRAINT material_lot_activity_reason_check CHECK ((btrim(reason) <> ''::text))
);


--
-- Name: material_lot_activity_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.material_lot_activity ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.material_lot_activity_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: material_lot_commitments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.material_lot_commitments (
    shg_id bigint NOT NULL,
    reservation_id bigint NOT NULL,
    material_id bigint NOT NULL,
    lot_id bigint NOT NULL,
    quantity numeric(14,4) NOT NULL,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT material_lot_commitments_quantity_check CHECK ((quantity > (0)::numeric))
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
    location_id bigint,
    expires_at timestamp with time zone,
    quality_status text,
    CONSTRAINT ck_lot_status CHECK ((((status = ANY (ARRAY['expected'::text, 'cancelled'::text])) AND (qty_received IS NULL)) OR ((status = 'received'::text) AND (qty_received IS NOT NULL) AND (received_at IS NOT NULL)) OR ((status = 'verified'::text) AND (qty_received IS NOT NULL) AND (received_at IS NOT NULL) AND (verified_at IS NOT NULL) AND (verified_by IS NOT NULL)))),
    CONSTRAINT material_lots_eta_source_check CHECK ((eta_source = ANY (ARRAY['supplier'::text, 'coordinator'::text]))),
    CONSTRAINT material_lots_qty_expected_check CHECK ((qty_expected >= (0)::numeric)),
    CONSTRAINT material_lots_qty_received_check CHECK ((qty_received >= (0)::numeric)),
    CONSTRAINT material_lots_quality_status_check CHECK ((quality_status = ANY (ARRAY['pending'::text, 'accepted'::text, 'rejected'::text]))),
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
    shg_id bigint NOT NULL,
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
-- Name: onboarding_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.onboarding_sessions (
    id bigint NOT NULL,
    resume_token_hash bytea NOT NULL,
    questionnaire_version integer NOT NULL,
    answers jsonb DEFAULT '{}'::jsonb NOT NULL,
    revision integer DEFAULT 1 NOT NULL,
    language text DEFAULT 'en'::text NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    confirmed_at timestamp with time zone,
    shg_id bigint,
    confirmed_by bigint,
    CONSTRAINT onboarding_sessions_answers_check CHECK ((jsonb_typeof(answers) = 'object'::text)),
    CONSTRAINT onboarding_sessions_check CHECK ((expires_at > created_at)),
    CONSTRAINT onboarding_sessions_check1 CHECK ((((confirmed_at IS NULL) AND (shg_id IS NULL) AND (confirmed_by IS NULL)) OR ((confirmed_at IS NOT NULL) AND (shg_id IS NOT NULL) AND (confirmed_by IS NOT NULL) AND ((confirmed_at >= created_at) AND (confirmed_at <= expires_at))))),
    CONSTRAINT onboarding_sessions_questionnaire_version_check CHECK ((questionnaire_version > 0)),
    CONSTRAINT onboarding_sessions_resume_token_hash_check CHECK ((octet_length(resume_token_hash) = 32)),
    CONSTRAINT onboarding_sessions_revision_check CHECK ((revision > 0))
);


--
-- Name: onboarding_sessions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.onboarding_sessions ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.onboarding_sessions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: operation_requests; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.operation_requests (
    shg_id bigint NOT NULL,
    actor_id bigint NOT NULL,
    operation text NOT NULL,
    request_key text NOT NULL,
    payload_hash bytea NOT NULL,
    response jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT operation_requests_operation_check CHECK ((btrim(operation) <> ''::text)),
    CONSTRAINT operation_requests_payload_hash_check CHECK ((octet_length(payload_hash) = 32)),
    CONSTRAINT operation_requests_request_key_check CHECK ((btrim(request_key) <> ''::text))
);


--
-- Name: order_commitment_proofs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.order_commitment_proofs (
    shg_id bigint NOT NULL,
    order_id bigint NOT NULL,
    order_item_id bigint NOT NULL,
    quote_revision integer NOT NULL,
    order_version integer NOT NULL,
    reservation_id bigint,
    allocation_id bigint,
    CONSTRAINT order_commitment_proofs_check CHECK ((num_nonnulls(reservation_id, allocation_id) = 1))
);


--
-- Name: order_item_deliveries; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.order_item_deliveries (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    order_id bigint NOT NULL,
    order_item_id bigint NOT NULL,
    quantity numeric(14,3) NOT NULL,
    dispatched_at timestamp with time zone NOT NULL,
    acknowledged_at timestamp with time zone,
    dispatched_by bigint NOT NULL,
    finished_reservation_id bigint,
    CONSTRAINT order_item_deliveries_check CHECK (((acknowledged_at IS NULL) OR (acknowledged_at >= dispatched_at))),
    CONSTRAINT order_item_deliveries_quantity_check CHECK ((quantity > (0)::numeric))
);


--
-- Name: order_item_deliveries_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.order_item_deliveries ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.order_item_deliveries_id_seq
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
-- Name: order_quote_revisions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.order_quote_revisions (
    shg_id bigint NOT NULL,
    order_id bigint NOT NULL,
    revision integer NOT NULL,
    order_version integer NOT NULL,
    snapshot jsonb NOT NULL,
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT order_quote_revisions_order_version_check CHECK ((order_version > 0)),
    CONSTRAINT order_quote_revisions_revision_check CHECK ((revision > 0)),
    CONSTRAINT order_quote_revisions_snapshot_check CHECK ((jsonb_typeof(snapshot) = 'object'::text))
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
-- Name: payout_eligible_members; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payout_eligible_members (
    proposal_id bigint NOT NULL,
    shg_id bigint NOT NULL,
    member_id bigint NOT NULL
);


--
-- Name: payout_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payout_items (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    proposal_id bigint NOT NULL,
    member_id bigint NOT NULL,
    earning_id bigint,
    kind text NOT NULL,
    amount numeric(16,2) NOT NULL,
    CONSTRAINT payout_items_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT payout_items_check CHECK (((kind = 'earning'::text) = (earning_id IS NOT NULL))),
    CONSTRAINT payout_items_kind_check CHECK ((kind = ANY (ARRAY['earning'::text, 'advance'::text, 'profit'::text])))
);


--
-- Name: payout_items_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.payout_items ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.payout_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: payout_proposals; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payout_proposals (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    policy_version integer NOT NULL,
    proposed_by bigint NOT NULL,
    proposed_at timestamp with time zone DEFAULT now() NOT NULL,
    approved_at timestamp with time zone,
    resolution_reference text,
    compensation_proposal_id bigint,
    CONSTRAINT payout_proposals_check CHECK ((((approved_at IS NULL) AND (resolution_reference IS NULL)) OR ((approved_at IS NOT NULL) AND (resolution_reference IS NOT NULL) AND (btrim(resolution_reference) <> ''::text))))
);


--
-- Name: payout_proposals_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.payout_proposals ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.payout_proposals_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: payout_transactions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payout_transactions (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    payout_item_id bigint NOT NULL,
    amount numeric(16,2) NOT NULL,
    method text NOT NULL,
    external_reference text,
    recorded_by bigint NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    idempotency_key text NOT NULL,
    payload_hash bytea NOT NULL,
    reverses_id bigint,
    CONSTRAINT payout_transactions_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT payout_transactions_check CHECK (((method <> 'upi'::text) OR ((external_reference IS NOT NULL) AND (btrim(external_reference) <> ''::text)))),
    CONSTRAINT payout_transactions_idempotency_key_check CHECK ((btrim(idempotency_key) <> ''::text)),
    CONSTRAINT payout_transactions_method_check CHECK ((method = ANY (ARRAY['cash'::text, 'upi'::text]))),
    CONSTRAINT payout_transactions_payload_hash_check CHECK ((octet_length(payload_hash) = 32))
);


--
-- Name: payout_transactions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.payout_transactions ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.payout_transactions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: payout_votes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payout_votes (
    proposal_id bigint NOT NULL,
    shg_id bigint NOT NULL,
    member_id bigint NOT NULL,
    approves boolean NOT NULL,
    recorded_by bigint NOT NULL,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    source text NOT NULL,
    CONSTRAINT payout_votes_source_check CHECK ((btrim(source) <> ''::text))
);


--
-- Name: procurement_lines; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.procurement_lines (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    purchase_id bigint NOT NULL,
    material_id bigint NOT NULL,
    quantity numeric(14,4) NOT NULL,
    unit_price numeric(14,4) NOT NULL,
    expected_at timestamp with time zone,
    CONSTRAINT procurement_lines_quantity_check CHECK ((quantity > (0)::numeric)),
    CONSTRAINT procurement_lines_unit_price_check CHECK ((unit_price >= (0)::numeric))
);


--
-- Name: procurement_lines_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.procurement_lines ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.procurement_lines_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: procurement_orders; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.procurement_orders (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    supplier_id bigint NOT NULL,
    reference text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    supplier_kind text GENERATED ALWAYS AS ('supplier'::text) STORED
);


--
-- Name: procurement_orders_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.procurement_orders ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.procurement_orders_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: procurement_receipts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.procurement_receipts (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    purchase_line_id bigint NOT NULL,
    material_id bigint NOT NULL,
    lot_id bigint NOT NULL,
    verified_by bigint NOT NULL,
    verified_at timestamp with time zone DEFAULT now() NOT NULL,
    received_quantity numeric(14,4) NOT NULL,
    CONSTRAINT procurement_receipts_received_quantity_check CHECK ((received_quantity > (0)::numeric))
);


--
-- Name: procurement_receipts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.procurement_receipts ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.procurement_receipts_id_seq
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
-- Name: production_batches; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.production_batches (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    order_item_id bigint NOT NULL,
    product_version_id bigint NOT NULL,
    reference text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: production_batches_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.production_batches ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.production_batches_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: production_collections; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.production_collections (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    report_id bigint NOT NULL,
    batch_id bigint NOT NULL,
    quantity numeric(14,3) NOT NULL,
    collected_by bigint NOT NULL,
    collected_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT production_collections_quantity_check CHECK ((quantity > (0)::numeric))
);


--
-- Name: production_collections_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.production_collections ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.production_collections_id_seq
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
    shg_id bigint NOT NULL,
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
-- Name: production_inspections; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.production_inspections (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    collection_id bigint NOT NULL,
    batch_id bigint NOT NULL,
    reinspection_of_id bigint,
    accepted numeric(14,3) NOT NULL,
    rejected numeric(14,3) NOT NULL,
    rework numeric(14,3) NOT NULL,
    inspected_by bigint NOT NULL,
    inspected_at timestamp with time zone DEFAULT now() NOT NULL,
    reason text,
    CONSTRAINT production_inspections_accepted_check CHECK ((accepted >= (0)::numeric)),
    CONSTRAINT production_inspections_check CHECK ((((accepted + rejected) + rework) > (0)::numeric)),
    CONSTRAINT production_inspections_check1 CHECK ((reinspection_of_id IS DISTINCT FROM id)),
    CONSTRAINT production_inspections_rejected_check CHECK ((rejected >= (0)::numeric)),
    CONSTRAINT production_inspections_rework_check CHECK ((rework >= (0)::numeric))
);


--
-- Name: production_inspections_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.production_inspections ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.production_inspections_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: production_reports; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.production_reports (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    batch_id bigint NOT NULL,
    order_item_id bigint NOT NULL,
    product_version_id bigint NOT NULL,
    allocation_id bigint NOT NULL,
    reported_by bigint NOT NULL,
    reported_at timestamp with time zone DEFAULT now() NOT NULL,
    quantity numeric(14,3) NOT NULL,
    idempotency_key text NOT NULL,
    payload_hash bytea NOT NULL,
    business_event_key text NOT NULL,
    report_mode text DEFAULT 'incremental'::text NOT NULL,
    CONSTRAINT ck20_report_event_key CHECK ((btrim(business_event_key) <> ''::text)),
    CONSTRAINT production_reports_idempotency_key_check CHECK ((btrim(idempotency_key) <> ''::text)),
    CONSTRAINT production_reports_payload_hash_check CHECK ((octet_length(payload_hash) = 32)),
    CONSTRAINT production_reports_quantity_check CHECK ((quantity > (0)::numeric)),
    CONSTRAINT production_reports_report_mode_check CHECK ((report_mode = ANY (ARRAY['incremental'::text, 'complete'::text])))
);


--
-- Name: production_reports_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.production_reports ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.production_reports_id_seq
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
-- Name: recovery_candidate_consents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recovery_candidate_consents (
    id bigint NOT NULL,
    candidate_id bigint NOT NULL,
    plan_id bigint NOT NULL,
    shg_id bigint NOT NULL,
    actor_id bigint NOT NULL,
    confirmation_key text NOT NULL,
    evidence_ref text NOT NULL,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT recovery_candidate_consents_confirmation_key_check CHECK ((btrim(confirmation_key) <> ''::text)),
    CONSTRAINT recovery_candidate_consents_evidence_ref_check CHECK ((btrim(evidence_ref) <> ''::text))
);


--
-- Name: recovery_candidate_consents_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.recovery_candidate_consents ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.recovery_candidate_consents_id_seq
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
    shg_id bigint NOT NULL,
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
-- Name: recovery_execution_evidence; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recovery_execution_evidence (
    plan_id bigint NOT NULL,
    candidate_id bigint NOT NULL,
    shg_id bigint NOT NULL,
    approved_by bigint NOT NULL,
    executed_at timestamp with time zone DEFAULT now() NOT NULL,
    idempotency_key text NOT NULL,
    verified_fingerprint text NOT NULL,
    confirmation_reference text NOT NULL,
    consent_id bigint,
    execution_event_id bigint,
    CONSTRAINT recovery_execution_evidence_confirmation_reference_check CHECK ((btrim(confirmation_reference) <> ''::text)),
    CONSTRAINT recovery_execution_evidence_idempotency_key_check CHECK ((btrim(idempotency_key) <> ''::text)),
    CONSTRAINT recovery_execution_evidence_verified_fingerprint_check CHECK ((btrim(verified_fingerprint) <> ''::text))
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
    shg_id bigint NOT NULL,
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
-- Name: recovery_resource_snapshots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recovery_resource_snapshots (
    plan_id bigint NOT NULL,
    shg_id bigint NOT NULL,
    resource_type text NOT NULL,
    resource_key text NOT NULL,
    state_hash bytea NOT NULL,
    CONSTRAINT recovery_resource_snapshots_resource_key_check CHECK ((btrim(resource_key) <> ''::text)),
    CONSTRAINT recovery_resource_snapshots_resource_type_check CHECK ((btrim(resource_type) <> ''::text)),
    CONSTRAINT recovery_resource_snapshots_state_hash_check CHECK ((octet_length(state_hash) = 32))
);


--
-- Name: shg_role_assignments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.shg_role_assignments (
    shg_id bigint NOT NULL,
    user_id bigint NOT NULL,
    role text NOT NULL,
    granted_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT shg_role_assignments_role_check CHECK ((btrim(role) <> ''::text))
);


--
-- Name: shg_settings_revisions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.shg_settings_revisions (
    shg_id bigint NOT NULL,
    revision integer NOT NULL,
    snapshot jsonb NOT NULL,
    actor_id bigint,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT shg_settings_revisions_revision_check CHECK ((revision > 0)),
    CONSTRAINT shg_settings_revisions_snapshot_check CHECK ((jsonb_typeof(snapshot) = 'object'::text))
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
    settings_revision integer DEFAULT 1 NOT NULL,
    CONSTRAINT ck_shgs_settings CHECK (((jsonb_typeof(settings) = 'object'::text) AND (settings ? 'schema_version'::text))),
    CONSTRAINT shgs_settings_revision_check CHECK ((settings_revision > 0)),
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
-- Name: stakeholders; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.stakeholders (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    kind text NOT NULL,
    name text NOT NULL,
    archived_at timestamp with time zone,
    CONSTRAINT stakeholders_kind_check CHECK ((kind = ANY (ARRAY['buyer'::text, 'supplier'::text, 'support'::text]))),
    CONSTRAINT stakeholders_name_check CHECK ((btrim(name) <> ''::text))
);


--
-- Name: stakeholders_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.stakeholders ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.stakeholders_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: stock_locations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.stock_locations (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    name text NOT NULL,
    kind text NOT NULL,
    member_id bigint,
    CONSTRAINT stock_locations_check CHECK (((kind = 'member_home'::text) = (member_id IS NOT NULL))),
    CONSTRAINT stock_locations_kind_check CHECK ((kind = ANY (ARRAY['facility'::text, 'member_home'::text, 'other'::text]))),
    CONSTRAINT stock_locations_name_check CHECK ((btrim(name) <> ''::text))
);


--
-- Name: stock_locations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.stock_locations ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.stock_locations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: supplier_material_quotes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.supplier_material_quotes (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    supplier_id bigint NOT NULL,
    material_id bigint NOT NULL,
    quoted_at timestamp with time zone DEFAULT now() NOT NULL,
    lead_minutes integer,
    unit_price numeric(14,4) NOT NULL,
    minimum_quantity numeric(14,4),
    pack_quantity numeric(14,4),
    supplier_kind text GENERATED ALWAYS AS ('supplier'::text) STORED,
    CONSTRAINT supplier_material_quotes_lead_minutes_check CHECK ((lead_minutes >= 0)),
    CONSTRAINT supplier_material_quotes_minimum_quantity_check CHECK ((minimum_quantity > (0)::numeric)),
    CONSTRAINT supplier_material_quotes_pack_quantity_check CHECK ((pack_quantity > (0)::numeric)),
    CONSTRAINT supplier_material_quotes_unit_price_check CHECK ((unit_price >= (0)::numeric))
);


--
-- Name: supplier_material_quotes_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.supplier_material_quotes ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.supplier_material_quotes_id_seq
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
-- Name: v_cash_postings; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_cash_postings WITH (security_invoker='true') AS
 SELECT cash_entries.shg_id,
    'cash'::text AS source,
    cash_entries.id AS source_id,
    cash_entries.verified_at AS recorded_at,
    ((cash_entries.amount * (
        CASE
            WHEN (cash_entries.kind = 'expense_payment'::text) THEN '-1'::integer
            ELSE 1
        END)::numeric) * (
        CASE
            WHEN (cash_entries.reverses_id IS NULL) THEN 1
            ELSE '-1'::integer
        END)::numeric) AS cash_delta
   FROM public.cash_entries
UNION ALL
 SELECT payout_transactions.shg_id,
    'payout'::text AS source,
    payout_transactions.id AS source_id,
    payout_transactions.occurred_at AS recorded_at,
        CASE
            WHEN (payout_transactions.reverses_id IS NULL) THEN (- payout_transactions.amount)
            ELSE payout_transactions.amount
        END AS cash_delta
   FROM public.payout_transactions;


--
-- Name: v_expense_commitments; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_expense_commitments AS
SELECT
    NULL::bigint AS id,
    NULL::bigint AS shg_id,
    NULL::numeric(16,2) AS amount,
    NULL::numeric AS outstanding;


--
-- Name: v_cash_available; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_cash_available WITH (security_invoker='true') AS
 SELECT s.id AS shg_id,
    opening.verified_at AS opened_at,
        CASE
            WHEN (opening.id IS NOT NULL) THEN COALESCE(cash.balance, (0)::numeric)
            ELSE NULL::numeric
        END AS recorded_cash,
    expenses.outstanding AS committed_expenses,
    payouts.outstanding AS committed_payouts,
        CASE
            WHEN (opening.id IS NOT NULL) THEN ((COALESCE(cash.balance, (0)::numeric) - expenses.outstanding) - payouts.outstanding)
            ELSE NULL::numeric
        END AS available_cash
   FROM ((((public.shgs s
     LEFT JOIN public.cash_entries opening ON (((opening.shg_id = s.id) AND (opening.kind = 'opening'::text))))
     LEFT JOIN LATERAL ( SELECT sum(p.cash_delta) AS balance
           FROM public.v_cash_postings p
          WHERE ((p.shg_id = s.id) AND (p.recorded_at >= opening.verified_at))) cash ON (true))
     CROSS JOIN LATERAL ( SELECT COALESCE(sum(e.outstanding), (0)::numeric) AS outstanding
           FROM public.v_expense_commitments e
          WHERE (e.shg_id = s.id)) expenses)
     CROSS JOIN LATERAL ( SELECT COALESCE(sum((i.amount - COALESCE(t.paid, (0)::numeric))), (0)::numeric) AS outstanding
           FROM ((public.payout_items i
             JOIN public.payout_proposals p ON (((p.id = i.proposal_id) AND (p.shg_id = i.shg_id))))
             LEFT JOIN LATERAL ( SELECT sum(
                        CASE
                            WHEN (x.reverses_id IS NULL) THEN x.amount
                            ELSE (- x.amount)
                        END) AS paid
                   FROM public.payout_transactions x
                  WHERE (x.payout_item_id = i.id)) t ON (true))
          WHERE ((i.shg_id = s.id) AND (p.approved_at IS NOT NULL))) payouts);


--
-- Name: v_cash_balance; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_cash_balance WITH (security_invoker='true') AS
 SELECT s.id AS shg_id,
        CASE
            WHEN (opening.id IS NOT NULL) THEN COALESCE(total.balance, (0)::numeric)
            ELSE NULL::numeric
        END AS recorded_cash,
    expense.outstanding AS outstanding_expenses
   FROM (((public.shgs s
     LEFT JOIN public.cash_entries opening ON (((opening.shg_id = s.id) AND (opening.kind = 'opening'::text))))
     LEFT JOIN LATERAL ( SELECT sum(v_cash_postings.cash_delta) AS balance
           FROM public.v_cash_postings
          WHERE (v_cash_postings.shg_id = s.id)) total ON (true))
     LEFT JOIN LATERAL ( SELECT COALESCE(sum(v_expense_commitments.outstanding), (0)::numeric) AS outstanding
           FROM public.v_expense_commitments
          WHERE (v_expense_commitments.shg_id = s.id)) expense ON (true));


--
-- Name: v_lot_balance; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_lot_balance WITH (security_invoker='true') AS
 SELECT id,
    material_id,
    status,
    available_at,
    (COALESCE(qty_received, (0)::numeric) + COALESCE(( SELECT sum(m.qty_delta) AS sum
           FROM public.inventory_movements m
          WHERE (m.lot_id = l.id)), (0)::numeric)) AS balance
   FROM public.material_lots l;


--
-- Name: v_lot_claim_balance; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_lot_claim_balance WITH (security_invoker='true') AS
 SELECT c.shg_id,
    c.reservation_id,
    c.material_id,
    c.lot_id,
    c.quantity,
    c.recorded_at,
    (c.quantity - COALESCE(a.total, (0)::numeric)) AS remaining
   FROM (public.material_lot_commitments c
     LEFT JOIN LATERAL ( SELECT sum(e.quantity) AS total
           FROM public.material_lot_activity e
          WHERE ((e.reservation_id = c.reservation_id) AND (e.lot_id = c.lot_id))) a ON (true));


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
    product_version_id bigint NOT NULL,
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

CREATE VIEW public.v_order_accepted WITH (security_invoker='true') AS
 SELECT a.order_id,
    COALESCE(sum(p.accepted_qty), (0)::numeric) AS accepted_qty
   FROM ((public.work_allocations a
     JOIN public.product_tasks t ON (((t.id = a.task_id) AND t.is_final)))
     JOIN public.production_events p ON (((p.allocation_id = a.id) AND (p.voided_at IS NULL))))
  GROUP BY a.order_id;


--
-- Name: v_order_item_accepted; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_order_item_accepted WITH (security_invoker='true') AS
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

CREATE VIEW public.v_reservation_balance WITH (security_invoker='true') AS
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
-- Name: verified_member_earnings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.verified_member_earnings (
    id bigint NOT NULL,
    shg_id bigint NOT NULL,
    member_id bigint NOT NULL,
    allocation_id bigint NOT NULL,
    evidence_inspection_id bigint NOT NULL,
    compensation_snapshot jsonb NOT NULL,
    amount numeric(16,2) NOT NULL,
    verified_at timestamp with time zone DEFAULT now() NOT NULL,
    verified_by bigint NOT NULL,
    idempotency_key text NOT NULL,
    CONSTRAINT verified_member_earnings_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT verified_member_earnings_compensation_snapshot_check CHECK ((jsonb_typeof(compensation_snapshot) = 'object'::text)),
    CONSTRAINT verified_member_earnings_idempotency_key_check CHECK ((btrim(idempotency_key) <> ''::text))
);


--
-- Name: v_verified_entitlement_balance; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_verified_entitlement_balance WITH (security_invoker='true') AS
 SELECT e.id AS earning_id,
    e.shg_id,
    e.member_id,
    e.amount AS verified_earnings,
    COALESCE(p.net, (0)::numeric) AS net_paid,
    (e.amount - COALESCE(p.net, (0)::numeric)) AS outstanding
   FROM (public.verified_member_earnings e
     LEFT JOIN LATERAL ( SELECT sum(
                CASE
                    WHEN (t.reverses_id IS NULL) THEN t.amount
                    ELSE (- t.amount)
                END) AS net
           FROM ((public.payout_items i
             JOIN public.payout_transactions t ON (((t.payout_item_id = i.id) AND (t.shg_id = i.shg_id))))
             JOIN public.payout_proposals proposal ON (((proposal.id = i.proposal_id) AND (proposal.shg_id = i.shg_id))))
          WHERE ((i.earning_id = e.id) AND (i.shg_id = e.shg_id) AND (i.member_id = e.member_id) AND (proposal.approved_at IS NOT NULL))) p ON (true));


--
-- Name: verified_member_earnings_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.verified_member_earnings ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.verified_member_earnings_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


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
-- Name: worker_daily_participation; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.worker_daily_participation (
    worker_id bigint NOT NULL,
    shg_id bigint NOT NULL,
    member_id bigint NOT NULL,
    work_date date NOT NULL,
    state text NOT NULL,
    confirmed_minutes integer,
    recorded_by bigint NOT NULL,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT worker_daily_participation_check CHECK ((((state = 'join'::text) AND (confirmed_minutes IS NOT NULL) AND ((confirmed_minutes >= 1) AND (confirmed_minutes <= 1440))) OR ((state <> 'join'::text) AND (confirmed_minutes IS NULL)))),
    CONSTRAINT worker_daily_participation_state_check CHECK ((state = ANY (ARRAY['join'::text, 'not_join'::text, 'pending'::text])))
);


--
-- Name: worker_memberships; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.worker_memberships (
    worker_id bigint NOT NULL,
    shg_id bigint NOT NULL,
    member_id bigint NOT NULL,
    verified_by bigint NOT NULL,
    verified_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: workers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.workers (
    id bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: workers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.workers ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.workers_id_seq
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
-- Name: allocation_compensation_proposals allocation_compensation_proposals_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.allocation_compensation_proposals
    ADD CONSTRAINT allocation_compensation_proposals_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: allocation_compensation_proposals allocation_compensation_proposals_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.allocation_compensation_proposals
    ADD CONSTRAINT allocation_compensation_proposals_pkey PRIMARY KEY (id);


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
-- Name: business_event_outbox business_event_outbox_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_event_outbox
    ADD CONSTRAINT business_event_outbox_pkey PRIMARY KEY (event_id);


--
-- Name: business_events business_events_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_events
    ADD CONSTRAINT business_events_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: business_events business_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_events
    ADD CONSTRAINT business_events_pkey PRIMARY KEY (id);


--
-- Name: business_events business_events_shg_id_deduplication_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_events
    ADD CONSTRAINT business_events_shg_id_deduplication_key_key UNIQUE (shg_id, deduplication_key);


--
-- Name: cash_commitments cash_commitments_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_commitments
    ADD CONSTRAINT cash_commitments_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: cash_commitments cash_commitments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_commitments
    ADD CONSTRAINT cash_commitments_pkey PRIMARY KEY (id);


--
-- Name: cash_commitments cash_commitments_shg_id_evidence_ref_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_commitments
    ADD CONSTRAINT cash_commitments_shg_id_evidence_ref_key UNIQUE (shg_id, evidence_ref);


--
-- Name: cash_entries cash_entries_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_entries
    ADD CONSTRAINT cash_entries_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: cash_entries cash_entries_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_entries
    ADD CONSTRAINT cash_entries_pkey PRIMARY KEY (id);


--
-- Name: cash_entries cash_entries_reverses_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_entries
    ADD CONSTRAINT cash_entries_reverses_id_key UNIQUE (reverses_id);


--
-- Name: cash_entries cash_entries_shg_id_evidence_ref_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_entries
    ADD CONSTRAINT cash_entries_shg_id_evidence_ref_key UNIQUE (shg_id, evidence_ref);


--
-- Name: compensation_adjustment_authorizations ck21_authorization_collective; Type: CHECK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE public.compensation_adjustment_authorizations
    ADD CONSTRAINT ck21_authorization_collective CHECK ((collective_proposal_id IS NOT NULL)) NOT VALID;


--
-- Name: recovery_execution_evidence ck21_execution_links; Type: CHECK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE public.recovery_execution_evidence
    ADD CONSTRAINT ck21_execution_links CHECK (((consent_id IS NOT NULL) AND (execution_event_id IS NOT NULL))) NOT VALID;


--
-- Name: compensation_adjustment_authorizations compensation_adjustment_authorizations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.compensation_adjustment_authorizations
    ADD CONSTRAINT compensation_adjustment_authorizations_pkey PRIMARY KEY (proposal_id);


--
-- Name: compensation_member_consents compensation_member_consents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.compensation_member_consents
    ADD CONSTRAINT compensation_member_consents_pkey PRIMARY KEY (proposal_id);


--
-- Name: compensation_member_consents compensation_member_consents_proposal_id_shg_id_member_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.compensation_member_consents
    ADD CONSTRAINT compensation_member_consents_proposal_id_shg_id_member_id_key UNIQUE (proposal_id, shg_id, member_id);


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
-- Name: equipment equipment_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT equipment_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: equipment equipment_location_id_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT equipment_location_id_name_key UNIQUE (location_id, name);


--
-- Name: equipment equipment_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT equipment_pkey PRIMARY KEY (id);


--
-- Name: equipment_reservations equipment_reservations_equipment_id_tstzrange_excl; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment_reservations
    ADD CONSTRAINT equipment_reservations_equipment_id_tstzrange_excl EXCLUDE USING gist (equipment_id WITH =, tstzrange(starts_at, ends_at, '[)'::text) WITH &&) WHERE ((cancelled_at IS NULL));


--
-- Name: equipment_reservations equipment_reservations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment_reservations
    ADD CONSTRAINT equipment_reservations_pkey PRIMARY KEY (id);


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
-- Name: financial_evidence_keys financial_evidence_keys_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.financial_evidence_keys
    ADD CONSTRAINT financial_evidence_keys_pkey PRIMARY KEY (shg_id, evidence_key);


--
-- Name: financial_evidence_keys financial_evidence_keys_source_source_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.financial_evidence_keys
    ADD CONSTRAINT financial_evidence_keys_source_source_id_key UNIQUE (source, source_id);


--
-- Name: financial_policies financial_policies_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.financial_policies
    ADD CONSTRAINT financial_policies_pkey PRIMARY KEY (shg_id, version);


--
-- Name: finished_stock_lots finished_stock_lots_id_product_version_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.finished_stock_lots
    ADD CONSTRAINT finished_stock_lots_id_product_version_id_shg_id_key UNIQUE (id, product_version_id, shg_id);


--
-- Name: finished_stock_lots finished_stock_lots_inspection_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.finished_stock_lots
    ADD CONSTRAINT finished_stock_lots_inspection_id_key UNIQUE (inspection_id);


--
-- Name: finished_stock_lots finished_stock_lots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.finished_stock_lots
    ADD CONSTRAINT finished_stock_lots_pkey PRIMARY KEY (id);


--
-- Name: finished_stock_reservations finished_stock_reservations_id_order_item_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.finished_stock_reservations
    ADD CONSTRAINT finished_stock_reservations_id_order_item_id_shg_id_key UNIQUE (id, order_item_id, shg_id);


--
-- Name: finished_stock_reservations finished_stock_reservations_order_item_id_lot_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.finished_stock_reservations
    ADD CONSTRAINT finished_stock_reservations_order_item_id_lot_id_key UNIQUE (order_item_id, lot_id);


--
-- Name: finished_stock_reservations finished_stock_reservations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.finished_stock_reservations
    ADD CONSTRAINT finished_stock_reservations_pkey PRIMARY KEY (id);


--
-- Name: inventory_movements inventory_movements_claim_activity_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT inventory_movements_claim_activity_id_key UNIQUE (claim_activity_id);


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
-- Name: material_lot_activity material_lot_activity_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lot_activity
    ADD CONSTRAINT material_lot_activity_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: material_lot_activity material_lot_activity_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lot_activity
    ADD CONSTRAINT material_lot_activity_pkey PRIMARY KEY (id);


--
-- Name: material_lot_activity material_lot_activity_shg_id_event_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lot_activity
    ADD CONSTRAINT material_lot_activity_shg_id_event_key_key UNIQUE (shg_id, event_key);


--
-- Name: material_lot_commitments material_lot_commitments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lot_commitments
    ADD CONSTRAINT material_lot_commitments_pkey PRIMARY KEY (reservation_id, lot_id);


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
-- Name: material_reservations material_reservations_id_order_item_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT material_reservations_id_order_item_id_shg_id_key UNIQUE (id, order_item_id, shg_id);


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
-- Name: onboarding_sessions onboarding_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.onboarding_sessions
    ADD CONSTRAINT onboarding_sessions_pkey PRIMARY KEY (id);


--
-- Name: onboarding_sessions onboarding_sessions_resume_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.onboarding_sessions
    ADD CONSTRAINT onboarding_sessions_resume_token_hash_key UNIQUE (resume_token_hash);


--
-- Name: onboarding_sessions onboarding_sessions_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.onboarding_sessions
    ADD CONSTRAINT onboarding_sessions_shg_id_key UNIQUE (shg_id);


--
-- Name: operation_requests operation_requests_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.operation_requests
    ADD CONSTRAINT operation_requests_pkey PRIMARY KEY (shg_id, actor_id, operation, request_key);


--
-- Name: order_commitment_proofs order_commitment_proofs_allocation_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_commitment_proofs
    ADD CONSTRAINT order_commitment_proofs_allocation_id_key UNIQUE (allocation_id);


--
-- Name: order_commitment_proofs order_commitment_proofs_reservation_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_commitment_proofs
    ADD CONSTRAINT order_commitment_proofs_reservation_id_key UNIQUE (reservation_id);


--
-- Name: order_item_deliveries order_item_deliveries_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_item_deliveries
    ADD CONSTRAINT order_item_deliveries_pkey PRIMARY KEY (id);


--
-- Name: order_items order_items_id_order_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_items
    ADD CONSTRAINT order_items_id_order_id_shg_id_key UNIQUE (id, order_id, shg_id);


--
-- Name: order_items order_items_id_order_id_shg_id_key1; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_items
    ADD CONSTRAINT order_items_id_order_id_shg_id_key1 UNIQUE (id, order_id, shg_id);


--
-- Name: order_items order_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_items
    ADD CONSTRAINT order_items_pkey PRIMARY KEY (id);


--
-- Name: order_quote_revisions order_quote_revisions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_quote_revisions
    ADD CONSTRAINT order_quote_revisions_pkey PRIMARY KEY (order_id, revision);


--
-- Name: order_quote_revisions order_quote_revisions_shg_id_order_id_revision_order_versio_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_quote_revisions
    ADD CONSTRAINT order_quote_revisions_shg_id_order_id_revision_order_versio_key UNIQUE (shg_id, order_id, revision, order_version);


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
-- Name: payout_eligible_members payout_eligible_members_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_eligible_members
    ADD CONSTRAINT payout_eligible_members_pkey PRIMARY KEY (proposal_id, member_id);


--
-- Name: payout_eligible_members payout_eligible_members_proposal_id_member_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_eligible_members
    ADD CONSTRAINT payout_eligible_members_proposal_id_member_id_shg_id_key UNIQUE (proposal_id, member_id, shg_id);


--
-- Name: payout_items payout_items_earning_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_items
    ADD CONSTRAINT payout_items_earning_id_key UNIQUE (earning_id);


--
-- Name: payout_items payout_items_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_items
    ADD CONSTRAINT payout_items_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: payout_items payout_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_items
    ADD CONSTRAINT payout_items_pkey PRIMARY KEY (id);


--
-- Name: payout_proposals payout_proposals_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_proposals
    ADD CONSTRAINT payout_proposals_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: payout_proposals payout_proposals_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_proposals
    ADD CONSTRAINT payout_proposals_pkey PRIMARY KEY (id);


--
-- Name: payout_transactions payout_transactions_id_payout_item_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_transactions
    ADD CONSTRAINT payout_transactions_id_payout_item_id_shg_id_key UNIQUE (id, payout_item_id, shg_id);


--
-- Name: payout_transactions payout_transactions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_transactions
    ADD CONSTRAINT payout_transactions_pkey PRIMARY KEY (id);


--
-- Name: payout_transactions payout_transactions_reverses_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_transactions
    ADD CONSTRAINT payout_transactions_reverses_id_key UNIQUE (reverses_id);


--
-- Name: payout_transactions payout_transactions_shg_id_idempotency_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_transactions
    ADD CONSTRAINT payout_transactions_shg_id_idempotency_key_key UNIQUE (shg_id, idempotency_key);


--
-- Name: payout_votes payout_votes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_votes
    ADD CONSTRAINT payout_votes_pkey PRIMARY KEY (proposal_id, member_id);


--
-- Name: procurement_lines procurement_lines_id_material_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_lines
    ADD CONSTRAINT procurement_lines_id_material_id_shg_id_key UNIQUE (id, material_id, shg_id);


--
-- Name: procurement_lines procurement_lines_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_lines
    ADD CONSTRAINT procurement_lines_pkey PRIMARY KEY (id);


--
-- Name: procurement_orders procurement_orders_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_orders
    ADD CONSTRAINT procurement_orders_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: procurement_orders procurement_orders_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_orders
    ADD CONSTRAINT procurement_orders_pkey PRIMARY KEY (id);


--
-- Name: procurement_orders procurement_orders_shg_id_reference_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_orders
    ADD CONSTRAINT procurement_orders_shg_id_reference_key UNIQUE (shg_id, reference);


--
-- Name: procurement_receipts procurement_receipts_lot_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_receipts
    ADD CONSTRAINT procurement_receipts_lot_id_key UNIQUE (lot_id);


--
-- Name: procurement_receipts procurement_receipts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_receipts
    ADD CONSTRAINT procurement_receipts_pkey PRIMARY KEY (id);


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
-- Name: production_batches production_batches_id_order_item_id_product_version_id_shg__key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_batches
    ADD CONSTRAINT production_batches_id_order_item_id_product_version_id_shg__key UNIQUE (id, order_item_id, product_version_id, shg_id);


--
-- Name: production_batches production_batches_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_batches
    ADD CONSTRAINT production_batches_pkey PRIMARY KEY (id);


--
-- Name: production_batches production_batches_shg_id_reference_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_batches
    ADD CONSTRAINT production_batches_shg_id_reference_key UNIQUE (shg_id, reference);


--
-- Name: production_collections production_collections_id_batch_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_collections
    ADD CONSTRAINT production_collections_id_batch_id_shg_id_key UNIQUE (id, batch_id, shg_id);


--
-- Name: production_collections production_collections_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_collections
    ADD CONSTRAINT production_collections_pkey PRIMARY KEY (id);


--
-- Name: production_events production_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT production_events_pkey PRIMARY KEY (id);


--
-- Name: production_inspections production_inspections_id_batch_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_inspections
    ADD CONSTRAINT production_inspections_id_batch_id_shg_id_key UNIQUE (id, batch_id, shg_id);


--
-- Name: production_inspections production_inspections_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_inspections
    ADD CONSTRAINT production_inspections_pkey PRIMARY KEY (id);


--
-- Name: production_reports production_reports_id_batch_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_reports
    ADD CONSTRAINT production_reports_id_batch_id_shg_id_key UNIQUE (id, batch_id, shg_id);


--
-- Name: production_reports production_reports_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_reports
    ADD CONSTRAINT production_reports_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: production_reports production_reports_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_reports
    ADD CONSTRAINT production_reports_pkey PRIMARY KEY (id);


--
-- Name: production_reports production_reports_shg_id_idempotency_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_reports
    ADD CONSTRAINT production_reports_shg_id_idempotency_key_key UNIQUE (shg_id, idempotency_key);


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
-- Name: recovery_candidate_consents recovery_candidate_consents_candidate_id_actor_id_confirmat_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_candidate_consents
    ADD CONSTRAINT recovery_candidate_consents_candidate_id_actor_id_confirmat_key UNIQUE (candidate_id, actor_id, confirmation_key);


--
-- Name: recovery_candidate_consents recovery_candidate_consents_id_candidate_id_plan_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_candidate_consents
    ADD CONSTRAINT recovery_candidate_consents_id_candidate_id_plan_id_shg_id_key UNIQUE (id, candidate_id, plan_id, shg_id);


--
-- Name: recovery_candidate_consents recovery_candidate_consents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_candidate_consents
    ADD CONSTRAINT recovery_candidate_consents_pkey PRIMARY KEY (id);


--
-- Name: recovery_candidates recovery_candidates_id_plan_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_candidates
    ADD CONSTRAINT recovery_candidates_id_plan_id_shg_id_key UNIQUE (id, plan_id, shg_id);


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
-- Name: recovery_execution_evidence recovery_execution_evidence_execution_event_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_execution_evidence
    ADD CONSTRAINT recovery_execution_evidence_execution_event_id_key UNIQUE (execution_event_id);


--
-- Name: recovery_execution_evidence recovery_execution_evidence_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_execution_evidence
    ADD CONSTRAINT recovery_execution_evidence_pkey PRIMARY KEY (plan_id);


--
-- Name: recovery_execution_evidence recovery_execution_evidence_shg_id_idempotency_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_execution_evidence
    ADD CONSTRAINT recovery_execution_evidence_shg_id_idempotency_key_key UNIQUE (shg_id, idempotency_key);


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
-- Name: recovery_resource_snapshots recovery_resource_snapshots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_resource_snapshots
    ADD CONSTRAINT recovery_resource_snapshots_pkey PRIMARY KEY (plan_id, resource_type, resource_key);


--
-- Name: shg_role_assignments shg_role_assignments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.shg_role_assignments
    ADD CONSTRAINT shg_role_assignments_pkey PRIMARY KEY (shg_id, user_id, role);


--
-- Name: shg_settings_revisions shg_settings_revisions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.shg_settings_revisions
    ADD CONSTRAINT shg_settings_revisions_pkey PRIMARY KEY (shg_id, revision);


--
-- Name: shgs shgs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.shgs
    ADD CONSTRAINT shgs_pkey PRIMARY KEY (id);


--
-- Name: stakeholders stakeholders_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stakeholders
    ADD CONSTRAINT stakeholders_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: stakeholders stakeholders_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stakeholders
    ADD CONSTRAINT stakeholders_pkey PRIMARY KEY (id);


--
-- Name: stock_locations stock_locations_id_shg_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_locations
    ADD CONSTRAINT stock_locations_id_shg_id_key UNIQUE (id, shg_id);


--
-- Name: stock_locations stock_locations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_locations
    ADD CONSTRAINT stock_locations_pkey PRIMARY KEY (id);


--
-- Name: stock_locations stock_locations_shg_id_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_locations
    ADD CONSTRAINT stock_locations_shg_id_name_key UNIQUE (shg_id, name);


--
-- Name: supplier_material_quotes supplier_material_quotes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.supplier_material_quotes
    ADD CONSTRAINT supplier_material_quotes_pkey PRIMARY KEY (id);


--
-- Name: work_allocations uq20_allocation_item_scope; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT uq20_allocation_item_scope UNIQUE (id, order_item_id, shg_id);


--
-- Name: work_allocations uq20_allocation_member; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT uq20_allocation_member UNIQUE (id, member_id, shg_id);


--
-- Name: allocation_compensation_proposals uq20_comp_proposal_member; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.allocation_compensation_proposals
    ADD CONSTRAINT uq20_comp_proposal_member UNIQUE (id, shg_id, member_id);


--
-- Name: disruption_events uq20_disruption_events_tenant; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.disruption_events
    ADD CONSTRAINT uq20_disruption_events_tenant UNIQUE (id, shg_id);


--
-- Name: production_inspections uq20_inspection_tenant; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_inspections
    ADD CONSTRAINT uq20_inspection_tenant UNIQUE (id, shg_id);


--
-- Name: inventory_movements uq20_inventory_movements_tenant; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT uq20_inventory_movements_tenant UNIQUE (id, shg_id);


--
-- Name: order_items uq20_item_version_scope; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_items
    ADD CONSTRAINT uq20_item_version_scope UNIQUE (id, product_version_id, shg_id);


--
-- Name: material_lot_commitments uq20_lot_commitment_scope; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lot_commitments
    ADD CONSTRAINT uq20_lot_commitment_scope UNIQUE (reservation_id, lot_id, shg_id);


--
-- Name: material_lots uq20_lot_material_scope; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT uq20_lot_material_scope UNIQUE (id, material_id, shg_id);


--
-- Name: material_reservations uq20_material_reservations_tenant; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT uq20_material_reservations_tenant UNIQUE (id, shg_id);


--
-- Name: member_availability uq20_member_availability_tenant; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT uq20_member_availability_tenant UNIQUE (id, shg_id);


--
-- Name: production_events uq20_production_events_tenant; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT uq20_production_events_tenant UNIQUE (id, shg_id);


--
-- Name: recovery_candidates uq20_recovery_candidates_tenant; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_candidates
    ADD CONSTRAINT uq20_recovery_candidates_tenant UNIQUE (id, shg_id);


--
-- Name: recovery_plans uq20_recovery_plans_tenant; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT uq20_recovery_plans_tenant UNIQUE (id, shg_id);


--
-- Name: production_reports uq20_report_business_event; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_reports
    ADD CONSTRAINT uq20_report_business_event UNIQUE (shg_id, business_event_key);


--
-- Name: material_reservations uq20_res_material_scope; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_reservations
    ADD CONSTRAINT uq20_res_material_scope UNIQUE (id, material_id, shg_id);


--
-- Name: stakeholders uq20_stakeholder_kind; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stakeholders
    ADD CONSTRAINT uq20_stakeholder_kind UNIQUE (id, shg_id, kind);


--
-- Name: work_allocations uq20_work_allocations_tenant; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT uq20_work_allocations_tenant UNIQUE (id, shg_id);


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
-- Name: verified_member_earnings verified_member_earnings_id_shg_id_member_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.verified_member_earnings
    ADD CONSTRAINT verified_member_earnings_id_shg_id_member_id_key UNIQUE (id, shg_id, member_id);


--
-- Name: verified_member_earnings verified_member_earnings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.verified_member_earnings
    ADD CONSTRAINT verified_member_earnings_pkey PRIMARY KEY (id);


--
-- Name: verified_member_earnings verified_member_earnings_shg_id_idempotency_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.verified_member_earnings
    ADD CONSTRAINT verified_member_earnings_shg_id_idempotency_key_key UNIQUE (shg_id, idempotency_key);


--
-- Name: work_allocations work_allocations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT work_allocations_pkey PRIMARY KEY (id);


--
-- Name: worker_daily_participation worker_daily_participation_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worker_daily_participation
    ADD CONSTRAINT worker_daily_participation_pkey PRIMARY KEY (worker_id, shg_id, work_date);


--
-- Name: worker_memberships worker_memberships_member_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worker_memberships
    ADD CONSTRAINT worker_memberships_member_id_key UNIQUE (member_id);


--
-- Name: worker_memberships worker_memberships_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worker_memberships
    ADD CONSTRAINT worker_memberships_pkey PRIMARY KEY (worker_id, shg_id);


--
-- Name: worker_memberships worker_memberships_worker_id_shg_id_member_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worker_memberships
    ADD CONSTRAINT worker_memberships_worker_id_shg_id_member_id_key UNIQUE (worker_id, shg_id, member_id);


--
-- Name: workers workers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workers
    ADD CONSTRAINT workers_pkey PRIMARY KEY (id);


--
-- Name: ix20_cash_commitment; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_cash_commitment ON public.cash_entries USING btree (commitment_id);


--
-- Name: ix20_cash_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_cash_order ON public.cash_entries USING btree (order_id);


--
-- Name: ix20_collection_report; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_collection_report ON public.production_collections USING btree (report_id);


--
-- Name: ix20_commitment_lot; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_commitment_lot ON public.material_lot_commitments USING btree (lot_id);


--
-- Name: ix20_compensation_proposal_allocation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_compensation_proposal_allocation ON public.allocation_compensation_proposals USING btree (shg_id, allocation_id);


--
-- Name: ix20_daily_shg_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_daily_shg_date ON public.worker_daily_participation USING btree (shg_id, work_date, state);


--
-- Name: ix20_deliveries_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_deliveries_order ON public.order_item_deliveries USING btree (order_id, order_item_id);


--
-- Name: ix20_delivery_finished_reservation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_delivery_finished_reservation ON public.order_item_deliveries USING btree (finished_reservation_id);


--
-- Name: ix20_earnings_member; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_earnings_member ON public.verified_member_earnings USING btree (shg_id, member_id, verified_at);


--
-- Name: ix20_equipment_batch; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_equipment_batch ON public.equipment_reservations USING btree (batch_id);


--
-- Name: ix20_finished_location; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_finished_location ON public.finished_stock_lots USING btree (shg_id, location_id, product_version_id);


--
-- Name: ix20_finished_reservation_lot; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_finished_reservation_lot ON public.finished_stock_reservations USING btree (lot_id);


--
-- Name: ix20_inspection_collection; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_inspection_collection ON public.production_inspections USING btree (collection_id);


--
-- Name: ix20_inspection_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_inspection_parent ON public.production_inspections USING btree (reinspection_of_id);


--
-- Name: ix20_inventory_movements_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_inventory_movements_scope ON public.inventory_movements USING btree (shg_id, lot_id);


--
-- Name: ix20_lot_activity_claim; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_lot_activity_claim ON public.material_lot_activity USING btree (reservation_id, lot_id);


--
-- Name: ix20_member_availability_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_member_availability_scope ON public.member_availability USING btree (shg_id, member_id);


--
-- Name: ix20_outbox_pending; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_outbox_pending ON public.business_event_outbox USING btree (event_id) WHERE (published_at IS NULL);


--
-- Name: ix20_payout_items_proposal; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_payout_items_proposal ON public.payout_items USING btree (proposal_id);


--
-- Name: ix20_payout_transaction_item; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_payout_transaction_item ON public.payout_transactions USING btree (payout_item_id);


--
-- Name: ix20_production_events_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_production_events_scope ON public.production_events USING btree (shg_id, allocation_id);


--
-- Name: ix20_quote_material; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_quote_material ON public.supplier_material_quotes USING btree (shg_id, material_id, quoted_at);


--
-- Name: ix20_receipt_line; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_receipt_line ON public.procurement_receipts USING btree (purchase_line_id);


--
-- Name: ix20_recovery_candidates_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_recovery_candidates_scope ON public.recovery_candidates USING btree (shg_id, plan_id);


--
-- Name: ix20_recovery_plans_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_recovery_plans_scope ON public.recovery_plans USING btree (shg_id, order_id);


--
-- Name: ix20_reports_alloc; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_reports_alloc ON public.production_reports USING btree (allocation_id);


--
-- Name: ix20_stakeholder_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix20_stakeholder_scope ON public.stakeholders USING btree (shg_id, kind, name);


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
-- Name: order_commitment_proofs_shg_id_order_id_quote_revision_orde_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX order_commitment_proofs_shg_id_order_id_quote_revision_orde_idx ON public.order_commitment_proofs USING btree (shg_id, order_id, quote_revision, order_item_id);


--
-- Name: uq20_cash_opening; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq20_cash_opening ON public.cash_entries USING btree (shg_id) WHERE (kind = 'opening'::text);


--
-- Name: uq20_earning_inspection; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq20_earning_inspection ON public.verified_member_earnings USING btree (allocation_id, evidence_inspection_id) WHERE (evidence_inspection_id IS NOT NULL);


--
-- Name: uq20_payout_upi_reference; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq20_payout_upi_reference ON public.payout_transactions USING btree (shg_id, external_reference) WHERE ((method = 'upi'::text) AND (reverses_id IS NULL));


--
-- Name: uq20_worker_daily_join; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq20_worker_daily_join ON public.worker_daily_participation USING btree (worker_id, work_date) WHERE (state = 'join'::text);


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
-- Name: v_expense_commitments _RETURN; Type: RULE; Schema: public; Owner: -
--

CREATE OR REPLACE VIEW public.v_expense_commitments WITH (security_invoker='true') AS
 SELECT c.id,
    c.shg_id,
    c.amount,
    (c.amount - COALESCE(sum(
        CASE
            WHEN (e.reverses_id IS NULL) THEN e.amount
            ELSE (- e.amount)
        END), (0)::numeric)) AS outstanding
   FROM (public.cash_commitments c
     LEFT JOIN public.cash_entries e ON (((e.commitment_id = c.id) AND (e.shg_id = c.shg_id))))
  GROUP BY c.id;


--
-- Name: work_allocations aa_yf20_agreed_compensation; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER aa_yf20_agreed_compensation BEFORE DELETE OR UPDATE ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_agreed_compensation();


--
-- Name: cash_commitments aa_yf20_cash_budget; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER aa_yf20_cash_budget BEFORE INSERT ON public.cash_commitments FOR EACH ROW EXECUTE FUNCTION public.yf20_cash_budget_guard();


--
-- Name: cash_entries aa_yf20_cash_budget; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER aa_yf20_cash_budget BEFORE INSERT ON public.cash_entries FOR EACH ROW EXECUTE FUNCTION public.yf20_cash_budget_guard();


--
-- Name: payout_proposals aa_yf20_cash_budget; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER aa_yf20_cash_budget BEFORE UPDATE OF approved_at ON public.payout_proposals FOR EACH ROW EXECUTE FUNCTION public.yf20_cash_budget_guard();


--
-- Name: payout_transactions aa_yf20_cash_budget; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER aa_yf20_cash_budget BEFORE INSERT ON public.payout_transactions FOR EACH ROW EXECUTE FUNCTION public.yf20_cash_budget_guard();


--
-- Name: inventory_movements aa_yf20_scope; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.inventory_movements FOR EACH ROW EXECUTE FUNCTION public.yf20_inherit_tenant('lot_id', 'material_lots');


--
-- Name: member_availability aa_yf20_scope; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.member_availability FOR EACH ROW EXECUTE FUNCTION public.yf20_inherit_tenant('member_id', 'members');


--
-- Name: production_events aa_yf20_scope; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.production_events FOR EACH ROW EXECUTE FUNCTION public.yf20_inherit_tenant('allocation_id', 'work_allocations');


--
-- Name: recovery_candidates aa_yf20_scope; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.recovery_candidates FOR EACH ROW EXECUTE FUNCTION public.yf20_inherit_tenant('plan_id', 'recovery_plans');


--
-- Name: recovery_plans aa_yf20_scope; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.recovery_plans FOR EACH ROW EXECUTE FUNCTION public.yf20_inherit_tenant('order_id', 'orders');


--
-- Name: inventory_movements ab_yf20_commitment_protection; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER ab_yf20_commitment_protection BEFORE INSERT ON public.inventory_movements FOR EACH ROW EXECUTE FUNCTION public.yf20_protect_lot_commitments();


--
-- Name: production_events ab_yf20_no_mixed_evidence; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER ab_yf20_no_mixed_evidence BEFORE INSERT ON public.production_events FOR EACH ROW EXECUTE FUNCTION public.yf20_prevent_mixed_evidence();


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
-- Name: cash_entries yf20_cash_entry_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_cash_entry_guard BEFORE INSERT ON public.cash_entries FOR EACH ROW EXECUTE FUNCTION public.yf20_cash_entry_guard();


--
-- Name: material_lot_activity yf20_check_lot_activity; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_check_lot_activity BEFORE INSERT ON public.material_lot_activity FOR EACH ROW EXECUTE FUNCTION public.yf20_check_lot_activity();


--
-- Name: production_collections yf20_collection_limit; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_collection_limit BEFORE INSERT ON public.production_collections FOR EACH ROW EXECUTE FUNCTION public.yf20_check_production_evidence();


--
-- Name: compensation_member_consents yf20_compensation_member_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_compensation_member_guard BEFORE INSERT ON public.compensation_member_consents FOR EACH ROW EXECUTE FUNCTION public.yf20_compensation_member_guard();


--
-- Name: allocation_compensation_proposals yf20_compensation_proposal_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_compensation_proposal_immutable BEFORE DELETE OR UPDATE ON public.allocation_compensation_proposals FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: order_item_deliveries yf20_delivery_quantity_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_delivery_quantity_guard BEFORE INSERT OR DELETE OR UPDATE ON public.order_item_deliveries FOR EACH ROW EXECUTE FUNCTION public.yf20_delivery_quantity_guard();


--
-- Name: verified_member_earnings yf20_earning_evidence; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_earning_evidence BEFORE INSERT ON public.verified_member_earnings FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_earning_evidence();


--
-- Name: payments yf20_evidence_delete; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_evidence_delete BEFORE DELETE ON public.payments FOR EACH ROW WHEN ((NULLIF(btrim(old.reference), ''::text) IS NOT NULL)) EXECUTE FUNCTION public.yf20_register_financial_evidence('reference');


--
-- Name: order_quote_revisions yf20_evidence_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_evidence_immutable BEFORE DELETE OR UPDATE ON public.order_quote_revisions FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: production_collections yf20_evidence_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_evidence_immutable BEFORE DELETE OR UPDATE ON public.production_collections FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: production_inspections yf20_evidence_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_evidence_immutable BEFORE DELETE OR UPDATE ON public.production_inspections FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: production_reports yf20_evidence_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_evidence_immutable BEFORE DELETE OR UPDATE ON public.production_reports FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: recovery_execution_evidence yf20_execution_evidence; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_execution_evidence BEFORE INSERT ON public.recovery_execution_evidence FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_execution_evidence();


--
-- Name: orders yf20_finished_cancellation; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_finished_cancellation BEFORE UPDATE OF status ON public.orders FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_finished_cancellation();


--
-- Name: finished_stock_reservations yf20_finished_claim_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_finished_claim_guard BEFORE INSERT OR DELETE OR UPDATE ON public.finished_stock_reservations FOR EACH ROW EXECUTE FUNCTION public.yf20_finished_claim_guard();


--
-- Name: order_item_deliveries yf20_finished_dispatch_guard; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_finished_dispatch_guard BEFORE INSERT ON public.order_item_deliveries FOR EACH ROW EXECUTE FUNCTION public.yf20_finished_dispatch_guard();


--
-- Name: finished_stock_lots yf20_finished_lot_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_finished_lot_immutable BEFORE DELETE OR UPDATE ON public.finished_stock_lots FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: finished_stock_lots yf20_finished_stock_evidence; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_finished_stock_evidence BEFORE INSERT ON public.finished_stock_lots FOR EACH ROW EXECUTE FUNCTION public.yf20_finished_stock_evidence();


--
-- Name: cash_entries yf20_global_evidence; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_global_evidence AFTER INSERT ON public.cash_entries FOR EACH ROW EXECUTE FUNCTION public.yf20_register_financial_evidence('evidence_ref');


--
-- Name: payments yf20_global_evidence; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_global_evidence AFTER INSERT OR UPDATE ON public.payments FOR EACH ROW EXECUTE FUNCTION public.yf20_register_financial_evidence('reference');


--
-- Name: payout_transactions yf20_global_evidence; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_global_evidence AFTER INSERT ON public.payout_transactions FOR EACH ROW EXECUTE FUNCTION public.yf20_register_financial_evidence('external_reference');


--
-- Name: material_reservations yf20_guard_claimed_reservation; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_guard_claimed_reservation BEFORE UPDATE ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_claimed_reservation();


--
-- Name: material_reservations yf20_guard_order_release; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_guard_order_release BEFORE INSERT ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_order_release();


--
-- Name: orders yf20_guard_order_release; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_guard_order_release BEFORE UPDATE OF status ON public.orders FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_order_release();


--
-- Name: work_allocations yf20_guard_order_release; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_guard_order_release BEFORE INSERT ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_order_release();


--
-- Name: business_events yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.business_events FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: cash_commitments yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.cash_commitments FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: cash_entries yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.cash_entries FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: compensation_adjustment_authorizations yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.compensation_adjustment_authorizations FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: compensation_member_consents yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.compensation_member_consents FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: financial_policies yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.financial_policies FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: order_commitment_proofs yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.order_commitment_proofs FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: payout_eligible_members yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.payout_eligible_members FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: payout_items yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.payout_items FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: payout_transactions yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.payout_transactions FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: payout_votes yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.payout_votes FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: recovery_execution_evidence yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.recovery_execution_evidence FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: shg_settings_revisions yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.shg_settings_revisions FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: verified_member_earnings yf20_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_immutable BEFORE DELETE OR UPDATE ON public.verified_member_earnings FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: production_inspections yf20_inspection_limit; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_inspection_limit BEFORE INSERT ON public.production_inspections FOR EACH ROW EXECUTE FUNCTION public.yf20_check_production_evidence();


--
-- Name: payments yf20_legacy_member_payment; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_legacy_member_payment BEFORE INSERT OR DELETE OR UPDATE ON public.payments FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_legacy_member_payment();


--
-- Name: material_lot_activity yf20_lot_activity_history; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_lot_activity_history BEFORE DELETE OR UPDATE ON public.material_lot_activity FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: material_lot_commitments yf20_lot_commitment; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_lot_commitment BEFORE INSERT ON public.material_lot_commitments FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_lot_commitment();


--
-- Name: business_events yf20_outbox; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_outbox AFTER INSERT ON public.business_events FOR EACH ROW EXECUTE FUNCTION public.yf20_enqueue_event();


--
-- Name: payout_proposals yf20_payout_approval; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_payout_approval BEFORE INSERT OR DELETE OR UPDATE ON public.payout_proposals FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_payout_proposal();


--
-- Name: payout_transactions yf20_payout_balance; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_payout_balance BEFORE INSERT ON public.payout_transactions FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_payout_transaction();


--
-- Name: payout_eligible_members yf20_payout_freeze; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_payout_freeze BEFORE INSERT ON public.payout_eligible_members FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_payout_snapshot();


--
-- Name: payout_items yf20_payout_freeze; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_payout_freeze BEFORE INSERT ON public.payout_items FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_payout_snapshot();


--
-- Name: payout_votes yf20_payout_freeze; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_payout_freeze BEFORE INSERT ON public.payout_votes FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_payout_snapshot();


--
-- Name: material_lot_activity yf20_post_lot_activity; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_post_lot_activity AFTER INSERT ON public.material_lot_activity FOR EACH ROW EXECUTE FUNCTION public.yf20_post_lot_activity();


--
-- Name: procurement_receipts yf20_receipt_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_receipt_immutable BEFORE DELETE OR UPDATE ON public.procurement_receipts FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: procurement_receipts yf20_receipt_quantity; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_receipt_quantity BEFORE INSERT ON public.procurement_receipts FOR EACH ROW EXECUTE FUNCTION public.yf20_receipt_quantity();


--
-- Name: recovery_plans yf20_recovery_cutover; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_recovery_cutover BEFORE INSERT OR UPDATE ON public.recovery_plans FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_recovery_cutover();


--
-- Name: production_reports yf20_report_quantity; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_report_quantity BEFORE INSERT ON public.production_reports FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_report_quantity();


--
-- Name: material_lot_commitments yf20_resource_history; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_resource_history BEFORE DELETE OR UPDATE ON public.material_lot_commitments FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: recovery_resource_snapshots yf20_resource_history; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_resource_history BEFORE DELETE OR UPDATE ON public.recovery_resource_snapshots FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: shgs yf20_settings_record; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_settings_record AFTER INSERT OR UPDATE ON public.shgs FOR EACH ROW EXECUTE FUNCTION public.yf20_settings_record();


--
-- Name: shgs yf20_settings_version; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_settings_version BEFORE INSERT OR UPDATE ON public.shgs FOR EACH ROW EXECUTE FUNCTION public.yf20_settings_version();


--
-- Name: order_items yf20_supplemental_draft_delete; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf20_supplemental_draft_delete BEFORE DELETE ON public.order_items FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_order_line_delete();


--
-- Name: compensation_adjustment_authorizations yf21_adjustment_decision; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf21_adjustment_decision BEFORE INSERT ON public.compensation_adjustment_authorizations FOR EACH ROW EXECUTE FUNCTION public.yf21_compensation_decision();


--
-- Name: recovery_execution_evidence yf21_execution_links; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf21_execution_links BEFORE INSERT ON public.recovery_execution_evidence FOR EACH ROW EXECUTE FUNCTION public.yf21_recovery_execution_links();


--
-- Name: recovery_candidates yf21_freeze_consent_subject; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf21_freeze_consent_subject BEFORE UPDATE ON public.recovery_candidates FOR EACH ROW EXECUTE FUNCTION public.yf21_freeze_consented_candidate();


--
-- Name: payout_proposals yf21_freeze_vote_subject; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf21_freeze_vote_subject BEFORE UPDATE ON public.payout_proposals FOR EACH ROW EXECUTE FUNCTION public.yf21_compensation_decision();


--
-- Name: recovery_candidate_consents yf21_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf21_immutable BEFORE DELETE OR UPDATE ON public.recovery_candidate_consents FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();


--
-- Name: recovery_candidate_consents yf21_lock_consent_subject; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER yf21_lock_consent_subject BEFORE INSERT ON public.recovery_candidate_consents FOR EACH ROW EXECUTE FUNCTION public.yf21_freeze_consented_candidate();


--
-- Name: ai_tool_calls ai_tool_calls_order_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_tool_calls
    ADD CONSTRAINT ai_tool_calls_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);


--
-- Name: allocation_compensation_proposals allocation_compensation_propo_allocation_id_member_id_shg__fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.allocation_compensation_proposals
    ADD CONSTRAINT allocation_compensation_propo_allocation_id_member_id_shg__fkey FOREIGN KEY (allocation_id, member_id, shg_id) REFERENCES public.work_allocations(id, member_id, shg_id);


--
-- Name: allocation_compensation_proposals allocation_compensation_proposals_proposed_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.allocation_compensation_proposals
    ADD CONSTRAINT allocation_compensation_proposals_proposed_by_shg_id_fkey FOREIGN KEY (proposed_by, shg_id) REFERENCES public.users(id, shg_id);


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
-- Name: business_event_outbox business_event_outbox_event_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_event_outbox
    ADD CONSTRAINT business_event_outbox_event_id_shg_id_fkey FOREIGN KEY (event_id, shg_id) REFERENCES public.business_events(id, shg_id);


--
-- Name: business_events business_events_actor_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_events
    ADD CONSTRAINT business_events_actor_id_shg_id_fkey FOREIGN KEY (actor_id, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: business_events business_events_order_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_events
    ADD CONSTRAINT business_events_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);


--
-- Name: business_events business_events_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_events
    ADD CONSTRAINT business_events_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: cash_commitments cash_commitments_recorded_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_commitments
    ADD CONSTRAINT cash_commitments_recorded_by_shg_id_fkey FOREIGN KEY (recorded_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: cash_commitments cash_commitments_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_commitments
    ADD CONSTRAINT cash_commitments_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: cash_entries cash_entries_commitment_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_entries
    ADD CONSTRAINT cash_entries_commitment_id_shg_id_fkey FOREIGN KEY (commitment_id, shg_id) REFERENCES public.cash_commitments(id, shg_id);


--
-- Name: cash_entries cash_entries_order_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_entries
    ADD CONSTRAINT cash_entries_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);


--
-- Name: cash_entries cash_entries_reverses_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_entries
    ADD CONSTRAINT cash_entries_reverses_id_shg_id_fkey FOREIGN KEY (reverses_id, shg_id) REFERENCES public.cash_entries(id, shg_id);


--
-- Name: cash_entries cash_entries_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_entries
    ADD CONSTRAINT cash_entries_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: cash_entries cash_entries_verified_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cash_entries
    ADD CONSTRAINT cash_entries_verified_by_shg_id_fkey FOREIGN KEY (verified_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: compensation_adjustment_authorizations compensation_adjustment_autho_proposal_id_shg_id_member_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.compensation_adjustment_authorizations
    ADD CONSTRAINT compensation_adjustment_autho_proposal_id_shg_id_member_id_fkey FOREIGN KEY (proposal_id, shg_id, member_id) REFERENCES public.compensation_member_consents(proposal_id, shg_id, member_id);


--
-- Name: compensation_adjustment_authorizations compensation_adjustment_authorization_authorized_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.compensation_adjustment_authorizations
    ADD CONSTRAINT compensation_adjustment_authorization_authorized_by_shg_id_fkey FOREIGN KEY (authorized_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: compensation_member_consents compensation_member_consents_consented_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.compensation_member_consents
    ADD CONSTRAINT compensation_member_consents_consented_by_shg_id_fkey FOREIGN KEY (consented_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: compensation_member_consents compensation_member_consents_proposal_id_shg_id_member_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.compensation_member_consents
    ADD CONSTRAINT compensation_member_consents_proposal_id_shg_id_member_id_fkey FOREIGN KEY (proposal_id, shg_id, member_id) REFERENCES public.allocation_compensation_proposals(id, shg_id, member_id);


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
-- Name: equipment equipment_location_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT equipment_location_id_shg_id_fkey FOREIGN KEY (location_id, shg_id) REFERENCES public.stock_locations(id, shg_id);


--
-- Name: equipment_reservations equipment_reservations_batch_id_order_item_id_product_vers_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment_reservations
    ADD CONSTRAINT equipment_reservations_batch_id_order_item_id_product_vers_fkey FOREIGN KEY (batch_id, order_item_id, product_version_id, shg_id) REFERENCES public.production_batches(id, order_item_id, product_version_id, shg_id);


--
-- Name: equipment_reservations equipment_reservations_equipment_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment_reservations
    ADD CONSTRAINT equipment_reservations_equipment_id_shg_id_fkey FOREIGN KEY (equipment_id, shg_id) REFERENCES public.equipment(id, shg_id);


--
-- Name: equipment equipment_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment
    ADD CONSTRAINT equipment_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: financial_evidence_keys financial_evidence_keys_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.financial_evidence_keys
    ADD CONSTRAINT financial_evidence_keys_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: financial_policies financial_policies_created_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.financial_policies
    ADD CONSTRAINT financial_policies_created_by_shg_id_fkey FOREIGN KEY (created_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: financial_policies financial_policies_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.financial_policies
    ADD CONSTRAINT financial_policies_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: finished_stock_lots finished_stock_lots_inspection_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.finished_stock_lots
    ADD CONSTRAINT finished_stock_lots_inspection_id_shg_id_fkey FOREIGN KEY (inspection_id, shg_id) REFERENCES public.production_inspections(id, shg_id);


--
-- Name: finished_stock_lots finished_stock_lots_location_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.finished_stock_lots
    ADD CONSTRAINT finished_stock_lots_location_id_shg_id_fkey FOREIGN KEY (location_id, shg_id) REFERENCES public.stock_locations(id, shg_id);


--
-- Name: finished_stock_lots finished_stock_lots_product_version_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.finished_stock_lots
    ADD CONSTRAINT finished_stock_lots_product_version_id_shg_id_fkey FOREIGN KEY (product_version_id, shg_id) REFERENCES public.product_versions(id, shg_id);


--
-- Name: finished_stock_reservations finished_stock_reservations_lot_id_product_version_id_shg__fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.finished_stock_reservations
    ADD CONSTRAINT finished_stock_reservations_lot_id_product_version_id_shg__fkey FOREIGN KEY (lot_id, product_version_id, shg_id) REFERENCES public.finished_stock_lots(id, product_version_id, shg_id);


--
-- Name: finished_stock_reservations finished_stock_reservations_order_item_id_product_version__fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.finished_stock_reservations
    ADD CONSTRAINT finished_stock_reservations_order_item_id_product_version__fkey FOREIGN KEY (order_item_id, product_version_id, shg_id) REFERENCES public.order_items(id, product_version_id, shg_id);


--
-- Name: work_allocations fk20_allocation_item_version; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT fk20_allocation_item_version FOREIGN KEY (order_item_id, product_version_id, shg_id) REFERENCES public.order_items(id, product_version_id, shg_id);


--
-- Name: work_allocations fk20_allocation_task_version; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.work_allocations
    ADD CONSTRAINT fk20_allocation_task_version FOREIGN KEY (task_id, product_version_id) REFERENCES public.product_tasks(id, product_version_id);


--
-- Name: order_item_deliveries fk20_delivery_finished_reservation; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_item_deliveries
    ADD CONSTRAINT fk20_delivery_finished_reservation FOREIGN KEY (finished_reservation_id, order_item_id, shg_id) REFERENCES public.finished_stock_reservations(id, order_item_id, shg_id);


--
-- Name: inventory_movements fk20_inventory_movements_created_by; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT fk20_inventory_movements_created_by FOREIGN KEY (created_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: inventory_movements fk20_inventory_movements_parent; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT fk20_inventory_movements_parent FOREIGN KEY (lot_id, shg_id) REFERENCES public.material_lots(id, shg_id);


--
-- Name: inventory_movements fk20_inventory_movements_production_event_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT fk20_inventory_movements_production_event_id FOREIGN KEY (production_event_id, shg_id) REFERENCES public.production_events(id, shg_id);


--
-- Name: inventory_movements fk20_inventory_movements_reservation_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT fk20_inventory_movements_reservation_id FOREIGN KEY (reservation_id, shg_id) REFERENCES public.material_reservations(id, shg_id);


--
-- Name: inventory_movements fk20_inventory_movements_reverses_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT fk20_inventory_movements_reverses_id FOREIGN KEY (reverses_id, shg_id) REFERENCES public.inventory_movements(id, shg_id);


--
-- Name: material_lots fk20_lot_location; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lots
    ADD CONSTRAINT fk20_lot_location FOREIGN KEY (location_id, shg_id) REFERENCES public.stock_locations(id, shg_id);


--
-- Name: member_availability fk20_member_availability_confirmed_by; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT fk20_member_availability_confirmed_by FOREIGN KEY (confirmed_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: member_availability fk20_member_availability_parent; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_availability
    ADD CONSTRAINT fk20_member_availability_parent FOREIGN KEY (member_id, shg_id) REFERENCES public.members(id, shg_id);


--
-- Name: inventory_movements fk20_movement_claim_event; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inventory_movements
    ADD CONSTRAINT fk20_movement_claim_event FOREIGN KEY (claim_activity_id, shg_id) REFERENCES public.material_lot_activity(id, shg_id);


--
-- Name: production_events fk20_production_events_parent; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT fk20_production_events_parent FOREIGN KEY (allocation_id, shg_id) REFERENCES public.work_allocations(id, shg_id);


--
-- Name: production_events fk20_production_events_recorded_by; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT fk20_production_events_recorded_by FOREIGN KEY (recorded_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: production_events fk20_production_events_rework_of_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT fk20_production_events_rework_of_id FOREIGN KEY (rework_of_id, shg_id) REFERENCES public.production_events(id, shg_id);


--
-- Name: production_events fk20_production_events_voided_by; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_events
    ADD CONSTRAINT fk20_production_events_voided_by FOREIGN KEY (voided_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: procurement_orders fk20_purchase_supplier_kind; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_orders
    ADD CONSTRAINT fk20_purchase_supplier_kind FOREIGN KEY (supplier_id, shg_id, supplier_kind) REFERENCES public.stakeholders(id, shg_id, kind);


--
-- Name: supplier_material_quotes fk20_quote_supplier_kind; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.supplier_material_quotes
    ADD CONSTRAINT fk20_quote_supplier_kind FOREIGN KEY (supplier_id, shg_id, supplier_kind) REFERENCES public.stakeholders(id, shg_id, kind);


--
-- Name: recovery_candidates fk20_recovery_candidates_parent; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_candidates
    ADD CONSTRAINT fk20_recovery_candidates_parent FOREIGN KEY (plan_id, shg_id) REFERENCES public.recovery_plans(id, shg_id);


--
-- Name: recovery_plans fk20_recovery_plans_approved_by; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT fk20_recovery_plans_approved_by FOREIGN KEY (approved_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: recovery_plans fk20_recovery_plans_created_by; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT fk20_recovery_plans_created_by FOREIGN KEY (created_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: recovery_plans fk20_recovery_plans_disruption_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT fk20_recovery_plans_disruption_id FOREIGN KEY (disruption_id, shg_id) REFERENCES public.disruption_events(id, shg_id);


--
-- Name: recovery_plans fk20_recovery_plans_parent; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_plans
    ADD CONSTRAINT fk20_recovery_plans_parent FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);


--
-- Name: compensation_adjustment_authorizations fk21_authorization_collective; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.compensation_adjustment_authorizations
    ADD CONSTRAINT fk21_authorization_collective FOREIGN KEY (collective_proposal_id, shg_id) REFERENCES public.payout_proposals(id, shg_id);


--
-- Name: payout_proposals fk21_collective_compensation; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_proposals
    ADD CONSTRAINT fk21_collective_compensation FOREIGN KEY (compensation_proposal_id, shg_id) REFERENCES public.allocation_compensation_proposals(id, shg_id);


--
-- Name: recovery_execution_evidence fk21_execution_consent; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_execution_evidence
    ADD CONSTRAINT fk21_execution_consent FOREIGN KEY (consent_id, candidate_id, plan_id, shg_id) REFERENCES public.recovery_candidate_consents(id, candidate_id, plan_id, shg_id);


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
-- Name: material_lot_activity material_lot_activity_actor_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lot_activity
    ADD CONSTRAINT material_lot_activity_actor_id_shg_id_fkey FOREIGN KEY (actor_id, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: material_lot_activity material_lot_activity_reservation_id_lot_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lot_activity
    ADD CONSTRAINT material_lot_activity_reservation_id_lot_id_shg_id_fkey FOREIGN KEY (reservation_id, lot_id, shg_id) REFERENCES public.material_lot_commitments(reservation_id, lot_id, shg_id);


--
-- Name: material_lot_commitments material_lot_commitments_lot_id_material_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lot_commitments
    ADD CONSTRAINT material_lot_commitments_lot_id_material_id_shg_id_fkey FOREIGN KEY (lot_id, material_id, shg_id) REFERENCES public.material_lots(id, material_id, shg_id);


--
-- Name: material_lot_commitments material_lot_commitments_reservation_id_material_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.material_lot_commitments
    ADD CONSTRAINT material_lot_commitments_reservation_id_material_id_shg_id_fkey FOREIGN KEY (reservation_id, material_id, shg_id) REFERENCES public.material_reservations(id, material_id, shg_id);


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
-- Name: onboarding_sessions onboarding_sessions_confirmed_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.onboarding_sessions
    ADD CONSTRAINT onboarding_sessions_confirmed_by_shg_id_fkey FOREIGN KEY (confirmed_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: onboarding_sessions onboarding_sessions_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.onboarding_sessions
    ADD CONSTRAINT onboarding_sessions_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: operation_requests operation_requests_actor_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.operation_requests
    ADD CONSTRAINT operation_requests_actor_id_shg_id_fkey FOREIGN KEY (actor_id, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: order_commitment_proofs order_commitment_proofs_allocation_id_order_item_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_commitment_proofs
    ADD CONSTRAINT order_commitment_proofs_allocation_id_order_item_id_shg_id_fkey FOREIGN KEY (allocation_id, order_item_id, shg_id) REFERENCES public.work_allocations(id, order_item_id, shg_id);


--
-- Name: order_commitment_proofs order_commitment_proofs_order_item_id_order_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_commitment_proofs
    ADD CONSTRAINT order_commitment_proofs_order_item_id_order_id_shg_id_fkey FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES public.order_items(id, order_id, shg_id);


--
-- Name: order_commitment_proofs order_commitment_proofs_reservation_id_order_item_id_shg_i_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_commitment_proofs
    ADD CONSTRAINT order_commitment_proofs_reservation_id_order_item_id_shg_i_fkey FOREIGN KEY (reservation_id, order_item_id, shg_id) REFERENCES public.material_reservations(id, order_item_id, shg_id);


--
-- Name: order_commitment_proofs order_commitment_proofs_shg_id_order_id_quote_revision_ord_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_commitment_proofs
    ADD CONSTRAINT order_commitment_proofs_shg_id_order_id_quote_revision_ord_fkey FOREIGN KEY (shg_id, order_id, quote_revision, order_version) REFERENCES public.order_quote_revisions(shg_id, order_id, revision, order_version);


--
-- Name: order_item_deliveries order_item_deliveries_dispatched_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_item_deliveries
    ADD CONSTRAINT order_item_deliveries_dispatched_by_shg_id_fkey FOREIGN KEY (dispatched_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: order_item_deliveries order_item_deliveries_order_item_id_order_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_item_deliveries
    ADD CONSTRAINT order_item_deliveries_order_item_id_order_id_shg_id_fkey FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES public.order_items(id, order_id, shg_id);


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
-- Name: order_quote_revisions order_quote_revisions_created_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_quote_revisions
    ADD CONSTRAINT order_quote_revisions_created_by_shg_id_fkey FOREIGN KEY (created_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: order_quote_revisions order_quote_revisions_order_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.order_quote_revisions
    ADD CONSTRAINT order_quote_revisions_order_id_shg_id_fkey FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id);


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
-- Name: payout_eligible_members payout_eligible_members_member_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_eligible_members
    ADD CONSTRAINT payout_eligible_members_member_id_shg_id_fkey FOREIGN KEY (member_id, shg_id) REFERENCES public.members(id, shg_id);


--
-- Name: payout_eligible_members payout_eligible_members_proposal_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_eligible_members
    ADD CONSTRAINT payout_eligible_members_proposal_id_shg_id_fkey FOREIGN KEY (proposal_id, shg_id) REFERENCES public.payout_proposals(id, shg_id);


--
-- Name: payout_items payout_items_earning_id_shg_id_member_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_items
    ADD CONSTRAINT payout_items_earning_id_shg_id_member_id_fkey FOREIGN KEY (earning_id, shg_id, member_id) REFERENCES public.verified_member_earnings(id, shg_id, member_id);


--
-- Name: payout_items payout_items_member_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_items
    ADD CONSTRAINT payout_items_member_id_shg_id_fkey FOREIGN KEY (member_id, shg_id) REFERENCES public.members(id, shg_id);


--
-- Name: payout_items payout_items_proposal_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_items
    ADD CONSTRAINT payout_items_proposal_id_shg_id_fkey FOREIGN KEY (proposal_id, shg_id) REFERENCES public.payout_proposals(id, shg_id);


--
-- Name: payout_proposals payout_proposals_proposed_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_proposals
    ADD CONSTRAINT payout_proposals_proposed_by_shg_id_fkey FOREIGN KEY (proposed_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: payout_proposals payout_proposals_shg_id_policy_version_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_proposals
    ADD CONSTRAINT payout_proposals_shg_id_policy_version_fkey FOREIGN KEY (shg_id, policy_version) REFERENCES public.financial_policies(shg_id, version);


--
-- Name: payout_transactions payout_transactions_payout_item_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_transactions
    ADD CONSTRAINT payout_transactions_payout_item_id_shg_id_fkey FOREIGN KEY (payout_item_id, shg_id) REFERENCES public.payout_items(id, shg_id);


--
-- Name: payout_transactions payout_transactions_recorded_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_transactions
    ADD CONSTRAINT payout_transactions_recorded_by_shg_id_fkey FOREIGN KEY (recorded_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: payout_transactions payout_transactions_reverses_id_payout_item_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_transactions
    ADD CONSTRAINT payout_transactions_reverses_id_payout_item_id_shg_id_fkey FOREIGN KEY (reverses_id, payout_item_id, shg_id) REFERENCES public.payout_transactions(id, payout_item_id, shg_id);


--
-- Name: payout_votes payout_votes_proposal_id_member_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_votes
    ADD CONSTRAINT payout_votes_proposal_id_member_id_shg_id_fkey FOREIGN KEY (proposal_id, member_id, shg_id) REFERENCES public.payout_eligible_members(proposal_id, member_id, shg_id);


--
-- Name: payout_votes payout_votes_recorded_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payout_votes
    ADD CONSTRAINT payout_votes_recorded_by_shg_id_fkey FOREIGN KEY (recorded_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: procurement_lines procurement_lines_material_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_lines
    ADD CONSTRAINT procurement_lines_material_id_shg_id_fkey FOREIGN KEY (material_id, shg_id) REFERENCES public.materials(id, shg_id);


--
-- Name: procurement_lines procurement_lines_purchase_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_lines
    ADD CONSTRAINT procurement_lines_purchase_id_shg_id_fkey FOREIGN KEY (purchase_id, shg_id) REFERENCES public.procurement_orders(id, shg_id);


--
-- Name: procurement_orders procurement_orders_supplier_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_orders
    ADD CONSTRAINT procurement_orders_supplier_id_shg_id_fkey FOREIGN KEY (supplier_id, shg_id) REFERENCES public.stakeholders(id, shg_id);


--
-- Name: procurement_receipts procurement_receipts_lot_id_material_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_receipts
    ADD CONSTRAINT procurement_receipts_lot_id_material_id_shg_id_fkey FOREIGN KEY (lot_id, material_id, shg_id) REFERENCES public.material_lots(id, material_id, shg_id);


--
-- Name: procurement_receipts procurement_receipts_purchase_line_id_material_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_receipts
    ADD CONSTRAINT procurement_receipts_purchase_line_id_material_id_shg_id_fkey FOREIGN KEY (purchase_line_id, material_id, shg_id) REFERENCES public.procurement_lines(id, material_id, shg_id);


--
-- Name: procurement_receipts procurement_receipts_verified_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.procurement_receipts
    ADD CONSTRAINT procurement_receipts_verified_by_shg_id_fkey FOREIGN KEY (verified_by, shg_id) REFERENCES public.users(id, shg_id);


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
-- Name: production_batches production_batches_order_item_id_product_version_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_batches
    ADD CONSTRAINT production_batches_order_item_id_product_version_id_shg_id_fkey FOREIGN KEY (order_item_id, product_version_id, shg_id) REFERENCES public.order_items(id, product_version_id, shg_id);


--
-- Name: production_collections production_collections_collected_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_collections
    ADD CONSTRAINT production_collections_collected_by_shg_id_fkey FOREIGN KEY (collected_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: production_collections production_collections_report_id_batch_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_collections
    ADD CONSTRAINT production_collections_report_id_batch_id_shg_id_fkey FOREIGN KEY (report_id, batch_id, shg_id) REFERENCES public.production_reports(id, batch_id, shg_id);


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
-- Name: production_inspections production_inspections_collection_id_batch_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_inspections
    ADD CONSTRAINT production_inspections_collection_id_batch_id_shg_id_fkey FOREIGN KEY (collection_id, batch_id, shg_id) REFERENCES public.production_collections(id, batch_id, shg_id);


--
-- Name: production_inspections production_inspections_inspected_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_inspections
    ADD CONSTRAINT production_inspections_inspected_by_shg_id_fkey FOREIGN KEY (inspected_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: production_inspections production_inspections_reinspection_of_id_batch_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_inspections
    ADD CONSTRAINT production_inspections_reinspection_of_id_batch_id_shg_id_fkey FOREIGN KEY (reinspection_of_id, batch_id, shg_id) REFERENCES public.production_inspections(id, batch_id, shg_id);


--
-- Name: production_reports production_reports_allocation_id_order_item_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_reports
    ADD CONSTRAINT production_reports_allocation_id_order_item_id_shg_id_fkey FOREIGN KEY (allocation_id, order_item_id, shg_id) REFERENCES public.work_allocations(id, order_item_id, shg_id);


--
-- Name: production_reports production_reports_batch_id_order_item_id_product_version__fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_reports
    ADD CONSTRAINT production_reports_batch_id_order_item_id_product_version__fkey FOREIGN KEY (batch_id, order_item_id, product_version_id, shg_id) REFERENCES public.production_batches(id, order_item_id, product_version_id, shg_id);


--
-- Name: production_reports production_reports_reported_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.production_reports
    ADD CONSTRAINT production_reports_reported_by_shg_id_fkey FOREIGN KEY (reported_by, shg_id) REFERENCES public.users(id, shg_id);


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
-- Name: recovery_candidate_consents recovery_candidate_consents_actor_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_candidate_consents
    ADD CONSTRAINT recovery_candidate_consents_actor_id_shg_id_fkey FOREIGN KEY (actor_id, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: recovery_candidate_consents recovery_candidate_consents_candidate_id_plan_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_candidate_consents
    ADD CONSTRAINT recovery_candidate_consents_candidate_id_plan_id_shg_id_fkey FOREIGN KEY (candidate_id, plan_id, shg_id) REFERENCES public.recovery_candidates(id, plan_id, shg_id);


--
-- Name: recovery_candidates recovery_candidates_plan_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_candidates
    ADD CONSTRAINT recovery_candidates_plan_id_fkey FOREIGN KEY (plan_id) REFERENCES public.recovery_plans(id);


--
-- Name: recovery_execution_evidence recovery_execution_evidence_approved_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_execution_evidence
    ADD CONSTRAINT recovery_execution_evidence_approved_by_shg_id_fkey FOREIGN KEY (approved_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: recovery_execution_evidence recovery_execution_evidence_candidate_id_plan_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_execution_evidence
    ADD CONSTRAINT recovery_execution_evidence_candidate_id_plan_id_shg_id_fkey FOREIGN KEY (candidate_id, plan_id, shg_id) REFERENCES public.recovery_candidates(id, plan_id, shg_id);


--
-- Name: recovery_execution_evidence recovery_execution_evidence_execution_event_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_execution_evidence
    ADD CONSTRAINT recovery_execution_evidence_execution_event_id_fkey FOREIGN KEY (execution_event_id) REFERENCES public.business_events(id);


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
-- Name: recovery_resource_snapshots recovery_resource_snapshots_plan_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recovery_resource_snapshots
    ADD CONSTRAINT recovery_resource_snapshots_plan_id_shg_id_fkey FOREIGN KEY (plan_id, shg_id) REFERENCES public.recovery_plans(id, shg_id);


--
-- Name: shg_role_assignments shg_role_assignments_user_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.shg_role_assignments
    ADD CONSTRAINT shg_role_assignments_user_id_shg_id_fkey FOREIGN KEY (user_id, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: shg_settings_revisions shg_settings_revisions_actor_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.shg_settings_revisions
    ADD CONSTRAINT shg_settings_revisions_actor_id_shg_id_fkey FOREIGN KEY (actor_id, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: shg_settings_revisions shg_settings_revisions_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.shg_settings_revisions
    ADD CONSTRAINT shg_settings_revisions_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: stakeholders stakeholders_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stakeholders
    ADD CONSTRAINT stakeholders_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: stock_locations stock_locations_member_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_locations
    ADD CONSTRAINT stock_locations_member_id_shg_id_fkey FOREIGN KEY (member_id, shg_id) REFERENCES public.members(id, shg_id);


--
-- Name: stock_locations stock_locations_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_locations
    ADD CONSTRAINT stock_locations_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: supplier_material_quotes supplier_material_quotes_material_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.supplier_material_quotes
    ADD CONSTRAINT supplier_material_quotes_material_id_shg_id_fkey FOREIGN KEY (material_id, shg_id) REFERENCES public.materials(id, shg_id);


--
-- Name: supplier_material_quotes supplier_material_quotes_supplier_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.supplier_material_quotes
    ADD CONSTRAINT supplier_material_quotes_supplier_id_shg_id_fkey FOREIGN KEY (supplier_id, shg_id) REFERENCES public.stakeholders(id, shg_id);


--
-- Name: users users_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_shg_id_fkey FOREIGN KEY (shg_id) REFERENCES public.shgs(id);


--
-- Name: verified_member_earnings verified_member_earnings_allocation_id_member_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.verified_member_earnings
    ADD CONSTRAINT verified_member_earnings_allocation_id_member_id_shg_id_fkey FOREIGN KEY (allocation_id, member_id, shg_id) REFERENCES public.work_allocations(id, member_id, shg_id);


--
-- Name: verified_member_earnings verified_member_earnings_evidence_inspection_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.verified_member_earnings
    ADD CONSTRAINT verified_member_earnings_evidence_inspection_id_shg_id_fkey FOREIGN KEY (evidence_inspection_id, shg_id) REFERENCES public.production_inspections(id, shg_id);


--
-- Name: verified_member_earnings verified_member_earnings_member_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.verified_member_earnings
    ADD CONSTRAINT verified_member_earnings_member_id_shg_id_fkey FOREIGN KEY (member_id, shg_id) REFERENCES public.members(id, shg_id);


--
-- Name: verified_member_earnings verified_member_earnings_verified_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.verified_member_earnings
    ADD CONSTRAINT verified_member_earnings_verified_by_shg_id_fkey FOREIGN KEY (verified_by, shg_id) REFERENCES public.users(id, shg_id);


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
-- Name: worker_daily_participation worker_daily_participation_recorded_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worker_daily_participation
    ADD CONSTRAINT worker_daily_participation_recorded_by_shg_id_fkey FOREIGN KEY (recorded_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: worker_daily_participation worker_daily_participation_worker_id_shg_id_member_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worker_daily_participation
    ADD CONSTRAINT worker_daily_participation_worker_id_shg_id_member_id_fkey FOREIGN KEY (worker_id, shg_id, member_id) REFERENCES public.worker_memberships(worker_id, shg_id, member_id);


--
-- Name: worker_memberships worker_memberships_member_id_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worker_memberships
    ADD CONSTRAINT worker_memberships_member_id_shg_id_fkey FOREIGN KEY (member_id, shg_id) REFERENCES public.members(id, shg_id);


--
-- Name: worker_memberships worker_memberships_verified_by_shg_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worker_memberships
    ADD CONSTRAINT worker_memberships_verified_by_shg_id_fkey FOREIGN KEY (verified_by, shg_id) REFERENCES public.users(id, shg_id);


--
-- Name: worker_memberships worker_memberships_worker_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worker_memberships
    ADD CONSTRAINT worker_memberships_worker_id_fkey FOREIGN KEY (worker_id) REFERENCES public.workers(id);


--
-- Name: ai_tool_calls; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.ai_tool_calls ENABLE ROW LEVEL SECURITY;

--
-- Name: allocation_compensation_proposals; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.allocation_compensation_proposals ENABLE ROW LEVEL SECURITY;

--
-- Name: audit_events; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.audit_events ENABLE ROW LEVEL SECURITY;

--
-- Name: bom_items; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.bom_items ENABLE ROW LEVEL SECURITY;

--
-- Name: business_event_outbox; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.business_event_outbox ENABLE ROW LEVEL SECURITY;

--
-- Name: business_events; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.business_events ENABLE ROW LEVEL SECURITY;

--
-- Name: cash_commitments; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.cash_commitments ENABLE ROW LEVEL SECURITY;

--
-- Name: cash_entries; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.cash_entries ENABLE ROW LEVEL SECURITY;

--
-- Name: compensation_adjustment_authorizations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.compensation_adjustment_authorizations ENABLE ROW LEVEL SECURITY;

--
-- Name: compensation_member_consents; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.compensation_member_consents ENABLE ROW LEVEL SECURITY;

--
-- Name: disruption_events; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.disruption_events ENABLE ROW LEVEL SECURITY;

--
-- Name: equipment; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.equipment ENABLE ROW LEVEL SECURITY;

--
-- Name: equipment_reservations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.equipment_reservations ENABLE ROW LEVEL SECURITY;

--
-- Name: financial_evidence_keys; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.financial_evidence_keys ENABLE ROW LEVEL SECURITY;

--
-- Name: financial_policies; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.financial_policies ENABLE ROW LEVEL SECURITY;

--
-- Name: finished_stock_lots; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.finished_stock_lots ENABLE ROW LEVEL SECURITY;

--
-- Name: finished_stock_reservations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.finished_stock_reservations ENABLE ROW LEVEL SECURITY;

--
-- Name: inventory_movements; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.inventory_movements ENABLE ROW LEVEL SECURITY;

--
-- Name: material_lot_activity; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.material_lot_activity ENABLE ROW LEVEL SECURITY;

--
-- Name: material_lot_commitments; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.material_lot_commitments ENABLE ROW LEVEL SECURITY;

--
-- Name: material_lots; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.material_lots ENABLE ROW LEVEL SECURITY;

--
-- Name: material_reservations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.material_reservations ENABLE ROW LEVEL SECURITY;

--
-- Name: materials; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.materials ENABLE ROW LEVEL SECURITY;

--
-- Name: member_availability; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.member_availability ENABLE ROW LEVEL SECURITY;

--
-- Name: member_skills; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.member_skills ENABLE ROW LEVEL SECURITY;

--
-- Name: members; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.members ENABLE ROW LEVEL SECURITY;

--
-- Name: onboarding_sessions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.onboarding_sessions ENABLE ROW LEVEL SECURITY;

--
-- Name: operation_requests; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.operation_requests ENABLE ROW LEVEL SECURITY;

--
-- Name: order_commitment_proofs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.order_commitment_proofs ENABLE ROW LEVEL SECURITY;

--
-- Name: order_item_deliveries; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.order_item_deliveries ENABLE ROW LEVEL SECURITY;

--
-- Name: order_items; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.order_items ENABLE ROW LEVEL SECURITY;

--
-- Name: order_quote_revisions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.order_quote_revisions ENABLE ROW LEVEL SECURITY;

--
-- Name: orders; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;

--
-- Name: payments; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.payments ENABLE ROW LEVEL SECURITY;

--
-- Name: payout_eligible_members; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.payout_eligible_members ENABLE ROW LEVEL SECURITY;

--
-- Name: payout_items; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.payout_items ENABLE ROW LEVEL SECURITY;

--
-- Name: payout_proposals; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.payout_proposals ENABLE ROW LEVEL SECURITY;

--
-- Name: payout_transactions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.payout_transactions ENABLE ROW LEVEL SECURITY;

--
-- Name: payout_votes; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.payout_votes ENABLE ROW LEVEL SECURITY;

--
-- Name: procurement_lines; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.procurement_lines ENABLE ROW LEVEL SECURITY;

--
-- Name: procurement_orders; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.procurement_orders ENABLE ROW LEVEL SECURITY;

--
-- Name: procurement_receipts; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.procurement_receipts ENABLE ROW LEVEL SECURITY;

--
-- Name: product_attribute_sets; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.product_attribute_sets ENABLE ROW LEVEL SECURITY;

--
-- Name: product_tasks; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.product_tasks ENABLE ROW LEVEL SECURITY;

--
-- Name: product_variants; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.product_variants ENABLE ROW LEVEL SECURITY;

--
-- Name: product_versions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.product_versions ENABLE ROW LEVEL SECURITY;

--
-- Name: production_batches; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.production_batches ENABLE ROW LEVEL SECURITY;

--
-- Name: production_collections; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.production_collections ENABLE ROW LEVEL SECURITY;

--
-- Name: production_events; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.production_events ENABLE ROW LEVEL SECURITY;

--
-- Name: production_inspections; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.production_inspections ENABLE ROW LEVEL SECURITY;

--
-- Name: production_reports; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.production_reports ENABLE ROW LEVEL SECURITY;

--
-- Name: products; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.products ENABLE ROW LEVEL SECURITY;

--
-- Name: quality_checks; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.quality_checks ENABLE ROW LEVEL SECURITY;

--
-- Name: recovery_candidate_consents; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.recovery_candidate_consents ENABLE ROW LEVEL SECURITY;

--
-- Name: recovery_candidates; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.recovery_candidates ENABLE ROW LEVEL SECURITY;

--
-- Name: recovery_execution_evidence; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.recovery_execution_evidence ENABLE ROW LEVEL SECURITY;

--
-- Name: recovery_plans; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.recovery_plans ENABLE ROW LEVEL SECURITY;

--
-- Name: recovery_resource_snapshots; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.recovery_resource_snapshots ENABLE ROW LEVEL SECURITY;

--
-- Name: shg_role_assignments; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.shg_role_assignments ENABLE ROW LEVEL SECURITY;

--
-- Name: shg_settings_revisions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.shg_settings_revisions ENABLE ROW LEVEL SECURITY;

--
-- Name: shgs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.shgs ENABLE ROW LEVEL SECURITY;

--
-- Name: stakeholders; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.stakeholders ENABLE ROW LEVEL SECURITY;

--
-- Name: stock_locations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.stock_locations ENABLE ROW LEVEL SECURITY;

--
-- Name: supplier_material_quotes; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.supplier_material_quotes ENABLE ROW LEVEL SECURITY;

--
-- Name: users; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;

--
-- Name: verified_member_earnings; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.verified_member_earnings ENABLE ROW LEVEL SECURITY;

--
-- Name: work_allocations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.work_allocations ENABLE ROW LEVEL SECURITY;

--
-- Name: worker_daily_participation; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.worker_daily_participation ENABLE ROW LEVEL SECURITY;

--
-- Name: worker_memberships; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.worker_memberships ENABLE ROW LEVEL SECURITY;

--
-- Name: workers; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.workers ENABLE ROW LEVEL SECURITY;

--
-- Name: ai_tool_calls yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.ai_tool_calls USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: allocation_compensation_proposals yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.allocation_compensation_proposals USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: audit_events yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.audit_events USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: bom_items yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.bom_items USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: business_event_outbox yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.business_event_outbox USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: business_events yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.business_events USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: cash_commitments yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.cash_commitments USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: cash_entries yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.cash_entries USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: compensation_member_consents yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.compensation_member_consents USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: disruption_events yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.disruption_events USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: equipment yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.equipment USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: equipment_reservations yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.equipment_reservations USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: financial_policies yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.financial_policies USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: finished_stock_lots yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.finished_stock_lots USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: finished_stock_reservations yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.finished_stock_reservations USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: inventory_movements yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.inventory_movements USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: material_lot_activity yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.material_lot_activity USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: material_lot_commitments yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.material_lot_commitments USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: material_lots yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.material_lots USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: material_reservations yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.material_reservations USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: materials yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.materials USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: member_availability yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.member_availability USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: member_skills yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.member_skills USING ((EXISTS ( SELECT 1
   FROM public.members p
  WHERE ((p.id = member_skills.member_id) AND (p.shg_id = public.yf20_tenant_id()))))) WITH CHECK ((EXISTS ( SELECT 1
   FROM public.members p
  WHERE ((p.id = member_skills.member_id) AND (p.shg_id = public.yf20_tenant_id())))));


--
-- Name: members yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.members USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: operation_requests yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.operation_requests USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: order_item_deliveries yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.order_item_deliveries USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: order_items yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.order_items USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: order_quote_revisions yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.order_quote_revisions USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: orders yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.orders USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: payments yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.payments USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: payout_eligible_members yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.payout_eligible_members USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: payout_items yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.payout_items USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: payout_proposals yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.payout_proposals USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: payout_transactions yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.payout_transactions USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: payout_votes yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.payout_votes USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: procurement_lines yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.procurement_lines USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: procurement_orders yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.procurement_orders USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: procurement_receipts yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.procurement_receipts USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: product_attribute_sets yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.product_attribute_sets USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: product_tasks yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.product_tasks USING ((EXISTS ( SELECT 1
   FROM public.product_versions p
  WHERE ((p.id = product_tasks.product_version_id) AND (p.shg_id = public.yf20_tenant_id()))))) WITH CHECK ((EXISTS ( SELECT 1
   FROM public.product_versions p
  WHERE ((p.id = product_tasks.product_version_id) AND (p.shg_id = public.yf20_tenant_id())))));


--
-- Name: product_variants yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.product_variants USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: product_versions yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.product_versions USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: production_batches yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.production_batches USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: production_collections yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.production_collections USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: production_events yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.production_events USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: production_inspections yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.production_inspections USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: production_reports yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.production_reports USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: products yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.products USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: quality_checks yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.quality_checks USING ((EXISTS ( SELECT 1
   FROM public.product_versions p
  WHERE ((p.id = quality_checks.product_version_id) AND (p.shg_id = public.yf20_tenant_id()))))) WITH CHECK ((EXISTS ( SELECT 1
   FROM public.product_versions p
  WHERE ((p.id = quality_checks.product_version_id) AND (p.shg_id = public.yf20_tenant_id())))));


--
-- Name: recovery_candidates yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.recovery_candidates USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: recovery_plans yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.recovery_plans USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: recovery_resource_snapshots yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.recovery_resource_snapshots USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: shg_role_assignments yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.shg_role_assignments USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: shg_settings_revisions yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.shg_settings_revisions USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: shgs yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.shgs USING ((id = public.yf20_tenant_id())) WITH CHECK ((id = public.yf20_tenant_id()));


--
-- Name: stakeholders yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.stakeholders USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: stock_locations yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.stock_locations USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: supplier_material_quotes yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.supplier_material_quotes USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: users yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.users USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: verified_member_earnings yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.verified_member_earnings USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: work_allocations yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.work_allocations USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: worker_daily_participation yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.worker_daily_participation USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: worker_memberships yf20_tenant; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY yf20_tenant ON public.worker_memberships USING ((shg_id = public.yf20_tenant_id())) WITH CHECK ((shg_id = public.yf20_tenant_id()));


--
-- Name: SCHEMA public; Type: ACL; Schema: -; Owner: -
--

GRANT USAGE ON SCHEMA public TO yukti_runtime;


--
-- Name: FUNCTION approve_recovery_plan(p_plan bigint, p_candidate bigint, p_user bigint, p_key text, p_fingerprint text, p_confirmed boolean); Type: ACL; Schema: public; Owner: -
--

REVOKE ALL ON FUNCTION public.approve_recovery_plan(p_plan bigint, p_candidate bigint, p_user bigint, p_key text, p_fingerprint text, p_confirmed boolean) FROM PUBLIC;


--
-- Name: FUNCTION reopen_settlement(p_order bigint, p_reason text, p_user bigint); Type: ACL; Schema: public; Owner: -
--

REVOKE ALL ON FUNCTION public.reopen_settlement(p_order bigint, p_reason text, p_user bigint) FROM PUBLIC;


--
-- Name: FUNCTION settle_order(p_order bigint, p_settlement jsonb, p_user bigint); Type: ACL; Schema: public; Owner: -
--

REVOKE ALL ON FUNCTION public.settle_order(p_order bigint, p_settlement jsonb, p_user bigint) FROM PUBLIC;


--
-- Name: FUNCTION yf20_auth_account(p_email text); Type: ACL; Schema: public; Owner: -
--

REVOKE ALL ON FUNCTION public.yf20_auth_account(p_email text) FROM PUBLIC;
GRANT ALL ON FUNCTION public.yf20_auth_account(p_email text) TO yukti_runtime;


--
-- Name: FUNCTION yf20_cancel_unstarted_order(p_order bigint, p_version integer, p_reason text); Type: ACL; Schema: public; Owner: -
--

REVOKE ALL ON FUNCTION public.yf20_cancel_unstarted_order(p_order bigint, p_version integer, p_reason text) FROM PUBLIC;
GRANT ALL ON FUNCTION public.yf20_cancel_unstarted_order(p_order bigint, p_version integer, p_reason text) TO yukti_runtime;


--
-- Name: FUNCTION yf20_claim_order_lot(p_order bigint, p_reservation bigint, p_lot bigint, p_quantity numeric); Type: ACL; Schema: public; Owner: -
--

REVOKE ALL ON FUNCTION public.yf20_claim_order_lot(p_order bigint, p_reservation bigint, p_lot bigint, p_quantity numeric) FROM PUBLIC;
GRANT ALL ON FUNCTION public.yf20_claim_order_lot(p_order bigint, p_reservation bigint, p_lot bigint, p_quantity numeric) TO yukti_runtime;


--
-- Name: FUNCTION yf20_move_lot(p_lot bigint, p_source bigint, p_target bigint, p_action text, p_order bigint, p_reason text); Type: ACL; Schema: public; Owner: -
--

REVOKE ALL ON FUNCTION public.yf20_move_lot(p_lot bigint, p_source bigint, p_target bigint, p_action text, p_order bigint, p_reason text) FROM PUBLIC;
GRANT ALL ON FUNCTION public.yf20_move_lot(p_lot bigint, p_source bigint, p_target bigint, p_action text, p_order bigint, p_reason text) TO yukti_runtime;


--
-- Name: FUNCTION yf20_order_lot_activity(p_order bigint, p_reservation bigint, p_lot bigint, p_kind text, p_quantity numeric, p_event text, p_reason text); Type: ACL; Schema: public; Owner: -
--

REVOKE ALL ON FUNCTION public.yf20_order_lot_activity(p_order bigint, p_reservation bigint, p_lot bigint, p_kind text, p_quantity numeric, p_event text, p_reason text) FROM PUBLIC;
GRANT ALL ON FUNCTION public.yf20_order_lot_activity(p_order bigint, p_reservation bigint, p_lot bigint, p_kind text, p_quantity numeric, p_event text, p_reason text) TO yukti_runtime;


--
-- Name: FUNCTION yf20_recovery_fingerprint(p_shg bigint, p_order bigint); Type: ACL; Schema: public; Owner: -
--

REVOKE ALL ON FUNCTION public.yf20_recovery_fingerprint(p_shg bigint, p_order bigint) FROM PUBLIC;


--
-- Name: FUNCTION yf20_register_financial_evidence(); Type: ACL; Schema: public; Owner: -
--

REVOKE ALL ON FUNCTION public.yf20_register_financial_evidence() FROM PUBLIC;


--
-- Name: FUNCTION yf20_transaction_actor(); Type: ACL; Schema: public; Owner: -
--

REVOKE ALL ON FUNCTION public.yf20_transaction_actor() FROM PUBLIC;


--
-- Name: FUNCTION yf21_freeze_consented_candidate(); Type: ACL; Schema: public; Owner: -
--

REVOKE ALL ON FUNCTION public.yf21_freeze_consented_candidate() FROM PUBLIC;


--
-- Name: TABLE allocation_compensation_proposals; Type: ACL; Schema: public; Owner: -
--

GRANT INSERT ON TABLE public.allocation_compensation_proposals TO yukti_runtime;


--
-- Name: COLUMN allocation_compensation_proposals.id; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT(id) ON TABLE public.allocation_compensation_proposals TO yukti_runtime;


--
-- Name: TABLE audit_events; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT ON TABLE public.audit_events TO yukti_runtime;


--
-- Name: TABLE bom_items; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.bom_items TO yukti_runtime;


--
-- Name: TABLE disruption_events; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT ON TABLE public.disruption_events TO yukti_runtime;


--
-- Name: TABLE inventory_movements; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.inventory_movements TO yukti_runtime;


--
-- Name: TABLE material_lots; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.material_lots TO yukti_runtime;


--
-- Name: TABLE material_reservations; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT ON TABLE public.material_reservations TO yukti_runtime;


--
-- Name: TABLE materials; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.materials TO yukti_runtime;


--
-- Name: COLUMN materials.updated_at; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(updated_at) ON TABLE public.materials TO yukti_runtime;


--
-- Name: TABLE member_availability; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.member_availability TO yukti_runtime;


--
-- Name: COLUMN member_availability.updated_at; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(updated_at) ON TABLE public.member_availability TO yukti_runtime;


--
-- Name: TABLE member_skills; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.member_skills TO yukti_runtime;


--
-- Name: TABLE members; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.members TO yukti_runtime;


--
-- Name: TABLE order_items; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT,DELETE ON TABLE public.order_items TO yukti_runtime;


--
-- Name: COLUMN order_items.product_version_id; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(product_version_id) ON TABLE public.order_items TO yukti_runtime;


--
-- Name: COLUMN order_items.quantity; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(quantity) ON TABLE public.order_items TO yukti_runtime;


--
-- Name: COLUMN order_items.offered_unit_price; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(offered_unit_price) ON TABLE public.order_items TO yukti_runtime;


--
-- Name: COLUMN order_items.cost_snapshot; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(cost_snapshot) ON TABLE public.order_items TO yukti_runtime;


--
-- Name: COLUMN order_items.price_override_reason; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(price_override_reason) ON TABLE public.order_items TO yukti_runtime;


--
-- Name: TABLE orders; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT ON TABLE public.orders TO yukti_runtime;


--
-- Name: COLUMN orders.product_version_id; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(product_version_id) ON TABLE public.orders TO yukti_runtime;


--
-- Name: COLUMN orders.customer_name; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(customer_name) ON TABLE public.orders TO yukti_runtime;


--
-- Name: COLUMN orders.quantity; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(quantity) ON TABLE public.orders TO yukti_runtime;


--
-- Name: COLUMN orders.offered_unit_price; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(offered_unit_price) ON TABLE public.orders TO yukti_runtime;


--
-- Name: COLUMN orders.due_at; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(due_at) ON TABLE public.orders TO yukti_runtime;


--
-- Name: COLUMN orders.status; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(status) ON TABLE public.orders TO yukti_runtime;


--
-- Name: COLUMN orders.price_override_reason; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(price_override_reason) ON TABLE public.orders TO yukti_runtime;


--
-- Name: COLUMN orders.confirmed_at; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(confirmed_at) ON TABLE public.orders TO yukti_runtime;


--
-- Name: COLUMN orders.confirmed_by; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(confirmed_by) ON TABLE public.orders TO yukti_runtime;


--
-- Name: COLUMN orders.current_version; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(current_version) ON TABLE public.orders TO yukti_runtime;


--
-- Name: COLUMN orders.cost_snapshot; Type: ACL; Schema: public; Owner: -
--

GRANT UPDATE(cost_snapshot) ON TABLE public.orders TO yukti_runtime;


--
-- Name: TABLE product_tasks; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.product_tasks TO yukti_runtime;


--
-- Name: TABLE product_variants; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.product_variants TO yukti_runtime;


--
-- Name: TABLE product_versions; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.product_versions TO yukti_runtime;


--
-- Name: TABLE production_events; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.production_events TO yukti_runtime;


--
-- Name: TABLE products; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.products TO yukti_runtime;


--
-- Name: TABLE shgs; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.shgs TO yukti_runtime;


--
-- Name: COLUMN users.id; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT(id) ON TABLE public.users TO yukti_runtime;


--
-- Name: COLUMN users.shg_id; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT(shg_id) ON TABLE public.users TO yukti_runtime;


--
-- Name: COLUMN users.full_name; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT(full_name) ON TABLE public.users TO yukti_runtime;


--
-- Name: COLUMN users.role; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT(role) ON TABLE public.users TO yukti_runtime;


--
-- Name: COLUMN users.archived_at; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT(archived_at) ON TABLE public.users TO yukti_runtime;


--
-- Name: TABLE v_lot_balance; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.v_lot_balance TO yukti_runtime;


--
-- Name: TABLE work_allocations; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT ON TABLE public.work_allocations TO yukti_runtime;


--
-- Name: TABLE v_order_accepted; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.v_order_accepted TO yukti_runtime;


--
-- Name: TABLE v_order_item_accepted; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.v_order_item_accepted TO yukti_runtime;


--
-- Name: TABLE v_reservation_balance; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.v_reservation_balance TO yukti_runtime;


--
-- PostgreSQL database dump complete
--

\unrestrict JUbmIgsfCae6zJUGzVbEYBsYPRm7Q9Symc1orR0ZTfy0IqeqEOB9C6bkO16IYAR

