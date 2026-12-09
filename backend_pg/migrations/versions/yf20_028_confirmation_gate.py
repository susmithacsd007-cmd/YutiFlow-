"""Keep B5 orders in draft until authoritative commitment and approval paths exist."""

from alembic import op

revision = "yf20_028_confirmation_gate"
down_revision = "yf20_027_feasibility_cash"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.yf28_guard_planned_confirmation() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        BEGIN
            IF (NEW.status <> 'draft' AND (NEW.planning_location_id IS NOT NULL OR EXISTS (
                SELECT 1 FROM public.product_versions v WHERE v.id=NEW.product_version_id
                  AND v.shg_id=NEW.shg_id AND v.planning IS NOT NULL
            ))) OR (TG_OP='UPDATE' AND OLD.planning_location_id IS NOT NULL AND NEW.planning_location_id IS NULL) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Planned order confirmation is not enabled';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER aa_yf28_planned_confirmation BEFORE INSERT OR UPDATE ON public.orders
            FOR EACH ROW EXECUTE FUNCTION public.yf28_guard_planned_confirmation();
    """)


def downgrade():
    raise RuntimeError("Preserve the planned-order confirmation gate")
