"""Add auditable pay proposals and a verified-entitlement reconciliation view."""

from alembic import op

revision = "yf20_011_entitlement_views"
down_revision = "yf20_010_draft_lines"


def upgrade():
    op.execute("""
        CREATE TABLE public.allocation_compensation_proposals (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          shg_id bigint NOT NULL, allocation_id bigint NOT NULL, member_id bigint NOT NULL,
          proposed_by bigint NOT NULL, reason text NOT NULL CHECK(btrim(reason)<>''),
          proposed_method text NOT NULL CHECK(proposed_method IN ('unit','hour','task','agreed')),
          proposed_rate numeric(12,4) NOT NULL CHECK(proposed_rate>=0),
          recorded_at timestamptz NOT NULL DEFAULT now(),
          FOREIGN KEY(allocation_id,member_id,shg_id)
            REFERENCES public.work_allocations(id,member_id,shg_id),
          FOREIGN KEY(proposed_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE INDEX ix20_compensation_proposal_allocation ON public.allocation_compensation_proposals(shg_id,allocation_id);
        ALTER TABLE public.allocation_compensation_proposals ENABLE ROW LEVEL SECURITY;
        CREATE POLICY yf20_tenant ON public.allocation_compensation_proposals
          USING(shg_id=public.yf20_tenant_id()) WITH CHECK(shg_id=public.yf20_tenant_id());
        CREATE TRIGGER yf20_compensation_proposal_immutable BEFORE UPDATE OR DELETE
          ON public.allocation_compensation_proposals FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();
        GRANT INSERT ON public.allocation_compensation_proposals TO yukti_runtime;
        GRANT SELECT(id) ON public.allocation_compensation_proposals TO yukti_runtime;

        CREATE VIEW public.v_verified_entitlement_balance WITH (security_invoker=true) AS
          SELECT e.id AS earning_id,e.shg_id,e.member_id,e.amount AS verified_earnings,
                 coalesce(p.net,0)::numeric AS net_paid,
                 (e.amount-coalesce(p.net,0))::numeric AS outstanding
            FROM public.verified_member_earnings e
            LEFT JOIN LATERAL (
              SELECT sum(CASE WHEN t.reverses_id IS NULL THEN t.amount ELSE -t.amount END) AS net
                FROM public.payout_items i
                JOIN public.payout_transactions t ON t.payout_item_id=i.id AND t.shg_id=i.shg_id
                JOIN public.payout_proposals proposal ON proposal.id=i.proposal_id AND proposal.shg_id=i.shg_id
               WHERE i.earning_id=e.id AND i.shg_id=e.shg_id AND i.member_id=e.member_id
                 AND proposal.approved_at IS NOT NULL
            ) p ON true;
    """)


def downgrade():
    raise RuntimeError("Forward recovery required to preserve auditable compensation proposals.")
