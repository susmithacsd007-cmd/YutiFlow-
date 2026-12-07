"""Record canonical settings history and validate supplier and receipt provenance."""

from alembic import op

revision = "yf20_006_configuration"
down_revision = "yf20_005_resources"


def upgrade():
    op.execute("""
        SET LOCAL lock_timeout='5s';
        ALTER TABLE public.shgs ADD COLUMN settings_revision integer NOT NULL DEFAULT 1 CHECK(settings_revision>0);
        CREATE FUNCTION public.yf20_settings_version() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public AS $func$
        BEGIN
            IF TG_OP='INSERT' THEN
                NEW.settings_revision := 1;
            ELSIF (to_jsonb(NEW)-'updated_at'-'settings_revision') IS DISTINCT FROM
                  (to_jsonb(OLD)-'updated_at'-'settings_revision') THEN
                NEW.settings_revision := OLD.settings_revision+1;
            ELSE
                NEW.settings_revision := OLD.settings_revision;
            END IF;
            RETURN NEW;
        END $func$;
        CREATE FUNCTION public.yf20_settings_record() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public AS $func$
        BEGIN
            IF TG_OP='INSERT' OR NEW.settings_revision<>OLD.settings_revision THEN
                INSERT INTO public.shg_settings_revisions(shg_id,revision,snapshot)
                    VALUES(NEW.id,NEW.settings_revision,to_jsonb(NEW));
            END IF;
            RETURN NEW;
        END $func$;
        CREATE TRIGGER yf20_settings_version BEFORE INSERT OR UPDATE ON public.shgs
            FOR EACH ROW EXECUTE FUNCTION public.yf20_settings_version();
        CREATE TRIGGER yf20_settings_record AFTER INSERT OR UPDATE ON public.shgs
            FOR EACH ROW EXECUTE FUNCTION public.yf20_settings_record();

        ALTER TABLE public.stakeholders ADD CONSTRAINT uq20_stakeholder_kind UNIQUE(id,shg_id,kind);
        ALTER TABLE public.supplier_material_quotes ADD COLUMN supplier_kind text
            GENERATED ALWAYS AS ('supplier'::text) STORED;
        ALTER TABLE public.procurement_orders ADD COLUMN supplier_kind text
            GENERATED ALWAYS AS ('supplier'::text) STORED;
        ALTER TABLE public.supplier_material_quotes ADD CONSTRAINT fk20_quote_supplier_kind
            FOREIGN KEY(supplier_id,shg_id,supplier_kind) REFERENCES public.stakeholders(id,shg_id,kind);
        ALTER TABLE public.procurement_orders ADD CONSTRAINT fk20_purchase_supplier_kind
            FOREIGN KEY(supplier_id,shg_id,supplier_kind) REFERENCES public.stakeholders(id,shg_id,kind);
        ALTER TABLE public.procurement_receipts ADD COLUMN received_quantity numeric(14,4)
            CHECK(received_quantity>0);
        UPDATE public.procurement_receipts r SET received_quantity=l.qty_received
            FROM public.material_lots l WHERE l.id=r.lot_id AND l.shg_id=r.shg_id AND l.status='verified';
        ALTER TABLE public.procurement_receipts ALTER COLUMN received_quantity SET NOT NULL;
        CREATE FUNCTION public.yf20_receipt_quantity() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public AS $func$
        DECLARE lot public.material_lots%ROWTYPE; ordered numeric; already_received numeric;
        BEGIN
            SELECT * INTO lot FROM public.material_lots WHERE id=NEW.lot_id AND shg_id=NEW.shg_id FOR UPDATE;
            SELECT quantity INTO ordered FROM public.procurement_lines
                WHERE id=NEW.purchase_line_id AND shg_id=NEW.shg_id FOR UPDATE;
            IF lot.status IS DISTINCT FROM 'verified' OR lot.qty_received IS NULL OR lot.qty_received<=0
               OR lot.verified_by IS DISTINCT FROM NEW.verified_by THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Receipt requires a physically verified lot';
            END IF;
            SELECT coalesce(sum(received_quantity),0) INTO already_received FROM public.procurement_receipts
                WHERE purchase_line_id=NEW.purchase_line_id;
            IF already_received+lot.qty_received>ordered THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Receipt exceeds ordered quantity';
            END IF;
            NEW.received_quantity := lot.qty_received;
            RETURN NEW;
        END $func$;
        CREATE TRIGGER yf20_receipt_quantity BEFORE INSERT ON public.procurement_receipts
            FOR EACH ROW EXECUTE FUNCTION public.yf20_receipt_quantity();
        CREATE TRIGGER yf20_receipt_immutable BEFORE UPDATE OR DELETE ON public.procurement_receipts
            FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only()
    """)


def downgrade():
    op.execute("DROP TRIGGER yf20_settings_record ON public.shgs")
    op.execute("DROP TRIGGER yf20_settings_version ON public.shgs")
    op.execute("DROP TRIGGER yf20_receipt_immutable ON public.procurement_receipts")
    op.execute("DROP TRIGGER yf20_receipt_quantity ON public.procurement_receipts")
    for function in ("yf20_settings_record","yf20_settings_version","yf20_receipt_quantity"):
        op.execute(f"DROP FUNCTION public.{function}()")
    op.drop_column("procurement_receipts","received_quantity",schema="public")
    for table in ("supplier_material_quotes","procurement_orders"):
        op.drop_column(table,"supplier_kind",schema="public")
    op.drop_constraint("uq20_stakeholder_kind","stakeholders",schema="public")
    op.drop_column("shgs","settings_revision",schema="public")
