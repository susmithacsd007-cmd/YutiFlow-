"""Protect historical payouts, agreed rates, and production report identity."""

from alembic import op

revision = "yf20_007_evidence"
down_revision = "yf20_006_configuration"


def upgrade():
    op.execute("""
        SET LOCAL lock_timeout='5s';
        CREATE FUNCTION public.yf20_guard_legacy_member_payment() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        BEGIN
            IF TG_OP='INSERT' THEN
                IF NEW.party <> 'member' THEN RETURN NEW; END IF;
            ELSIF TG_OP='UPDATE' THEN
                IF OLD.party <> 'member' AND NEW.party <> 'member' THEN RETURN NEW; END IF;
            ELSIF OLD.party <> 'member' THEN RETURN OLD;
            END IF;
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Legacy member payments are read-only';
        END $$;
        CREATE TRIGGER yf20_legacy_member_payment BEFORE INSERT OR UPDATE OR DELETE ON public.payments
          FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_legacy_member_payment();

        CREATE FUNCTION public.yf20_guard_agreed_compensation() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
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
        CREATE TRIGGER aa_yf20_agreed_compensation BEFORE UPDATE OR DELETE ON public.work_allocations
          FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_agreed_compensation();

        ALTER TABLE public.production_reports
          ADD COLUMN business_event_key text,
          ADD COLUMN report_mode text NOT NULL DEFAULT 'incremental' CHECK(report_mode IN ('incremental','complete'));
        ALTER TABLE public.production_reports DISABLE TRIGGER yf20_evidence_immutable;
        UPDATE public.production_reports SET business_event_key='legacy:' || id;
        ALTER TABLE public.production_reports ENABLE TRIGGER yf20_evidence_immutable;
        ALTER TABLE public.production_reports ALTER COLUMN business_event_key SET NOT NULL;
        ALTER TABLE public.production_reports ADD CONSTRAINT ck20_report_event_key CHECK(btrim(business_event_key) <> '');
        ALTER TABLE public.production_reports ADD CONSTRAINT uq20_report_business_event UNIQUE(shg_id,business_event_key);
        CREATE FUNCTION public.yf20_guard_report_quantity() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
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
        CREATE TRIGGER yf20_report_quantity BEFORE INSERT ON public.production_reports
          FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_report_quantity();
        CREATE FUNCTION public.yf20_prevent_mixed_evidence() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        BEGIN
            PERFORM 1 FROM public.work_allocations WHERE id=NEW.allocation_id FOR UPDATE;
            IF EXISTS(SELECT 1 FROM public.production_reports WHERE allocation_id=NEW.allocation_id) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Use one evidence workflow per allocation';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER ab_yf20_no_mixed_evidence BEFORE INSERT ON public.production_events
          FOR EACH ROW EXECUTE FUNCTION public.yf20_prevent_mixed_evidence();

        CREATE FUNCTION public.yf20_guard_recovery_cutover() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        BEGIN
            IF NEW.status='approved' AND (TG_OP='INSERT' OR OLD.status IS DISTINCT FROM 'approved') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Recovery approval requires server-side revalidation and atomic application';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER yf20_recovery_cutover BEFORE INSERT OR UPDATE ON public.recovery_plans
          FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_recovery_cutover()
    """)


def downgrade():
    raise RuntimeError("Forward recovery required to preserve operational evidence and financial protections.")
