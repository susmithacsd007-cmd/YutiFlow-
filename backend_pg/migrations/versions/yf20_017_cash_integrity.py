"""Protect cash after an explicit opening balance and reconcile approved obligations."""

from alembic import op

revision = "yf20_017_cash_integrity"
down_revision = "yf20_016_item_integrity"


def upgrade():
    op.execute("""
        CREATE VIEW public.v_cash_available WITH (security_invoker=true) AS
          SELECT s.id AS shg_id, opening.verified_at AS opened_at,
                 CASE WHEN opening.id IS NOT NULL THEN coalesce(cash.balance,0) END AS recorded_cash,
                 expenses.outstanding AS committed_expenses, payouts.outstanding AS committed_payouts,
                 CASE WHEN opening.id IS NOT NULL THEN
                   coalesce(cash.balance,0)-expenses.outstanding-payouts.outstanding END AS available_cash
          FROM public.shgs s LEFT JOIN public.cash_entries opening ON opening.shg_id=s.id AND opening.kind='opening'
          LEFT JOIN LATERAL (
            SELECT sum(cash_delta) balance FROM public.v_cash_postings p
            WHERE p.shg_id=s.id AND p.recorded_at>=opening.verified_at
          ) cash ON true
          CROSS JOIN LATERAL (
            SELECT coalesce(sum(outstanding),0) outstanding FROM public.v_expense_commitments e WHERE e.shg_id=s.id
          ) expenses
          CROSS JOIN LATERAL (
            SELECT coalesce(sum(i.amount-coalesce(t.paid,0)),0) outstanding
            FROM public.payout_items i JOIN public.payout_proposals p ON p.id=i.proposal_id AND p.shg_id=i.shg_id
            LEFT JOIN LATERAL (
              SELECT sum(CASE WHEN x.reverses_id IS NULL THEN x.amount ELSE -x.amount END) paid
              FROM public.payout_transactions x WHERE x.payout_item_id=i.id
            ) t ON true
            WHERE i.shg_id=s.id AND p.approved_at IS NOT NULL
          ) payouts;

        CREATE FUNCTION public.yf20_cash_budget_guard() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        DECLARE accounts record; need numeric; relevant_time timestamptz;
        BEGIN
          -- A shared per-SHG lock coordinates approval, posting and expense commitments.
          PERFORM pg_advisory_xact_lock(hashtextextended('yf20:cash:'||NEW.shg_id,0));
          SELECT * INTO accounts FROM public.v_cash_available WHERE shg_id=NEW.shg_id;
          IF TG_TABLE_NAME='cash_entries' THEN
            IF NEW.kind='opening' THEN RETURN NEW; END IF;
            IF accounts.opened_at IS NULL OR NEW.verified_at<accounts.opened_at OR NEW.verified_at>clock_timestamp() THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Cash posting requires a recorded opening and a valid date';
            END IF;
            IF NEW.kind='expense_payment' AND NEW.reverses_id IS NULL AND NEW.amount>accounts.recorded_cash THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Expense payment exceeds recorded cash';
            END IF;
            IF NEW.kind IN ('customer_advance','customer_receipt') AND NEW.reverses_id IS NOT NULL
                AND NEW.amount>accounts.available_cash THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Receipt reversal would consume committed funds';
            END IF;
          ELSIF TG_TABLE_NAME='cash_commitments' THEN
            IF accounts.opened_at IS NULL OR NEW.amount>accounts.available_cash THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Expense commitment exceeds available cash';
            END IF;
          ELSIF accounts.opened_at IS NOT NULL THEN
            IF TG_TABLE_NAME='payout_proposals' AND OLD.approved_at IS NULL AND NEW.approved_at IS NOT NULL THEN
              SELECT coalesce(sum(amount),0) INTO need FROM public.payout_items WHERE proposal_id=NEW.id;
              IF need>accounts.available_cash THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payout approval exceeds available cash';
              END IF;
            ELSIF TG_TABLE_NAME='payout_transactions' THEN
              relevant_time:=NEW.occurred_at;
              IF relevant_time<accounts.opened_at OR relevant_time>clock_timestamp()
                 OR (NEW.reverses_id IS NULL AND NEW.amount>accounts.recorded_cash) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payout date or recorded cash is invalid';
              END IF;
            END IF;
          END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER aa_yf20_cash_budget BEFORE INSERT ON public.cash_entries FOR EACH ROW EXECUTE FUNCTION public.yf20_cash_budget_guard();
        CREATE TRIGGER aa_yf20_cash_budget BEFORE INSERT ON public.cash_commitments FOR EACH ROW EXECUTE FUNCTION public.yf20_cash_budget_guard();
        CREATE TRIGGER aa_yf20_cash_budget BEFORE UPDATE OF approved_at ON public.payout_proposals FOR EACH ROW EXECUTE FUNCTION public.yf20_cash_budget_guard();
        CREATE TRIGGER aa_yf20_cash_budget BEFORE INSERT ON public.payout_transactions FOR EACH ROW EXECUTE FUNCTION public.yf20_cash_budget_guard()
    """)


def downgrade():
    raise RuntimeError("Forward recovery required to preserve cash policy protections.")
