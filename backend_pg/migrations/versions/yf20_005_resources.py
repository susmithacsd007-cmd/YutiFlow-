"""Protect lot commitments and add scheduling and recovery resource contracts."""

from alembic import op

revision = "yf20_005_resources"
down_revision = "yf20_004_governance"


def upgrade():
    op.execute("""
        SET LOCAL lock_timeout='5s';
        CREATE FUNCTION public.yf20_guard_lot_commitment() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public AS $func$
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
               OR lot.quality_status='rejected' OR lot.quality_status='pending'
               OR (lot.expires_at IS NOT NULL AND lot.expires_at<=greatest(now(),coalesce(res.needed_until,res.needed_from)))
               OR (res.lot_id IS NOT NULL AND res.lot_id<>lot.id) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Lot is not eligible for this reservation';
            END IF;
            SELECT balance INTO available FROM public.v_lot_balance WHERE id=lot.id;
            SELECT coalesce(sum(c.quantity),0) INTO lot_held FROM public.material_lot_commitments c
                JOIN public.material_reservations r ON r.id=c.reservation_id
                WHERE c.lot_id=lot.id AND r.status='active';
            SELECT coalesce(sum(quantity),0) INTO reservation_held FROM public.material_lot_commitments
                WHERE reservation_id=res.id;
            IF lot_held+NEW.quantity>available OR reservation_held+NEW.quantity>
                (SELECT remaining FROM public.v_reservation_balance WHERE id=res.id) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Commitment exceeds balance or reserved quantity';
            END IF;
            RETURN NEW;
        END $func$;
        CREATE TRIGGER yf20_lot_commitment BEFORE INSERT ON public.material_lot_commitments
            FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_lot_commitment();
        CREATE FUNCTION public.yf20_protect_lot_commitments() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public AS $func$
        DECLARE held numeric; balance numeric;
        BEGIN
            IF NEW.qty_delta>=0 THEN RETURN NEW; END IF;
            PERFORM 1 FROM public.material_lots WHERE id=NEW.lot_id FOR UPDATE;
            SELECT coalesce(sum(c.quantity),0) INTO held FROM public.material_lot_commitments c
                JOIN public.material_reservations r ON r.id=c.reservation_id
                WHERE c.lot_id=NEW.lot_id AND r.status='active';
            SELECT v.balance INTO balance FROM public.v_lot_balance v WHERE v.id=NEW.lot_id;
            IF held>0 AND balance+NEW.qty_delta<held THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Movement would consume committed stock';
            END IF;
            RETURN NEW;
        END $func$;
        CREATE TRIGGER ab_yf20_commitment_protection BEFORE INSERT ON public.inventory_movements
            FOR EACH ROW EXECUTE FUNCTION public.yf20_protect_lot_commitments();
        CREATE TABLE public.equipment (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL REFERENCES public.shgs(id),
            location_id bigint NOT NULL, name text NOT NULL CHECK(btrim(name)<>''),
            UNIQUE(id,shg_id), UNIQUE(location_id,name),
            FOREIGN KEY(location_id,shg_id) REFERENCES public.stock_locations(id,shg_id)
        );
        CREATE TABLE public.equipment_reservations (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL, equipment_id bigint NOT NULL,
            batch_id bigint NOT NULL, order_item_id bigint NOT NULL, product_version_id bigint NOT NULL,
            starts_at timestamptz NOT NULL, ends_at timestamptz NOT NULL, cancelled_at timestamptz,
            FOREIGN KEY(equipment_id,shg_id) REFERENCES public.equipment(id,shg_id),
            FOREIGN KEY(batch_id,order_item_id,product_version_id,shg_id)
                REFERENCES public.production_batches(id,order_item_id,product_version_id,shg_id),
            CHECK(ends_at>starts_at),
            EXCLUDE USING gist (equipment_id WITH =, tstzrange(starts_at,ends_at,'[)') WITH &&)
                WHERE (cancelled_at IS NULL)
        );
        CREATE INDEX ix20_equipment_batch ON public.equipment_reservations(batch_id);
        CREATE TABLE public.order_item_deliveries (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL, order_id bigint NOT NULL,
            order_item_id bigint NOT NULL, quantity numeric(14,3) NOT NULL CHECK(quantity>0),
            dispatched_at timestamptz NOT NULL, acknowledged_at timestamptz,
            dispatched_by bigint NOT NULL,
            CHECK(acknowledged_at IS NULL OR acknowledged_at>=dispatched_at),
            FOREIGN KEY(order_item_id,order_id,shg_id) REFERENCES public.order_items(id,order_id,shg_id),
            FOREIGN KEY(dispatched_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE INDEX ix20_deliveries_order ON public.order_item_deliveries(order_id,order_item_id);
        CREATE TABLE public.operation_requests (
            shg_id bigint NOT NULL, actor_id bigint NOT NULL, operation text NOT NULL CHECK(btrim(operation)<>''),
            request_key text NOT NULL CHECK(btrim(request_key)<>''), payload_hash bytea NOT NULL CHECK(octet_length(payload_hash)=32),
            response jsonb, created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(shg_id,actor_id,operation,request_key),
            FOREIGN KEY(actor_id,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE TABLE public.recovery_resource_snapshots (
            plan_id bigint NOT NULL, shg_id bigint NOT NULL, resource_type text NOT NULL CHECK(btrim(resource_type)<>''),
            resource_key text NOT NULL CHECK(btrim(resource_key)<>''), state_hash bytea NOT NULL CHECK(octet_length(state_hash)=32),
            PRIMARY KEY(plan_id,resource_type,resource_key),
            FOREIGN KEY(plan_id,shg_id) REFERENCES public.recovery_plans(id,shg_id)
        )
    """)
    for table in ("recovery_resource_snapshots", "material_lot_commitments"):
        op.execute(f"""
            CREATE TRIGGER yf20_resource_history BEFORE UPDATE OR DELETE ON public.{table}
            FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only()
        """)


def downgrade():
    op.execute("DROP TRIGGER yf20_resource_history ON public.material_lot_commitments")
    op.execute("DROP TRIGGER yf20_lot_commitment ON public.material_lot_commitments")
    op.execute("DROP TRIGGER ab_yf20_commitment_protection ON public.inventory_movements")
    for table in ("recovery_resource_snapshots","operation_requests","order_item_deliveries",
                  "equipment_reservations","equipment"):
        op.drop_table(table,schema="public")
    op.execute("DROP FUNCTION public.yf20_guard_lot_commitment()")
    op.execute("DROP FUNCTION public.yf20_protect_lot_commitments()")
