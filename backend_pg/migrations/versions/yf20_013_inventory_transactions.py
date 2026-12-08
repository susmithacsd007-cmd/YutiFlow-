"""Transactional order cancellation and verified lot activity."""

from alembic import op

revision = "yf20_013_inventory_transactions"
down_revision = "yf20_012_recovery_snapshot"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.yf20_transaction_actor() RETURNS bigint
        LANGUAGE plpgsql STABLE SET search_path=pg_catalog,public AS $$
        DECLARE actor bigint := nullif(current_setting('yuktiflow.actor_id',true),'')::bigint;
        BEGIN
          IF NOT EXISTS(SELECT 1 FROM public.users WHERE id=actor AND shg_id=public.yf20_tenant_id()
                         AND role='coordinator' AND archived_at IS NULL) THEN
            RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Active scoped coordinator required';
          END IF;
          RETURN actor;
        END $$;
        REVOKE ALL ON FUNCTION public.yf20_transaction_actor() FROM PUBLIC;

        CREATE FUNCTION public.yf20_order_lot_activity(p_order bigint,p_reservation bigint,p_lot bigint,
              p_kind text,p_quantity numeric,p_event text,p_reason text) RETURNS bigint
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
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
        REVOKE ALL ON FUNCTION public.yf20_order_lot_activity(bigint,bigint,bigint,text,numeric,text,text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf20_order_lot_activity(bigint,bigint,bigint,text,numeric,text,text) TO yukti_runtime;

        CREATE FUNCTION public.yf20_guard_order_release() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog,public AS $$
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
        CREATE TRIGGER yf20_guard_order_release BEFORE UPDATE OF status ON public.orders
          FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_order_release();
        CREATE TRIGGER yf20_guard_order_release BEFORE INSERT ON public.material_reservations
          FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_order_release();
        CREATE TRIGGER yf20_guard_order_release BEFORE INSERT ON public.work_allocations
          FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_order_release();

        CREATE FUNCTION public.yf20_claim_order_lot(p_order bigint,p_reservation bigint,p_lot bigint,p_quantity numeric)
        RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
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
        REVOKE ALL ON FUNCTION public.yf20_claim_order_lot(bigint,bigint,bigint,numeric) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf20_claim_order_lot(bigint,bigint,bigint,numeric) TO yukti_runtime;

        CREATE FUNCTION public.yf20_cancel_unstarted_order(p_order bigint,p_version integer,p_reason text)
        RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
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
        REVOKE ALL ON FUNCTION public.yf20_cancel_unstarted_order(bigint,integer,text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf20_cancel_unstarted_order(bigint,integer,text) TO yukti_runtime
    """)


def downgrade():
    raise RuntimeError("Forward recovery required after posting order cancellation or inventory activity.")
