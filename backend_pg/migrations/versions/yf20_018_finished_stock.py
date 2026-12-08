"""Link finished-goods stock to final inspection and bound dispatch by its reservation."""

from alembic import op

revision = "yf20_018_finished_stock"
down_revision = "yf20_017_cash_integrity"


def upgrade():
    op.execute("""
        CREATE TABLE public.finished_stock_lots (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            shg_id bigint NOT NULL, product_version_id bigint NOT NULL, inspection_id bigint NOT NULL UNIQUE,
            location_id bigint NOT NULL, quantity numeric(14,3) NOT NULL CHECK(quantity>0),
            expires_at timestamptz, recorded_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE(id,product_version_id,shg_id),
            FOREIGN KEY(product_version_id,shg_id) REFERENCES public.product_versions(id,shg_id),
            FOREIGN KEY(inspection_id,shg_id) REFERENCES public.production_inspections(id,shg_id),
            FOREIGN KEY(location_id,shg_id) REFERENCES public.stock_locations(id,shg_id),
            CHECK(expires_at>recorded_at)
        );
        CREATE INDEX ix20_finished_location ON public.finished_stock_lots(shg_id,location_id,product_version_id);
        CREATE FUNCTION public.yf20_finished_stock_evidence() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public AS $$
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
        CREATE TRIGGER yf20_finished_stock_evidence BEFORE INSERT ON public.finished_stock_lots
          FOR EACH ROW EXECUTE FUNCTION public.yf20_finished_stock_evidence();
        CREATE TABLE public.finished_stock_reservations (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            shg_id bigint NOT NULL, order_item_id bigint NOT NULL, product_version_id bigint NOT NULL,
            lot_id bigint NOT NULL, quantity numeric(14,3) NOT NULL CHECK(quantity>0),
            released_quantity numeric(14,3) NOT NULL DEFAULT 0 CHECK(released_quantity>=0 AND released_quantity<=quantity),
            UNIQUE(id,order_item_id,shg_id), UNIQUE(order_item_id,lot_id),
            FOREIGN KEY(order_item_id,product_version_id,shg_id) REFERENCES public.order_items(id,product_version_id,shg_id),
            FOREIGN KEY(lot_id,product_version_id,shg_id) REFERENCES public.finished_stock_lots(id,product_version_id,shg_id)
        );
        CREATE INDEX ix20_finished_reservation_lot ON public.finished_stock_reservations(lot_id);
        ALTER TABLE public.order_item_deliveries ADD COLUMN finished_reservation_id bigint,
          ADD CONSTRAINT fk20_delivery_finished_reservation FOREIGN KEY(finished_reservation_id,order_item_id,shg_id)
            REFERENCES public.finished_stock_reservations(id,order_item_id,shg_id);
        CREATE INDEX ix20_delivery_finished_reservation ON public.order_item_deliveries(finished_reservation_id);
        CREATE FUNCTION public.yf20_finished_claim_guard() RETURNS trigger LANGUAGE plpgsql
          SET search_path=pg_catalog,public AS $$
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
        CREATE TRIGGER yf20_finished_claim_guard BEFORE INSERT OR UPDATE OR DELETE ON public.finished_stock_reservations
          FOR EACH ROW EXECUTE FUNCTION public.yf20_finished_claim_guard();
        CREATE FUNCTION public.yf20_finished_dispatch_guard() RETURNS trigger LANGUAGE plpgsql
          SET search_path=pg_catalog,public AS $$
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
        CREATE TRIGGER yf20_finished_dispatch_guard BEFORE INSERT ON public.order_item_deliveries
          FOR EACH ROW EXECUTE FUNCTION public.yf20_finished_dispatch_guard();
        CREATE FUNCTION public.yf20_guard_finished_cancellation() RETURNS trigger
          LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        BEGIN
          IF NEW.status='cancelled' AND OLD.status<>'cancelled' AND EXISTS (
             SELECT 1 FROM public.finished_stock_reservations r JOIN public.order_items i ON i.id=r.order_item_id
             WHERE i.order_id=NEW.id AND r.quantity-r.released_quantity>0
          ) THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Reconcile finished stock commitments before cancellation'; END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER yf20_finished_cancellation BEFORE UPDATE OF status ON public.orders
          FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_finished_cancellation();
        CREATE TRIGGER yf20_finished_lot_immutable BEFORE UPDATE OR DELETE ON public.finished_stock_lots
          FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only()
    """)
    for table in ("finished_stock_lots","finished_stock_reservations"):
        op.execute(f"""
          ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;
          CREATE POLICY yf20_tenant ON public.{table}
              USING(shg_id=public.yf20_tenant_id()) WITH CHECK(shg_id=public.yf20_tenant_id())
        """)


def downgrade():
    raise RuntimeError("Forward recovery required to preserve finished-stock provenance and dispatch.")
