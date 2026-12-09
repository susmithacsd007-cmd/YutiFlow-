"""Enable scoped inventory operations and record rejected purchase quantities."""

from alembic import op

revision = "yf20_025_inventory"
down_revision = "yf20_024_manufacturing"


def upgrade():
    op.execute("""
        ALTER TABLE public.supplier_material_quotes ADD UNIQUE(id,shg_id,material_id);
        ALTER TABLE public.procurement_lines ADD COLUMN location_id bigint, ADD COLUMN quote_id bigint,
            ADD FOREIGN KEY(location_id,shg_id) REFERENCES public.stock_locations(id,shg_id),
            ADD FOREIGN KEY(quote_id,shg_id,material_id) REFERENCES public.supplier_material_quotes(id,shg_id,material_id);
        ALTER TABLE public.procurement_receipts
            ADD COLUMN rejected_quantity numeric(14,4) NOT NULL DEFAULT 0 CHECK(rejected_quantity>=0),
            ADD COLUMN receipt_reference text CHECK(btrim(receipt_reference)<>''),
            ADD UNIQUE(purchase_line_id,receipt_reference);
        ALTER TABLE public.procurement_receipts DROP CONSTRAINT procurement_receipts_received_quantity_check;
        ALTER TABLE public.procurement_receipts ADD CHECK(received_quantity>=0 AND received_quantity+rejected_quantity>0);
        CREATE OR REPLACE FUNCTION public.yf20_receipt_quantity() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        DECLARE lot public.material_lots; ordered numeric; prior numeric;
        BEGIN
            SELECT quantity INTO ordered FROM public.procurement_lines
                WHERE id=NEW.purchase_line_id AND shg_id=NEW.shg_id FOR UPDATE;
            SELECT * INTO lot FROM public.material_lots WHERE id=NEW.lot_id AND shg_id=NEW.shg_id FOR UPDATE;
            IF ordered IS NULL OR lot.qty_received IS NULL
                OR (lot.qty_received>0 AND (lot.status<>'verified' OR lot.verified_by IS DISTINCT FROM NEW.verified_by))
                OR (lot.qty_received=0 AND (lot.status<>'received' OR lot.quality_status IS DISTINCT FROM 'rejected')) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Receipt requires a quality disposition';
            END IF;
            SELECT coalesce(sum(received_quantity+rejected_quantity),0) INTO prior
                FROM public.procurement_receipts WHERE purchase_line_id=NEW.purchase_line_id;
            IF prior+lot.qty_received+NEW.rejected_quantity>ordered THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Receipt exceeds ordered quantity';
            END IF;
            NEW.received_quantity := lot.qty_received;
            RETURN NEW;
        END $$;

        ALTER TABLE public.stock_locations ADD COLUMN purpose text
            CHECK(purpose IN ('production','storage','collection'));

        CREATE FUNCTION public.yf25_release_claim(p_reservation bigint,p_lot bigint,p_quantity numeric,
                                                  p_key text,p_reason text)
        RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                parent_id bigint; material bigint; activity_id bigint;
        BEGIN
            SELECT order_id,material_id INTO parent_id,material FROM public.material_reservations
                WHERE id=p_reservation AND shg_id=scope;
            IF parent_id IS NULL THEN RAISE EXCEPTION USING ERRCODE='P2501', MESSAGE='Claim unavailable'; END IF;
            PERFORM 1 FROM public.orders WHERE id=parent_id AND shg_id=scope FOR UPDATE;
            PERFORM 1 FROM public.materials WHERE id=material AND shg_id=scope FOR UPDATE;
            INSERT INTO public.material_lot_activity(shg_id,reservation_id,lot_id,kind,quantity,actor_id,event_key,reason)
                VALUES(scope,p_reservation,p_lot,'release',p_quantity,actor,p_key,p_reason) RETURNING id INTO activity_id;
            RETURN activity_id;
        END $$;
        REVOKE ALL ON FUNCTION public.yf25_release_claim(bigint,bigint,numeric,text,text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf25_release_claim(bigint,bigint,numeric,text,text) TO yukti_runtime;

        GRANT INSERT(shg_id,name,stock_unit,category),UPDATE(name,category,archived_at)
            ON public.materials TO yukti_runtime;
        GRANT SELECT,INSERT ON public.stock_locations,public.stakeholders,public.supplier_material_quotes,
            public.procurement_orders,public.procurement_lines,public.procurement_receipts TO yukti_runtime;
        GRANT UPDATE(expected_at) ON public.procurement_lines TO yukti_runtime;
        GRANT INSERT(shg_id,material_id,location_id,qty_expected,qty_received,unit_cost,status,quality_status,
            available_at,received_at,verified_at,verified_by,expires_at,notes) ON public.material_lots TO yukti_runtime;
        GRANT INSERT(shg_id,lot_id,type,qty_delta,reason,created_by) ON public.inventory_movements TO yukti_runtime;
        GRANT UPDATE(updated_at) ON public.material_lots TO yukti_runtime;
        GRANT SELECT ON public.material_lot_commitments,public.material_lot_activity,public.v_lot_claim_balance TO yukti_runtime;

        CREATE FUNCTION public.yf25_finished_available(p_location bigint,p_needed timestamptz)
        RETURNS TABLE(id bigint,product_version_id bigint,quantity numeric,expires_at timestamptz,
                      physical numeric,free numeric)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        BEGIN
            PERFORM public.yf20_transaction_actor();
            RETURN QUERY SELECT l.id,l.product_version_id,l.quantity,l.expires_at,
                l.quantity-coalesce((SELECT sum(d.quantity) FROM public.order_item_deliveries d
                    JOIN public.finished_stock_reservations x ON x.id=d.finished_reservation_id WHERE x.lot_id=l.id),0),
                l.quantity-coalesce((SELECT sum(r.quantity-r.released_quantity)
                    FROM public.finished_stock_reservations r WHERE r.lot_id=l.id),0)
                FROM public.finished_stock_lots l WHERE l.shg_id=public.yf20_tenant_id() AND l.location_id=p_location
                AND l.recorded_at<=p_needed AND (l.expires_at IS NULL OR l.expires_at>p_needed) ORDER BY l.id;
        END $$;
        REVOKE ALL ON FUNCTION public.yf25_finished_available(bigint,timestamptz) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf25_finished_available(bigint,timestamptz) TO yukti_runtime;
    """)


def downgrade():
    raise RuntimeError("Use forward recovery to preserve inventory evidence")
