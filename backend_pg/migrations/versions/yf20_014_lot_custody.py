"""Move custody of an entire verified lot without creating or destroying stock."""

from alembic import op

revision = "yf20_014_lot_custody"
down_revision = "yf20_013_inventory_transactions"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.yf20_move_lot(p_lot bigint,p_source bigint,p_target bigint,
            p_action text,p_order bigint,p_reason text) RETURNS numeric
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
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
        REVOKE ALL ON FUNCTION public.yf20_move_lot(bigint,bigint,bigint,text,bigint,text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf20_move_lot(bigint,bigint,bigint,text,bigint,text) TO yukti_runtime
    """)


def downgrade():
    raise RuntimeError("Forward recovery required after recording custody changes.")
