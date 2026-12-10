"""Stage material, funding and batch records together for planned orders."""

from alembic import op

revision = "yf20_032_stage_resources"
down_revision = "yf20_031_initial_pay_approval"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.yf32_stage_resources(p_order bigint,p_evaluation integer,p_fingerprint text)
        RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                evidence jsonb; quote jsonb; amount numeric;
        BEGIN
            SELECT r.snapshot INTO evidence FROM public.orders o JOIN public.order_quote_revisions r
                ON r.order_id=o.id AND r.shg_id=o.shg_id AND r.order_version=o.current_version
                WHERE o.id=p_order AND o.shg_id=scope AND o.status='draft'
                    AND r.revision=p_evaluation AND r.snapshot->>'fingerprint'=p_fingerprint
                    AND r.snapshot->>'status'='EVALUATION' FOR UPDATE OF o;
            IF evidence IS NULL OR evidence->>'verdict' IS DISTINCT FROM 'PROVEN_FEASIBLE'
                OR evidence#>'{resource_snapshot,equipment_requirements}' IS DISTINCT FROM '[]'::jsonb THEN
                RAISE EXCEPTION USING ERRCODE='P3001', MESSAGE='Verified manufacturing evaluation required';
            END IF;
            SELECT snapshot INTO quote FROM public.order_quote_revisions WHERE order_id=p_order AND shg_id=scope
                AND revision=(evidence->>'quote_revision')::integer AND snapshot->>'status'='QUOTE_ONLY';
            IF quote IS NULL OR EXISTS (SELECT 1 FROM jsonb_array_elements(quote->'lines') l
                WHERE (l->>'finished_stock_units')::numeric<>0
                   OR l#>>'{production_estimate,below_floor}' IS DISTINCT FROM 'false') THEN
                RAISE EXCEPTION USING ERRCODE='P3001', MESSAGE='Eligible manufacturing prices and stock treatment required';
            END IF;
            PERFORM public.yf30_write_inventory(p_order,p_evaluation,p_fingerprint);
            amount := ceil((evidence->>'estimated_cash_required')::numeric*100)/100;
            IF amount>0 THEN
                INSERT INTO public.cash_commitments(shg_id,amount,recorded_by,evidence_ref)
                    VALUES(scope,amount,actor,'planned-order:'||p_order);
            END IF;
            INSERT INTO public.production_batches(shg_id,order_item_id,product_version_id,reference)
                SELECT scope,i.id,i.product_version_id,'planned-order:'||p_order||':'||i.id
                FROM public.order_items i WHERE i.order_id=p_order AND i.shg_id=scope ORDER BY i.id;
        END $$;
        REVOKE ALL ON FUNCTION public.yf32_stage_resources(bigint,integer,text) FROM PUBLIC,yukti_runtime;
        CREATE CONSTRAINT TRIGGER yf32_batch_requires_confirmation
            AFTER INSERT ON public.production_batches DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION public.yf30_require_confirmed_commitment();
    """)


def downgrade():
    op.execute("DROP TRIGGER yf32_batch_requires_confirmation ON public.production_batches")
    op.execute("DROP FUNCTION public.yf32_stage_resources(bigint,integer,text)")
