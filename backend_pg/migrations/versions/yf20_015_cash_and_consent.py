"""Add scoped cash evidence and authenticated-member compensation consent."""

from alembic import op

revision = "yf20_015_cash_and_consent"
down_revision = "yf20_014_lot_custody"


def upgrade():
    op.execute("""
        SET LOCAL lock_timeout='5s';
        CREATE TABLE public.cash_commitments (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            shg_id bigint NOT NULL REFERENCES public.shgs(id),
            amount numeric(16,2) NOT NULL CHECK(amount>0),
            recorded_by bigint NOT NULL,
            evidence_ref text NOT NULL CHECK(btrim(evidence_ref)<>''),
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE(id,shg_id), UNIQUE(shg_id,evidence_ref),
            FOREIGN KEY(recorded_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE TABLE public.cash_entries (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            shg_id bigint NOT NULL REFERENCES public.shgs(id),
            kind text NOT NULL CHECK(kind IN ('opening','customer_advance','customer_receipt','expense_payment')),
            amount numeric(16,2) NOT NULL CHECK(amount>=0 AND (amount>0 OR kind='opening')),
            order_id bigint, commitment_id bigint, reverses_id bigint UNIQUE,
            verified_by bigint NOT NULL, verified_at timestamptz NOT NULL DEFAULT now(),
            evidence_ref text NOT NULL CHECK(btrim(evidence_ref)<>''),
            UNIQUE(id,shg_id), UNIQUE(shg_id,evidence_ref),
            FOREIGN KEY(order_id,shg_id) REFERENCES public.orders(id,shg_id),
            FOREIGN KEY(commitment_id,shg_id) REFERENCES public.cash_commitments(id,shg_id),
            FOREIGN KEY(verified_by,shg_id) REFERENCES public.users(id,shg_id),
            FOREIGN KEY(reverses_id,shg_id) REFERENCES public.cash_entries(id,shg_id),
            CHECK((kind IN ('customer_advance','customer_receipt'))=(order_id IS NOT NULL)),
            CHECK((kind='expense_payment')=(commitment_id IS NOT NULL)),
            CHECK(reverses_id IS DISTINCT FROM id),
            CHECK(kind<>'opening' OR reverses_id IS NULL)
        );
        CREATE UNIQUE INDEX uq20_cash_opening ON public.cash_entries(shg_id) WHERE kind='opening';
        CREATE INDEX ix20_cash_commitment ON public.cash_entries(commitment_id);
        CREATE INDEX ix20_cash_order ON public.cash_entries(order_id);
        CREATE FUNCTION public.yf20_cash_entry_guard() RETURNS trigger LANGUAGE plpgsql
          SET search_path=pg_catalog,public AS $$
        DECLARE cap numeric; posted numeric; original public.cash_entries%ROWTYPE;
        BEGIN
          IF NEW.commitment_id IS NOT NULL THEN
            SELECT amount INTO cap FROM public.cash_commitments
              WHERE id=NEW.commitment_id AND shg_id=NEW.shg_id FOR UPDATE;
          END IF;
          IF NEW.reverses_id IS NOT NULL THEN
            SELECT * INTO original FROM public.cash_entries WHERE id=NEW.reverses_id AND shg_id=NEW.shg_id;
            IF NOT FOUND OR original.reverses_id IS NOT NULL OR
                 (original.kind,original.amount,original.order_id,original.commitment_id)
                 IS DISTINCT FROM (NEW.kind,NEW.amount,NEW.order_id,NEW.commitment_id)
                 OR original.verified_at>NEW.verified_at THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Reversal must exactly match the original cash entry';
            END IF;
          ELSIF NEW.commitment_id IS NOT NULL THEN
            SELECT coalesce(sum(CASE WHEN reverses_id IS NULL THEN amount ELSE -amount END),0)
              INTO posted FROM public.cash_entries WHERE commitment_id=NEW.commitment_id;
            IF posted+NEW.amount>cap THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Expense payment exceeds commitment';
            END IF;
          END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER yf20_cash_entry_guard BEFORE INSERT ON public.cash_entries
          FOR EACH ROW EXECUTE FUNCTION public.yf20_cash_entry_guard();

        CREATE VIEW public.v_cash_postings WITH (security_invoker=true) AS
          SELECT shg_id,'cash'::text AS source,id AS source_id,verified_at AS recorded_at,
                 amount*(CASE WHEN kind='expense_payment' THEN -1 ELSE 1 END)
                       *(CASE WHEN reverses_id IS NULL THEN 1 ELSE -1 END) AS cash_delta
          FROM public.cash_entries
          UNION ALL
          SELECT shg_id,'payout'::text,id,occurred_at,CASE WHEN reverses_id IS NULL THEN -amount ELSE amount END
          FROM public.payout_transactions;
        CREATE VIEW public.v_expense_commitments WITH (security_invoker=true) AS
          SELECT c.id,c.shg_id,c.amount,
                 c.amount-coalesce(sum(CASE WHEN e.reverses_id IS NULL THEN e.amount ELSE -e.amount END),0)
                   AS outstanding
          FROM public.cash_commitments c LEFT JOIN public.cash_entries e ON e.commitment_id=c.id AND e.shg_id=c.shg_id
          GROUP BY c.id;
        CREATE VIEW public.v_cash_balance WITH (security_invoker=true) AS
          SELECT s.id AS shg_id,
                 CASE WHEN opening.id IS NOT NULL THEN coalesce(total.balance,0) END AS recorded_cash,
                 expense.outstanding AS outstanding_expenses
          FROM public.shgs s
          LEFT JOIN public.cash_entries opening ON opening.shg_id=s.id AND opening.kind='opening'
          LEFT JOIN LATERAL (SELECT sum(cash_delta) AS balance FROM public.v_cash_postings WHERE shg_id=s.id) total ON true
          LEFT JOIN LATERAL (SELECT coalesce(sum(outstanding),0) AS outstanding
                             FROM public.v_expense_commitments WHERE shg_id=s.id) expense ON true;

        ALTER TABLE public.allocation_compensation_proposals
          ADD CONSTRAINT uq20_comp_proposal_member UNIQUE(id,shg_id,member_id);
        CREATE TABLE public.compensation_member_consents (
            proposal_id bigint PRIMARY KEY, shg_id bigint NOT NULL, member_id bigint NOT NULL,
            consented_by bigint NOT NULL, consented_at timestamptz NOT NULL DEFAULT now(),
            evidence_ref text NOT NULL CHECK(btrim(evidence_ref)<>''),
            FOREIGN KEY(proposal_id,shg_id,member_id)
              REFERENCES public.allocation_compensation_proposals(id,shg_id,member_id),
            FOREIGN KEY(consented_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE FUNCTION public.yf20_compensation_member_guard() RETURNS trigger LANGUAGE plpgsql
          SET search_path=pg_catalog,public AS $$
        DECLARE registered timestamptz;
        BEGIN
          SELECT p.recorded_at INTO registered FROM public.allocation_compensation_proposals p
           JOIN public.members m ON m.id=p.member_id AND m.shg_id=p.shg_id
           JOIN public.users u ON u.id=m.user_id AND u.shg_id=m.shg_id AND u.archived_at IS NULL
           WHERE p.id=NEW.proposal_id AND p.shg_id=NEW.shg_id
             AND m.id=NEW.member_id AND u.id=NEW.consented_by;
          IF registered IS NULL OR NEW.consented_at<registered OR NEW.consented_at>clock_timestamp() THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Consent requires the linked active member account after the proposal';
          END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER yf20_compensation_member_guard BEFORE INSERT ON public.compensation_member_consents
          FOR EACH ROW EXECUTE FUNCTION public.yf20_compensation_member_guard();
    """)
    for table in ("cash_commitments", "cash_entries", "compensation_member_consents"):
        op.execute(f"""
            ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;
            CREATE POLICY yf20_tenant ON public.{table}
              USING (shg_id=public.yf20_tenant_id()) WITH CHECK(shg_id=public.yf20_tenant_id());
            CREATE TRIGGER yf20_immutable BEFORE UPDATE OR DELETE ON public.{table}
              FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only()
        """)


def downgrade():
    raise RuntimeError("Use forward recovery to preserve verified cash and consent evidence.")
