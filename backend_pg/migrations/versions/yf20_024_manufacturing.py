"""Store B3 planning inputs on existing versioned manufacturing records."""

from alembic import op

revision = "yf20_024_manufacturing"
down_revision = "yf20_023_workforce"


def upgrade():
    op.execute("""
        ALTER TABLE public.product_versions ADD COLUMN planning jsonb
            CHECK (planning IS NULL OR jsonb_typeof(planning)='object'),
            ADD COLUMN draft_revision integer NOT NULL DEFAULT 1 CHECK(draft_revision>0);
        ALTER TABLE public.bom_items ADD COLUMN waste_basis text CHECK(waste_basis IN ('gross','net')),
            ADD COLUMN input_unit text, ADD COLUMN cost_unit text,
            ADD CHECK(waste_basis IS DISTINCT FROM 'gross' OR waste_factor<1);
        ALTER TABLE public.product_tasks ADD COLUMN proposed_pay jsonb
            CHECK(proposed_pay IS NULL OR jsonb_typeof(proposed_pay)='object'),
            ADD COLUMN equipment_requirement text;

        CREATE OR REPLACE FUNCTION public.trg_children_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE vid bigint;
        BEGIN
            FOR vid IN
                SELECT id FROM public.product_versions WHERE
                    (TG_OP<>'INSERT' AND id=OLD.product_version_id)
                    OR (TG_OP<>'DELETE' AND id=NEW.product_version_id)
                ORDER BY id FOR SHARE
            LOOP
                IF EXISTS (SELECT 1 FROM public.product_versions WHERE id=vid AND status='published') THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Published manufacturing components are immutable';
                END IF;
            END LOOP;
            RETURN CASE WHEN TG_OP='DELETE' THEN OLD ELSE NEW END;
        END $$;

        GRANT INSERT (shg_id,name,category,description), UPDATE (name,category,description,archived_at)
            ON public.products TO yukti_runtime;
        GRANT INSERT (shg_id,product_id,variant_name,sku,attributes,is_default), UPDATE (variant_name,sku,attributes,is_active)
            ON public.product_variants TO yukti_runtime;
        GRANT INSERT (shg_id,product_id,variant_id,version_no,finished_unit,batch_size,packaging_per_unit,
            overhead_per_unit,overhead_per_order,target_margin,pricing_method,planning,change_note),
            UPDATE (finished_unit,batch_size,packaging_per_unit,overhead_per_unit,overhead_per_order,
                target_margin,pricing_method,planning,change_note,draft_revision,status,published_at,published_by)
            ON public.product_versions TO yukti_runtime;
        GRANT INSERT (shg_id,product_version_id,material_id,qty_per_basis,basis,waste_factor,
            unit_cost,waste_basis,input_unit,cost_unit), DELETE ON public.bom_items TO yukti_runtime;
        GRANT INSERT (product_version_id,name,seq,predecessor_id,kind,duration_basis,setup_hours,
            hours_per_unit,hours_per_batch,fixed_duration_hours,min_lag_hours,required_skill,is_final,
            proposed_pay,equipment_requirement), DELETE ON public.product_tasks TO yukti_runtime;
        GRANT SELECT,INSERT,DELETE ON public.quality_checks TO yukti_runtime;
        GRANT EXECUTE ON FUNCTION public.yf20_transaction_actor() TO yukti_runtime;
    """)


def downgrade():
    raise RuntimeError("Use forward recovery to preserve manufacturing profiles")
