"""Add stock custody, procurement and staged production evidence."""

from alembic import op

revision = "yf20_003_operations"
down_revision = "yf20_002_identity"


def upgrade():
    op.execute("""
        SET LOCAL lock_timeout = '5s';
        CREATE TABLE public.stakeholders (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            shg_id bigint NOT NULL REFERENCES public.shgs(id),
            kind text NOT NULL CHECK(kind IN ('buyer','supplier','support')),
            name text NOT NULL CHECK(btrim(name)<>''),
            archived_at timestamptz, UNIQUE(id,shg_id)
        );
        CREATE INDEX ix20_stakeholder_scope ON public.stakeholders(shg_id,kind,name);
        CREATE TABLE public.stock_locations (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            shg_id bigint NOT NULL REFERENCES public.shgs(id),
            name text NOT NULL CHECK(btrim(name)<>''),
            kind text NOT NULL CHECK(kind IN ('facility','member_home','other')),
            member_id bigint, UNIQUE(id,shg_id), UNIQUE(shg_id,name),
            FOREIGN KEY(member_id,shg_id) REFERENCES public.members(id,shg_id),
            CHECK((kind='member_home')=(member_id IS NOT NULL))
        );
        ALTER TABLE public.material_lots
            ADD COLUMN location_id bigint, ADD COLUMN expires_at timestamptz,
            ADD COLUMN quality_status text CHECK(quality_status IN ('pending','accepted','rejected')),
            ADD CONSTRAINT fk20_lot_location FOREIGN KEY(location_id,shg_id)
                REFERENCES public.stock_locations(id,shg_id);
        CREATE TABLE public.supplier_material_quotes (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            shg_id bigint NOT NULL, supplier_id bigint NOT NULL, material_id bigint NOT NULL,
            quoted_at timestamptz NOT NULL DEFAULT now(), lead_minutes integer CHECK(lead_minutes>=0),
            unit_price numeric(14,4) NOT NULL CHECK(unit_price>=0),
            minimum_quantity numeric(14,4) CHECK(minimum_quantity>0),
            pack_quantity numeric(14,4) CHECK(pack_quantity>0),
            FOREIGN KEY(supplier_id,shg_id) REFERENCES public.stakeholders(id,shg_id),
            FOREIGN KEY(material_id,shg_id) REFERENCES public.materials(id,shg_id)
        );
        CREATE INDEX ix20_quote_material ON public.supplier_material_quotes(shg_id,material_id,quoted_at);
        CREATE TABLE public.procurement_orders (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL,
            supplier_id bigint NOT NULL, reference text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE(id,shg_id), UNIQUE(shg_id,reference),
            FOREIGN KEY(supplier_id,shg_id) REFERENCES public.stakeholders(id,shg_id)
        );
        CREATE TABLE public.procurement_lines (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL,
            purchase_id bigint NOT NULL, material_id bigint NOT NULL,
            quantity numeric(14,4) NOT NULL CHECK(quantity>0), unit_price numeric(14,4) NOT NULL CHECK(unit_price>=0),
            expected_at timestamptz, UNIQUE(id,material_id,shg_id),
            FOREIGN KEY(purchase_id,shg_id) REFERENCES public.procurement_orders(id,shg_id),
            FOREIGN KEY(material_id,shg_id) REFERENCES public.materials(id,shg_id)
        );
        ALTER TABLE public.material_lots ADD CONSTRAINT uq20_lot_material_scope UNIQUE(id,material_id,shg_id);
        CREATE TABLE public.procurement_receipts (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL,
            purchase_line_id bigint NOT NULL, material_id bigint NOT NULL, lot_id bigint UNIQUE NOT NULL,
            verified_by bigint NOT NULL, verified_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY(purchase_line_id,material_id,shg_id) REFERENCES public.procurement_lines(id,material_id,shg_id),
            FOREIGN KEY(lot_id,material_id,shg_id) REFERENCES public.material_lots(id,material_id,shg_id),
            FOREIGN KEY(verified_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE INDEX ix20_receipt_line ON public.procurement_receipts(purchase_line_id);
        ALTER TABLE public.material_reservations ADD CONSTRAINT uq20_res_material_scope UNIQUE(id,material_id,shg_id);
        CREATE TABLE public.material_lot_commitments (
            shg_id bigint NOT NULL, reservation_id bigint NOT NULL, material_id bigint NOT NULL, lot_id bigint NOT NULL,
            quantity numeric(14,4) NOT NULL CHECK(quantity>0), recorded_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(reservation_id,lot_id),
            FOREIGN KEY(reservation_id,material_id,shg_id) REFERENCES public.material_reservations(id,material_id,shg_id),
            FOREIGN KEY(lot_id,material_id,shg_id) REFERENCES public.material_lots(id,material_id,shg_id)
        );
        CREATE INDEX ix20_commitment_lot ON public.material_lot_commitments(lot_id);
        CREATE TABLE public.order_quote_revisions (
            shg_id bigint NOT NULL, order_id bigint NOT NULL, revision integer NOT NULL CHECK(revision>0),
            order_version integer NOT NULL CHECK(order_version>0),
            snapshot jsonb NOT NULL CHECK(jsonb_typeof(snapshot)='object'),
            created_by bigint NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(order_id,revision),
            FOREIGN KEY(order_id,shg_id) REFERENCES public.orders(id,shg_id),
            FOREIGN KEY(created_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        ALTER TABLE public.order_items ADD CONSTRAINT uq20_item_version_scope UNIQUE(id,product_version_id,shg_id);
        ALTER TABLE public.work_allocations ADD CONSTRAINT uq20_allocation_item_scope UNIQUE(id,order_item_id,shg_id);
        CREATE TABLE public.production_batches (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL,
            order_item_id bigint NOT NULL, product_version_id bigint NOT NULL,
            reference text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE(shg_id,reference), UNIQUE(id,order_item_id,product_version_id,shg_id),
            FOREIGN KEY(order_item_id,product_version_id,shg_id) REFERENCES public.order_items(id,product_version_id,shg_id)
        );
        CREATE TABLE public.production_reports (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL,
            batch_id bigint NOT NULL, order_item_id bigint NOT NULL, product_version_id bigint NOT NULL,
            allocation_id bigint NOT NULL, reported_by bigint NOT NULL, reported_at timestamptz NOT NULL DEFAULT now(),
            quantity numeric(14,3) NOT NULL CHECK(quantity>0),
            idempotency_key text NOT NULL CHECK(btrim(idempotency_key)<>''), payload_hash bytea NOT NULL CHECK(octet_length(payload_hash)=32),
            UNIQUE(shg_id,idempotency_key), UNIQUE(id,shg_id), UNIQUE(id,batch_id,shg_id),
            FOREIGN KEY(batch_id,order_item_id,product_version_id,shg_id)
                REFERENCES public.production_batches(id,order_item_id,product_version_id,shg_id),
            FOREIGN KEY(allocation_id,order_item_id,shg_id) REFERENCES public.work_allocations(id,order_item_id,shg_id),
            FOREIGN KEY(reported_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE INDEX ix20_reports_alloc ON public.production_reports(allocation_id);
        CREATE TABLE public.production_collections (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL,
            report_id bigint NOT NULL, batch_id bigint NOT NULL, quantity numeric(14,3) NOT NULL CHECK(quantity>0),
            collected_by bigint NOT NULL, collected_at timestamptz NOT NULL DEFAULT now(), UNIQUE(id,batch_id,shg_id),
            FOREIGN KEY(report_id,batch_id,shg_id) REFERENCES public.production_reports(id,batch_id,shg_id),
            FOREIGN KEY(collected_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE INDEX ix20_collection_report ON public.production_collections(report_id);
        CREATE TABLE public.production_inspections (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL,
            collection_id bigint NOT NULL, batch_id bigint NOT NULL, reinspection_of_id bigint,
            accepted numeric(14,3) NOT NULL CHECK(accepted>=0),
            rejected numeric(14,3) NOT NULL CHECK(rejected>=0),
            rework numeric(14,3) NOT NULL CHECK(rework>=0),
            inspected_by bigint NOT NULL, inspected_at timestamptz NOT NULL DEFAULT now(), reason text,
            UNIQUE(id,batch_id,shg_id),
            FOREIGN KEY(collection_id,batch_id,shg_id) REFERENCES public.production_collections(id,batch_id,shg_id),
            FOREIGN KEY(reinspection_of_id,batch_id,shg_id) REFERENCES public.production_inspections(id,batch_id,shg_id),
            FOREIGN KEY(inspected_by,shg_id) REFERENCES public.users(id,shg_id),
            CHECK(accepted+rejected+rework>0), CHECK(reinspection_of_id IS DISTINCT FROM id)
        );
        CREATE INDEX ix20_inspection_collection ON public.production_inspections(collection_id);
        CREATE INDEX ix20_inspection_parent ON public.production_inspections(reinspection_of_id)
    """)
    op.execute("""
        CREATE FUNCTION public.yf20_check_production_evidence() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $func$
        DECLARE capacity numeric; used numeric; parent_collection bigint;
        BEGIN
          IF TG_TABLE_NAME='production_collections' THEN
            SELECT quantity INTO capacity FROM public.production_reports WHERE id=NEW.report_id FOR UPDATE;
            SELECT coalesce(sum(quantity),0) INTO used FROM public.production_collections WHERE report_id=NEW.report_id;
            IF used+NEW.quantity>capacity THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Collection exceeds reported quantity'; END IF;
          ELSE
            SELECT quantity INTO capacity FROM public.production_collections WHERE id=NEW.collection_id FOR UPDATE;
            IF NEW.reinspection_of_id IS NULL THEN
              SELECT coalesce(sum(accepted+rejected+rework),0) INTO used FROM public.production_inspections
                WHERE collection_id=NEW.collection_id AND reinspection_of_id IS NULL;
            ELSE
              SELECT rework,collection_id INTO capacity,parent_collection FROM public.production_inspections WHERE id=NEW.reinspection_of_id;
              IF parent_collection IS DISTINCT FROM NEW.collection_id THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Reinspection must refer to the same collection';
              END IF;
              SELECT coalesce(sum(accepted+rejected+rework),0) INTO used FROM public.production_inspections
                WHERE reinspection_of_id=NEW.reinspection_of_id;
            END IF;
            IF used+NEW.accepted+NEW.rejected+NEW.rework>capacity THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Inspection exceeds eligible physical quantity';
            END IF;
          END IF;
          RETURN NEW;
        END $func$;
        CREATE TRIGGER yf20_collection_limit BEFORE INSERT ON public.production_collections
            FOR EACH ROW EXECUTE FUNCTION public.yf20_check_production_evidence();
        CREATE TRIGGER yf20_inspection_limit BEFORE INSERT ON public.production_inspections
            FOR EACH ROW EXECUTE FUNCTION public.yf20_check_production_evidence()
    """)
    for name in ("production_reports", "production_collections", "production_inspections", "order_quote_revisions"):
        op.execute(f"""
            CREATE TRIGGER yf20_evidence_immutable BEFORE UPDATE OR DELETE ON public.{name}
            FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only()
        """)


def downgrade():
    for name in ("production_inspections", "production_collections", "production_reports", "production_batches",
                 "order_quote_revisions", "material_lot_commitments", "procurement_receipts",
                 "procurement_lines", "procurement_orders", "supplier_material_quotes"):
        op.drop_table(name, schema="public")
    op.execute("DROP FUNCTION public.yf20_check_production_evidence()")
    for name, table in (("uq20_allocation_item_scope","work_allocations"), ("uq20_item_version_scope","order_items"),
                        ("uq20_res_material_scope","material_reservations"), ("uq20_lot_material_scope","material_lots"),
                        ("fk20_lot_location","material_lots")):
        op.drop_constraint(name,table,schema="public")
    for col in ("location_id","expires_at","quality_status"):
        op.drop_column("material_lots",col,schema="public")
    op.drop_table("stock_locations",schema="public")
    op.drop_table("stakeholders",schema="public")
