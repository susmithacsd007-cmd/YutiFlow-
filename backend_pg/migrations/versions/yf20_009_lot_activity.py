"""Record lot-claim consumption and release without rewriting stock history."""

from alembic import op

revision = "yf20_009_lot_activity"
down_revision = "yf20_008_runtime_scope"


def upgrade():
    op.execute("""
        SET LOCAL lock_timeout='5s';
        CREATE OR REPLACE FUNCTION public.material_supply_at(p_material bigint, p_t timestamptz, p_incl_expected boolean)
        RETURNS numeric LANGUAGE sql STABLE SET search_path=pg_catalog,public AS $$
            SELECT coalesce(sum(CASE WHEN l.status='verified' THEN b.balance
                                     WHEN l.status='expected' AND p_incl_expected THEN l.qty_expected
                                     ELSE 0 END),0)
              FROM public.material_lots l JOIN public.v_lot_balance b ON b.id=l.id
             WHERE l.material_id=p_material AND l.available_at<=p_t
                 AND (l.expires_at IS NULL OR l.expires_at>p_t)
                 AND coalesce(l.quality_status,'accepted')='accepted'
                 AND l.status IN ('verified','expected')
        $$;
        ALTER TABLE public.material_lot_commitments
          ADD CONSTRAINT uq20_lot_commitment_scope UNIQUE(reservation_id,lot_id,shg_id);
        CREATE TABLE public.material_lot_activity (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            shg_id bigint NOT NULL, reservation_id bigint NOT NULL, lot_id bigint NOT NULL,
            kind text NOT NULL CHECK(kind IN ('consume','release','damage')),
            quantity numeric(14,4) NOT NULL CHECK(quantity>0),
            actor_id bigint NOT NULL, recorded_at timestamptz NOT NULL DEFAULT now(),
            event_key text NOT NULL CHECK(btrim(event_key)<>''), reason text NOT NULL CHECK(btrim(reason)<>''),
            UNIQUE(shg_id,event_key), UNIQUE(id,shg_id),
            FOREIGN KEY(reservation_id,lot_id,shg_id)
              REFERENCES public.material_lot_commitments(reservation_id,lot_id,shg_id),
            FOREIGN KEY(actor_id,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE INDEX ix20_lot_activity_claim ON public.material_lot_activity(reservation_id,lot_id);
        ALTER TABLE public.material_lot_activity ENABLE ROW LEVEL SECURITY;
        CREATE POLICY yf20_tenant ON public.material_lot_activity
            USING(shg_id=public.yf20_tenant_id()) WITH CHECK(shg_id=public.yf20_tenant_id());
        ALTER TABLE public.inventory_movements ADD COLUMN claim_activity_id bigint UNIQUE,
          ADD CONSTRAINT fk20_movement_claim_event FOREIGN KEY(claim_activity_id,shg_id)
            REFERENCES public.material_lot_activity(id,shg_id);
        CREATE VIEW public.v_lot_claim_balance WITH (security_invoker=true) AS
            SELECT c.*, c.quantity-coalesce(a.total,0) AS remaining
            FROM public.material_lot_commitments c
            LEFT JOIN LATERAL (
              SELECT sum(quantity) total FROM public.material_lot_activity e
              WHERE e.reservation_id=c.reservation_id AND e.lot_id=c.lot_id
            ) a ON true;
        CREATE FUNCTION public.yf20_check_lot_activity() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public AS $$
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
        CREATE TRIGGER yf20_check_lot_activity BEFORE INSERT ON public.material_lot_activity
          FOR EACH ROW EXECUTE FUNCTION public.yf20_check_lot_activity();
        CREATE TRIGGER yf20_lot_activity_history BEFORE UPDATE OR DELETE ON public.material_lot_activity
          FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();
        CREATE FUNCTION public.yf20_post_lot_activity() RETURNS trigger LANGUAGE plpgsql
          SET search_path=pg_catalog,public AS $$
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
        CREATE TRIGGER yf20_post_lot_activity AFTER INSERT ON public.material_lot_activity
          FOR EACH ROW EXECUTE FUNCTION public.yf20_post_lot_activity();

        CREATE OR REPLACE FUNCTION public.yf20_protect_lot_commitments() RETURNS trigger LANGUAGE plpgsql
          SET search_path=pg_catalog,public AS $$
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
        CREATE OR REPLACE FUNCTION public.yf20_guard_lot_commitment() RETURNS trigger LANGUAGE plpgsql
          SET search_path=pg_catalog,public AS $$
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
        CREATE FUNCTION public.yf20_guard_claimed_reservation() RETURNS trigger LANGUAGE plpgsql
          SET search_path=pg_catalog,public AS $$
        DECLARE held numeric; consumed numeric;
        BEGIN
          SELECT coalesce(sum(remaining),0) INTO held FROM public.v_lot_claim_balance WHERE reservation_id=OLD.id;
          SELECT qty_consumed INTO consumed FROM public.v_reservation_balance WHERE id=OLD.id;
          IF held>0 AND (NEW.status<>'active' OR NEW.qty_reserved-NEW.qty_released-consumed<held) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Release individual lot claims before closing the reservation';
          END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER yf20_guard_claimed_reservation BEFORE UPDATE ON public.material_reservations
          FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_claimed_reservation()
    """)


def downgrade():
    raise RuntimeError("Forward recovery required to preserve immutable stock claim activity.")
