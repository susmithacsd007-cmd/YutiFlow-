"""Enforce one evidence reference per SHG across financial sources."""

from alembic import op

revision = "yf20_019_financial_evidence"
down_revision = "yf20_018_finished_stock"


def upgrade():
    op.execute("""
        CREATE TABLE public.financial_evidence_keys (
            shg_id bigint NOT NULL REFERENCES public.shgs(id),
            evidence_key text NOT NULL CHECK (evidence_key <> ''),
            source text NOT NULL CHECK (source IN ('cash_entries','payout_transactions','payments')),
            source_id bigint NOT NULL,
            PRIMARY KEY (shg_id, evidence_key),
            UNIQUE (source, source_id)
        );
        ALTER TABLE public.financial_evidence_keys ENABLE ROW LEVEL SECURITY;
        REVOKE ALL ON public.financial_evidence_keys FROM PUBLIC, yukti_runtime;

        -- Reserve historical references, including voided records. Existing collisions
        -- abort the migration so they can be reconciled without rewriting history.
        INSERT INTO public.financial_evidence_keys
        SELECT shg_id, lower(btrim(ref)), source, id
        FROM (
            SELECT shg_id, evidence_ref AS ref, 'cash_entries' AS source, id FROM public.cash_entries
            UNION ALL SELECT shg_id, external_reference, 'payout_transactions', id FROM public.payout_transactions
            UNION ALL SELECT shg_id, reference, 'payments', id FROM public.payments
        ) records WHERE btrim(ref) <> '';

        CREATE FUNCTION public.yf20_register_financial_evidence() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE evidence text; previous text;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Financial records with evidence must be preserved';
            END IF;
            evidence := nullif(lower(btrim(to_jsonb(NEW)->>TG_ARGV[0])), '');
            IF TG_OP = 'UPDATE' THEN
                previous := nullif(lower(btrim(to_jsonb(OLD)->>TG_ARGV[0])), '');
                IF previous IS NOT NULL AND
                   (previous IS DISTINCT FROM evidence OR OLD.shg_id <> NEW.shg_id OR OLD.id <> NEW.id) THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Financial evidence identity is immutable';
                END IF;
                IF previous IS NOT DISTINCT FROM evidence THEN RETURN NEW; END IF;
            END IF;
            IF evidence IS NOT NULL THEN
                INSERT INTO public.financial_evidence_keys(shg_id,evidence_key,source,source_id)
                VALUES (NEW.shg_id, evidence, TG_TABLE_NAME, NEW.id);
            END IF;
            RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION public.yf20_register_financial_evidence() FROM PUBLIC, yukti_runtime;
        CREATE TRIGGER yf20_global_evidence AFTER INSERT ON public.cash_entries
            FOR EACH ROW EXECUTE FUNCTION public.yf20_register_financial_evidence('evidence_ref');
        CREATE TRIGGER yf20_global_evidence AFTER INSERT ON public.payout_transactions
            FOR EACH ROW EXECUTE FUNCTION public.yf20_register_financial_evidence('external_reference');
        CREATE TRIGGER yf20_global_evidence AFTER INSERT OR UPDATE ON public.payments
            FOR EACH ROW EXECUTE FUNCTION public.yf20_register_financial_evidence('reference');
        CREATE TRIGGER yf20_evidence_delete BEFORE DELETE ON public.payments
            FOR EACH ROW WHEN (nullif(btrim(OLD.reference),'') IS NOT NULL)
            EXECUTE FUNCTION public.yf20_register_financial_evidence('reference');
    """)


def downgrade():
    raise RuntimeError("Use forward recovery to preserve financial evidence history")
