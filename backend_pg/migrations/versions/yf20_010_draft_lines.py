"""Allow editing supplemental draft lines without exposing a deletion path after confirmation."""

from alembic import op

revision = "yf20_010_draft_lines"
down_revision = "yf20_009_lot_activity"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.yf20_guard_order_line_delete() RETURNS trigger
          LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        DECLARE order_status text;
        BEGIN
            SELECT status INTO order_status FROM public.orders
                WHERE id=OLD.order_id AND shg_id=OLD.shg_id FOR UPDATE;
            IF OLD.is_legacy_line OR order_status IS DISTINCT FROM 'draft' THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Only supplemental draft items can be removed';
            END IF;
            RETURN OLD;
        END $$;
        CREATE TRIGGER yf20_supplemental_draft_delete BEFORE DELETE ON public.order_items
            FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_order_line_delete();
        GRANT DELETE ON public.order_items TO yukti_runtime;
    """)


def downgrade():
    op.execute("REVOKE DELETE ON public.order_items FROM yukti_runtime")
    op.execute("DROP TRIGGER yf20_supplemental_draft_delete ON public.order_items")
    op.execute("DROP FUNCTION public.yf20_guard_order_line_delete()")
