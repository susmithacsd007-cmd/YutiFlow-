"""Apply approved piece payouts against the matching existing order hold."""

from alembic import op

revision = "yf20_039_reconcile_funding"
down_revision = "yf20_038_withdrawal_recovery"


def upgrade():
    op.execute("""
        CREATE VIEW public.yf39_order_payout_funding WITH (security_invoker=true) AS
          SELECT c.id AS commitment_id,c.shg_id,o.id AS order_id,coalesce((SELECT sum(i.amount)
              FROM public.payout_items i
              JOIN public.payout_proposals p ON p.id=i.proposal_id AND p.shg_id=i.shg_id
              JOIN public.verified_member_earnings e ON e.id=i.earning_id AND e.shg_id=i.shg_id
              JOIN public.work_allocations w ON w.id=e.allocation_id AND w.shg_id=e.shg_id
              JOIN public.planned_piece_offers f ON f.allocation_id=w.id AND f.shg_id=w.shg_id
              WHERE i.shg_id=c.shg_id AND w.order_id=o.id AND p.approved_at IS NOT NULL),0) AS approved
          FROM public.cash_commitments c JOIN public.orders o
            ON o.shg_id=c.shg_id AND c.evidence_ref='planned-order:'||o.id
          WHERE o.planning_location_id IS NOT NULL;

        CREATE OR REPLACE VIEW public.v_cash_available WITH (security_invoker=true) AS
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
            SELECT coalesce(sum(e.outstanding-least(e.outstanding,coalesce(f.approved,0))),0) outstanding
            FROM public.v_expense_commitments e
            LEFT JOIN public.yf39_order_payout_funding f ON f.commitment_id=e.id AND f.shg_id=e.shg_id
            WHERE e.shg_id=s.id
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

        CREATE OR REPLACE FUNCTION public.yf20_cash_budget_guard() RETURNS trigger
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
            IF TG_TABLE_NAME='payout_proposals' THEN
              IF OLD.approved_at IS NOT NULL OR NEW.approved_at IS NULL THEN RETURN NEW; END IF;
              SELECT coalesce(sum(greatest(grouped.amount-coalesce(greatest(e.outstanding-f.approved,0),0),0)),0)
                INTO need FROM (
                  SELECT CASE WHEN o.id IS NULL THEN NULL ELSE w.order_id END AS order_id,sum(i.amount) AS amount FROM public.payout_items i
                  LEFT JOIN public.verified_member_earnings v ON v.id=i.earning_id AND v.shg_id=i.shg_id
                  LEFT JOIN public.work_allocations w ON w.id=v.allocation_id AND w.shg_id=v.shg_id
                  LEFT JOIN public.planned_piece_offers o ON o.allocation_id=w.id AND o.shg_id=w.shg_id
                  WHERE i.proposal_id=NEW.id AND i.shg_id=NEW.shg_id
                  GROUP BY CASE WHEN o.id IS NULL THEN NULL ELSE w.order_id END,w.order_id
                ) grouped
                LEFT JOIN public.yf39_order_payout_funding f ON f.order_id=grouped.order_id AND f.shg_id=NEW.shg_id
                LEFT JOIN public.v_expense_commitments e ON e.id=f.commitment_id AND e.shg_id=f.shg_id;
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

    """)


def downgrade():
    raise RuntimeError("Preserve reconciled commitments and payout evidence")
