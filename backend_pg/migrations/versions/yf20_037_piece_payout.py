"""Inspection-backed piece earnings and scoped collective payouts."""

from alembic import op

revision = "yf20_037_piece_payout"
down_revision = "yf20_036_risk_evidence"


def upgrade():
    op.execute("""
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

        CREATE FUNCTION public.yf37_post_earning(p_inspection bigint) RETURNS bigint
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                evidence record; earning bigint; value numeric;
        BEGIN
            SELECT w.id AS allocation,w.member_id,w.pay_rate,i.accepted,w.pay_agreed_at,f.approval_id
                INTO evidence FROM public.production_inspections i
                JOIN public.production_collections c ON c.id=i.collection_id AND c.shg_id=i.shg_id
                JOIN public.production_reports r ON r.id=c.report_id AND r.shg_id=c.shg_id
                JOIN public.work_allocations w ON w.id=r.allocation_id AND w.shg_id=r.shg_id
                JOIN public.planned_piece_offers f ON f.allocation_id=w.id AND f.shg_id=w.shg_id
                JOIN public.initial_pay_approvals a ON a.id=f.approval_id AND a.shg_id=f.shg_id
                WHERE i.id=p_inspection AND i.shg_id=scope AND i.accepted>0
                    AND w.pay_method='unit' AND a.approved_at IS NOT NULL
                    AND w.pay_rate=(a.terms->>'rate')::numeric FOR UPDATE OF w;
            IF NOT FOUND THEN RETURN NULL; END IF;
            SELECT id INTO earning FROM public.verified_member_earnings WHERE shg_id=scope
                AND allocation_id=evidence.allocation AND evidence_inspection_id=p_inspection;
            IF FOUND THEN RETURN earning; END IF;
            -- Round cumulative accepted pay and subtract prior postings so splitting inspections cannot inflate earnings.
            SELECT round((evidence.accepted+coalesce(sum((compensation_snapshot->>'quantity')::numeric),0))
                    *evidence.pay_rate,2)-coalesce(sum(amount),0) INTO value
                FROM public.verified_member_earnings WHERE shg_id=scope AND allocation_id=evidence.allocation;
            IF value<=0 THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Verified amount does not reach a payable cent';
            END IF;
            INSERT INTO public.verified_member_earnings(shg_id,member_id,allocation_id,evidence_inspection_id,
                compensation_snapshot,amount,verified_by,idempotency_key)
                VALUES(scope,evidence.member_id,evidence.allocation,p_inspection,jsonb_build_object(
                    'quantity',evidence.accepted,'rate',evidence.pay_rate,'basis','unit','agreed_at',evidence.pay_agreed_at,
                    'approval_id',evidence.approval_id),value,actor,'b7:inspection:'||p_inspection) RETURNING id INTO earning;
            RETURN earning;
        END $$;

        CREATE FUNCTION public.yf37_propose(p_earning bigint,p_policy integer) RETURNS jsonb
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                earning public.verified_member_earnings; policy record; proposal bigint; item bigint;
        BEGIN
            SELECT * INTO earning FROM public.verified_member_earnings WHERE id=p_earning AND shg_id=scope FOR UPDATE;
            IF NOT FOUND THEN RETURN NULL; END IF;
            SELECT i.id,i.proposal_id INTO item,proposal FROM public.payout_items i
                JOIN public.payout_proposals p ON p.id=i.proposal_id AND p.shg_id=i.shg_id
                WHERE i.earning_id=p_earning AND i.shg_id=scope AND p.policy_version=p_policy;
            IF FOUND THEN RETURN jsonb_build_object('proposal_id',proposal,'item_id',item,'amount',earning.amount); END IF;
            IF EXISTS(SELECT 1 FROM public.payout_items WHERE earning_id=p_earning AND shg_id=scope) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Earning already has a payout under another policy';
            END IF;
            SELECT f.minimum_voters,f.minimum_yes_fraction,e.eligible_members INTO policy FROM public.financial_policies f
                JOIN public.initial_pay_electorates e ON e.shg_id=f.shg_id AND e.policy_version=f.version
                WHERE f.shg_id=scope AND f.version=p_policy;
            IF NOT FOUND OR policy.minimum_voters IS NULL OR policy.minimum_yes_fraction IS NULL
                OR cardinality(policy.eligible_members)<policy.minimum_voters
                OR cardinality(policy.eligible_members)<>(SELECT count(*) FROM public.members
                    WHERE shg_id=scope AND archived_at IS NULL AND id=ANY(policy.eligible_members)) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Configured voting policy and valid voter roster required';
            END IF;
            INSERT INTO public.payout_proposals(shg_id,policy_version,proposed_by)
                VALUES(scope,p_policy,actor) RETURNING id INTO proposal;
            INSERT INTO public.payout_items(shg_id,proposal_id,member_id,earning_id,kind,amount)
                VALUES(scope,proposal,earning.member_id,p_earning,'earning',earning.amount) RETURNING id INTO item;
            INSERT INTO public.payout_eligible_members(proposal_id,shg_id,member_id)
                SELECT proposal,scope,member FROM unnest(policy.eligible_members) AS roster(member);
            RETURN jsonb_build_object('proposal_id',proposal,'item_id',item,'amount',earning.amount);
        END $$;

        CREATE FUNCTION public.yf37_voter() RETURNS bigint
        LANGUAGE sql STABLE SET search_path=pg_catalog,public AS $$
            SELECT m.id FROM public.members m JOIN public.users u ON u.id=m.user_id AND u.shg_id=m.shg_id
            JOIN public.worker_memberships wm ON wm.member_id=m.id AND wm.shg_id=m.shg_id
            WHERE m.shg_id=public.yf20_tenant_id() AND u.id=nullif(current_setting('yuktiflow.actor_id',true),'')::bigint
                AND u.role='viewer' AND u.archived_at IS NULL AND m.archived_at IS NULL
        $$;

        CREATE FUNCTION public.yf37_vote(p_proposal bigint,p_yes boolean,p_member bigint,p_evidence text) RETURNS jsonb
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := nullif(current_setting('yuktiflow.actor_id',true),'')::bigint;
                member bigint; decision boolean; proposal public.payout_proposals;
        BEGIN
            IF p_member IS NULL THEN member := public.yf37_voter();
            ELSE
                PERFORM public.yf20_transaction_actor();
                member := p_member;
                IF nullif(btrim(p_evidence),'') IS NULL OR length(p_evidence)>500 THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Assisted ballot requires evidence';
                END IF;
            END IF;
            SELECT p.* INTO proposal FROM public.payout_proposals p JOIN public.payout_eligible_members e
                ON e.proposal_id=p.id AND e.shg_id=p.shg_id
                JOIN public.members m ON m.id=e.member_id AND m.shg_id=e.shg_id
                WHERE p.id=p_proposal AND p.shg_id=scope AND e.member_id=member AND m.archived_at IS NULL FOR UPDATE OF p;
            IF NOT FOUND THEN RETURN NULL; END IF;
            SELECT approves INTO decision FROM public.payout_votes WHERE proposal_id=p_proposal AND shg_id=scope AND member_id=member;
            IF FOUND THEN
                IF decision IS DISTINCT FROM p_yes THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Ballots are immutable'; END IF;
            ELSE
                INSERT INTO public.payout_votes(proposal_id,shg_id,member_id,approves,recorded_by,source)
                    VALUES(p_proposal,scope,member,p_yes,actor,CASE WHEN p_member IS NULL THEN 'direct' ELSE 'assisted' END);
                INSERT INTO public.audit_events(shg_id,actor_id,action,entity_type,entity_id,new_values)
                    VALUES(scope,actor,'payout.vote','payout_proposal',p_proposal,
                        jsonb_build_object('member_id',member,'confirmation_reference',p_evidence));
            END IF;
            RETURN jsonb_build_object('proposal_id',p_proposal,'approves',p_yes);
        END $$;

        CREATE FUNCTION public.yf37_approve(p_proposal bigint,p_resolution text) RETURNS jsonb
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                proposal public.payout_proposals;
        BEGIN
            PERFORM pg_advisory_xact_lock(hashtextextended('yf20:cash:'||scope,0));
            SELECT * INTO proposal FROM public.payout_proposals WHERE id=p_proposal AND shg_id=scope FOR UPDATE;
            IF NOT FOUND THEN RETURN NULL; END IF;
            IF proposal.approved_at IS NULL THEN
                IF nullif(btrim(p_resolution),'') IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Resolution required'; END IF;
                UPDATE public.payout_proposals SET approved_at=now(),resolution_reference=p_resolution
                    WHERE id=p_proposal RETURNING * INTO proposal;
                INSERT INTO public.audit_events(shg_id,actor_id,action,entity_type,entity_id,new_values)
                    VALUES(scope,actor,'payout.approved','payout_proposal',p_proposal,jsonb_build_object('resolution',p_resolution));
            ELSIF proposal.resolution_reference IS DISTINCT FROM p_resolution THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Approval resolution is immutable';
            END IF;
            RETURN jsonb_build_object('proposal_id',p_proposal,'approved_at',proposal.approved_at);
        END $$;

        CREATE FUNCTION public.yf37_pay(p_item bigint,p_amount numeric,p_method text,p_ref text,p_key text) RETURNS bigint
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                item record; cash record; unpaid numeric; payment bigint; prior public.payout_transactions;
                signature bytea := sha256(convert_to(jsonb_build_array(p_item,p_amount,p_method,p_ref)::text,'UTF8'));
        BEGIN
            IF p_amount IS NULL OR p_amount<=0 OR p_amount<>round(p_amount,2)
                OR p_method IS NULL OR p_method NOT IN ('cash','upi')
                OR nullif(btrim(p_ref),'') IS NULL OR length(p_ref)>500 OR nullif(btrim(p_key),'') IS NULL THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Valid external payment evidence required';
            END IF;
            PERFORM pg_advisory_xact_lock(hashtextextended('yf20:cash:'||scope,0));
            SELECT i.amount,p.approved_at,e.id AS earning_id INTO item FROM public.payout_items i
                JOIN public.payout_proposals p ON p.id=i.proposal_id AND p.shg_id=i.shg_id
                JOIN public.verified_member_earnings e ON e.id=i.earning_id AND e.shg_id=i.shg_id AND e.member_id=i.member_id
                WHERE i.id=p_item AND i.shg_id=scope AND i.kind='earning' FOR UPDATE OF i;
            IF NOT FOUND THEN RETURN NULL; END IF;
            SELECT * INTO prior FROM public.payout_transactions WHERE shg_id=scope AND idempotency_key='b7:'||p_key;
            IF FOUND THEN
                IF prior.payload_hash<>signature OR prior.recorded_by<>actor THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Payment request key already used';
                END IF;
                RETURN prior.id;
            END IF;
            SELECT * INTO cash FROM public.v_cash_available WHERE shg_id=scope;
            SELECT item.amount-coalesce(sum(CASE WHEN reverses_id IS NULL THEN amount ELSE -amount END),0)
                INTO unpaid FROM public.payout_transactions WHERE payout_item_id=p_item AND shg_id=scope;
            IF item.approved_at IS NULL OR p_amount>unpaid OR cash.opened_at IS NULL
                OR p_amount>cash.recorded_cash OR p_amount>cash.available_cash+unpaid THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Approved balance or available cash is insufficient';
            END IF;
            INSERT INTO public.payout_transactions(shg_id,payout_item_id,amount,method,external_reference,recorded_by,
                occurred_at,idempotency_key,payload_hash)
                VALUES(scope,p_item,p_amount,p_method,p_ref,actor,clock_timestamp(),'b7:'||p_key,signature)
                RETURNING id INTO payment;
            RETURN payment;
        END $$;

        CREATE FUNCTION public.yf37_private() RETURNS jsonb
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); member bigint := public.yf37_voter();
        BEGIN
            IF member IS NULL THEN RETURN NULL; END IF;
            RETURN jsonb_build_object(
              'expected',(SELECT coalesce(sum(round(w.assigned_qty*w.pay_rate,2)),0)::text FROM public.work_allocations w
                JOIN public.planned_piece_offers f ON f.allocation_id=w.id AND f.shg_id=w.shg_id
                WHERE w.member_id=member AND w.shg_id=scope AND w.status<>'cancelled'),
              'verified',(SELECT coalesce(sum(verified_earnings),0)::text FROM public.v_verified_entitlement_balance
                WHERE member_id=member AND shg_id=scope),
              'paid',(SELECT coalesce(sum(net_paid),0)::text FROM public.v_verified_entitlement_balance
                WHERE member_id=member AND shg_id=scope),
              'outstanding',(SELECT coalesce(sum(outstanding),0)::text FROM public.v_verified_entitlement_balance
                WHERE member_id=member AND shg_id=scope),
              'payments',(SELECT coalesce(jsonb_agg(jsonb_build_object('id',t.id,'amount',t.amount::text,'method',t.method,
                  'reference',t.external_reference,'occurred_at',t.occurred_at,'reverses_id',t.reverses_id,
                  'response',(SELECT a.new_values FROM public.audit_events a WHERE a.shg_id=scope
                      AND a.entity_id=t.id AND a.action='payout.member_response' ORDER BY a.id DESC LIMIT 1))
                    ORDER BY t.id DESC),'[]'::jsonb)
                FROM public.payout_transactions t JOIN public.payout_items i ON i.id=t.payout_item_id AND i.shg_id=t.shg_id
                WHERE t.shg_id=scope AND i.member_id=member),
              'ballots',(SELECT coalesce(jsonb_agg(jsonb_build_object('id',p.id,'policy_version',p.policy_version,
                  'proposed_at',p.proposed_at,'approved_at',p.approved_at,'own_vote',v.approves) ORDER BY p.id DESC),'[]'::jsonb)
                FROM public.payout_eligible_members e JOIN public.payout_proposals p ON p.id=e.proposal_id AND p.shg_id=e.shg_id
                LEFT JOIN public.payout_votes v ON v.proposal_id=e.proposal_id AND v.shg_id=e.shg_id AND v.member_id=e.member_id
                WHERE e.shg_id=scope AND e.member_id=member));
        END $$;

        CREATE FUNCTION public.yf37_payment_response(p_payment bigint,p_decision text,p_evidence text) RETURNS jsonb
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); member bigint := public.yf37_voter();
                actor bigint := nullif(current_setting('yuktiflow.actor_id',true),'')::bigint; prior jsonb; response jsonb;
        BEGIN
            PERFORM 1 FROM public.payout_transactions t JOIN public.payout_items i ON i.id=t.payout_item_id AND i.shg_id=t.shg_id
                WHERE t.id=p_payment AND t.shg_id=scope AND i.member_id=member AND t.reverses_id IS NULL FOR UPDATE OF t;
            IF NOT FOUND THEN RETURN NULL; END IF;
            IF p_decision IS NULL OR p_decision NOT IN ('acknowledged','disputed')
                OR (p_decision='disputed' AND nullif(btrim(p_evidence),'') IS NULL) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Valid member response required';
            END IF;
            response := jsonb_build_object('decision',p_decision,'evidence',p_evidence,'member_id',member);
            SELECT new_values INTO prior FROM public.audit_events WHERE shg_id=scope AND entity_id=p_payment
                AND action='payout.member_response';
            IF FOUND THEN
                IF prior<>response THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Payment response already recorded'; END IF;
                RETURN prior;
            END IF;
            INSERT INTO public.audit_events(shg_id,actor_id,action,entity_type,entity_id,new_values)
                VALUES(scope,actor,'payout.member_response','payout_transaction',p_payment,response);
            RETURN response;
        END $$;
    """)
    op.execute("REVOKE ALL ON FUNCTION public.yf37_voter() FROM PUBLIC")
    for signature in (
        "yf37_post_earning(bigint)", "yf37_propose(bigint,integer)", "yf37_vote(bigint,boolean,bigint,text)",
        "yf37_approve(bigint,text)", "yf37_pay(bigint,numeric,text,text,text)", "yf37_private()",
        "yf37_payment_response(bigint,text,text)",
    ):
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{signature} TO yukti_runtime")


def downgrade():
    raise RuntimeError("Preserve verified earnings and payment evidence")
