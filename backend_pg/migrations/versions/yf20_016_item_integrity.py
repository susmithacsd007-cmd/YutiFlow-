"""Bind work and deliveries to the manufacturing version of their actual item."""

from alembic import op

revision = "yf20_016_item_integrity"
down_revision = "yf20_015_cash_and_consent"


def upgrade():
    op.execute("""
        SET LOCAL lock_timeout='5s';
        ALTER TABLE public.work_allocations ADD COLUMN product_version_id bigint;
        ALTER TABLE public.work_allocations DISABLE TRIGGER trg_work_allocations_upd;
        UPDATE public.work_allocations w SET product_version_id=i.product_version_id
          FROM public.order_items i WHERE (i.id,i.shg_id)=(w.order_item_id,w.shg_id);
        ALTER TABLE public.work_allocations ENABLE TRIGGER trg_work_allocations_upd;
        ALTER TABLE public.work_allocations
          ALTER COLUMN product_version_id SET NOT NULL,
          ADD CONSTRAINT fk20_allocation_item_version FOREIGN KEY(order_item_id,product_version_id,shg_id)
            REFERENCES public.order_items(id,product_version_id,shg_id),
          ADD CONSTRAINT fk20_allocation_task_version FOREIGN KEY(task_id,product_version_id)
            REFERENCES public.product_tasks(id,product_version_id);
        CREATE OR REPLACE FUNCTION public.trg_alloc_checks() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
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
        CREATE FUNCTION public.yf20_delivery_quantity_guard() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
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
        CREATE TRIGGER yf20_delivery_quantity_guard BEFORE INSERT OR UPDATE OR DELETE ON public.order_item_deliveries
          FOR EACH ROW EXECUTE FUNCTION public.yf20_delivery_quantity_guard()
    """)


def downgrade():
    raise RuntimeError("Forward recovery required to preserve verified manufacturing and delivery history.")
