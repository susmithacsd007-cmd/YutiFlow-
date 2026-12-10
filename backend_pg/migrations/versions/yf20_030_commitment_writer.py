"""Stage exact inventory commitments inside a future authorized confirmation transaction."""

from alembic import op

revision = "yf20_030_commitment_writer"
down_revision = "yf20_029_member_work"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.yf30_write_inventory(
            p_order bigint,p_evaluation integer,p_fingerprint text)
        RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                ord public.orders; evidence jsonb; quote_no integer; entry jsonb; claim jsonb; demand jsonb;
                item bigint; material bigint; reservation bigint; version bigint; quantity numeric;
        BEGIN
            SELECT * INTO ord FROM public.orders WHERE id=p_order AND shg_id=scope FOR UPDATE;
            IF NOT FOUND OR ord.status<>'draft' OR ord.planning_location_id IS NULL OR ord.due_at<=now() THEN
                RAISE EXCEPTION USING ERRCODE='P3001', MESSAGE='Current planned draft required';
            END IF;
            SELECT snapshot INTO evidence FROM public.order_quote_revisions
                WHERE order_id=p_order AND shg_id=scope AND revision=p_evaluation
                AND order_version=ord.current_version AND snapshot->>'status'='EVALUATION'
                AND snapshot->>'fingerprint'=p_fingerprint;
            IF evidence IS NULL OR evidence->>'verdict' IS DISTINCT FROM 'PROVEN_FEASIBLE'
                OR evidence#>'{resource_snapshot,commitment_preview,shortages}' IS DISTINCT FROM '[]'::jsonb THEN
                RAISE EXCEPTION USING ERRCODE='P3001', MESSAGE='Current verified inventory evidence required';
            END IF;
            quote_no := (evidence->>'quote_revision')::integer;
            IF EXISTS(SELECT 1 FROM public.order_commitment_proofs WHERE order_id=p_order AND shg_id=scope)
                OR EXISTS(SELECT 1 FROM public.finished_stock_reservations r JOIN public.order_items i
                    ON i.id=r.order_item_id AND i.shg_id=r.shg_id WHERE i.order_id=p_order AND i.shg_id=scope) THEN
                RAISE EXCEPTION USING ERRCODE='P3001', MESSAGE='Existing commitments require reconciliation';
            END IF;

            -- Same parent order as the existing order/material/lot workflows.
            PERFORM 1 FROM public.materials m WHERE m.shg_id=scope AND m.id IN (
                SELECT (d->>'material_id')::bigint FROM jsonb_array_elements(
                    evidence#>'{resource_snapshot,commitment_preview,items}') i
                CROSS JOIN LATERAL jsonb_array_elements(i->'materials') d) ORDER BY m.id FOR UPDATE;
            PERFORM 1 FROM public.material_lots l WHERE l.shg_id=scope AND l.id IN (
                SELECT (c->>'lot_id')::bigint FROM jsonb_array_elements(
                    evidence#>'{resource_snapshot,commitment_preview,items}') i
                CROSS JOIN LATERAL jsonb_array_elements(i->'materials') d
                CROSS JOIN LATERAL jsonb_array_elements(d->'lots') c) ORDER BY l.id FOR UPDATE;
            PERFORM 1 FROM public.finished_stock_lots l WHERE l.shg_id=scope AND l.id IN (
                SELECT (c->>'lot_id')::bigint FROM jsonb_array_elements(
                    evidence#>'{resource_snapshot,commitment_preview,items}') i
                CROSS JOIN LATERAL jsonb_array_elements(i->'finished') c) ORDER BY l.id FOR UPDATE;

            FOR entry IN SELECT value FROM jsonb_array_elements(evidence#>'{resource_snapshot,commitment_preview,items}')
            LOOP
                item := (entry->>'item')::bigint;
                SELECT product_version_id INTO STRICT version FROM public.order_items
                    WHERE id=item AND order_id=p_order AND shg_id=scope;
                FOR claim IN SELECT value FROM jsonb_array_elements(entry->'finished') LOOP
                    IF NOT EXISTS(SELECT 1 FROM public.finished_stock_lots l WHERE l.id=(claim->>'lot_id')::bigint
                        AND l.shg_id=scope AND l.location_id=ord.planning_location_id
                        AND (l.expires_at IS NULL OR l.expires_at>ord.due_at)) THEN
                        RAISE EXCEPTION USING ERRCODE='P3001', MESSAGE='Finished stock location or expiry changed';
                    END IF;
                    INSERT INTO public.finished_stock_reservations(shg_id,order_item_id,product_version_id,lot_id,quantity)
                    VALUES(scope,item,version,(claim->>'lot_id')::bigint,(claim->>'quantity')::numeric);
                END LOOP;
                FOR demand IN SELECT value FROM jsonb_array_elements(entry->'materials') LOOP
                    material := (demand->>'material_id')::bigint;
                    SELECT sum((v->>'quantity')::numeric) INTO quantity FROM jsonb_array_elements(demand->'lots') v;
                    INSERT INTO public.material_reservations(shg_id,order_id,order_item_id,material_id,
                        qty_reserved,needed_from,needed_until,created_by)
                    VALUES(scope,p_order,item,material,quantity,now(),ord.due_at,actor) RETURNING id INTO reservation;
                    FOR claim IN SELECT value FROM jsonb_array_elements(demand->'lots') LOOP
                        IF NOT EXISTS(SELECT 1 FROM public.material_lots l WHERE l.id=(claim->>'lot_id')::bigint
                            AND l.shg_id=scope AND l.location_id=ord.planning_location_id) THEN
                            RAISE EXCEPTION USING ERRCODE='P3001', MESSAGE='Material location changed';
                        END IF;
                        INSERT INTO public.material_lot_commitments(shg_id,reservation_id,material_id,lot_id,quantity)
                        VALUES(scope,reservation,material,(claim->>'lot_id')::bigint,(claim->>'quantity')::numeric);
                    END LOOP;
                    INSERT INTO public.order_commitment_proofs(shg_id,order_id,order_item_id,quote_revision,order_version,reservation_id)
                    VALUES(scope,p_order,item,quote_no,ord.current_version,reservation);
                END LOOP;
            END LOOP;
        END $$;
        CREATE FUNCTION public.yf30_assign_reservation_item() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        DECLARE planned boolean;
        BEGIN
            SELECT planning_location_id IS NOT NULL INTO planned FROM public.orders
                WHERE id=NEW.order_id AND shg_id=NEW.shg_id;
            IF NEW.order_item_id IS NULL THEN
                SELECT id INTO NEW.order_item_id FROM public.order_items
                    WHERE order_id=NEW.order_id AND shg_id=NEW.shg_id AND is_legacy_line;
            END IF;
            IF planned THEN
                IF NOT EXISTS (SELECT 1 FROM pg_proc p
                    WHERE p.oid='public.yf30_write_inventory(bigint,integer,text)'::regprocedure
                      AND pg_get_userbyid(p.proowner)=current_user)
                    OR NOT EXISTS (SELECT 1 FROM public.order_items
                        WHERE id=NEW.order_item_id AND order_id=NEW.order_id AND shg_id=NEW.shg_id) THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Use the private planned commitment writer';
                END IF;
            ELSIF NOT EXISTS (SELECT 1 FROM public.order_items WHERE id=NEW.order_item_id AND is_legacy_line) THEN
                RAISE EXCEPTION 'Additional order items cannot be allocated or reserved before backend cutover';
            END IF;
            RETURN NEW;
        END $$;
        DROP TRIGGER trg_res_legacy_item ON public.material_reservations;
        CREATE TRIGGER trg_res_legacy_item BEFORE INSERT OR UPDATE OF order_item_id,order_id
            ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION public.yf30_assign_reservation_item();

        CREATE FUNCTION public.yf30_require_confirmed_commitment() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        BEGIN
            IF EXISTS(SELECT 1 FROM public.order_items i JOIN public.orders o
                ON o.id=i.order_id AND o.shg_id=i.shg_id
                WHERE i.id=NEW.order_item_id AND i.shg_id=NEW.shg_id
                AND o.planning_location_id IS NOT NULL AND o.status<>'confirmed') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Cannot commit stock on an unconfirmed planned order';
            END IF;
            RETURN NULL;
        END $$;
        CREATE CONSTRAINT TRIGGER yf30_raw_requires_confirmation
            AFTER INSERT ON public.material_reservations DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION public.yf30_require_confirmed_commitment();
        CREATE CONSTRAINT TRIGGER yf30_finished_requires_confirmation
            AFTER INSERT ON public.finished_stock_reservations DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION public.yf30_require_confirmed_commitment();

        -- Reserved for the verified confirmation transaction. Neither API clients nor the runtime role can call it.
        REVOKE ALL ON FUNCTION public.yf30_write_inventory(bigint,integer,text) FROM PUBLIC,yukti_runtime;
    """)


def downgrade():
    op.execute("DROP TRIGGER yf30_finished_requires_confirmation ON public.finished_stock_reservations")
    op.execute("DROP TRIGGER yf30_raw_requires_confirmation ON public.material_reservations")
    op.execute("DROP FUNCTION public.yf30_require_confirmed_commitment()")
    op.execute("DROP TRIGGER trg_res_legacy_item ON public.material_reservations")
    op.execute("""CREATE TRIGGER trg_res_legacy_item BEFORE INSERT OR UPDATE OF order_item_id,order_id
        ON public.material_reservations FOR EACH ROW EXECUTE FUNCTION public.yuktiflow_assign_legacy_item()""")
    op.execute("DROP FUNCTION public.yf30_assign_reservation_item()")
    op.execute("DROP FUNCTION public.yf30_write_inventory(bigint,integer,text)")
