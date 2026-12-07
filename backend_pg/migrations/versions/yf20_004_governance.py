"""Add configurable finance, approved payouts and transactional event records."""

from alembic import op

revision = "yf20_004_governance"
down_revision = "yf20_003_operations"


def upgrade():
    op.execute("""
        SET LOCAL lock_timeout='5s';
        ALTER TABLE public.production_inspections ADD CONSTRAINT uq20_inspection_tenant UNIQUE(id,shg_id);
        ALTER TABLE public.work_allocations ADD CONSTRAINT uq20_allocation_member UNIQUE(id,member_id,shg_id);
        CREATE TABLE public.financial_policies (
            shg_id bigint NOT NULL REFERENCES public.shgs(id), version integer NOT NULL CHECK(version>0),
            pricing_method text CHECK(pricing_method IN ('margin','markup')),
            profit_target numeric(12,6) CHECK(profit_target>=0 AND (pricing_method<>'margin' OR profit_target<1)),
            minimum_voters integer CHECK(minimum_voters>0), minimum_yes_fraction numeric(7,6)
                CHECK(minimum_yes_fraction>0 AND minimum_yes_fraction<=1),
            created_by bigint NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(shg_id,version), FOREIGN KEY(created_by,shg_id) REFERENCES public.users(id,shg_id),
            CHECK((minimum_voters IS NULL)=(minimum_yes_fraction IS NULL)),
            CHECK((pricing_method IS NULL)=(profit_target IS NULL))
        );
        CREATE TABLE public.verified_member_earnings (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL,
            member_id bigint NOT NULL, allocation_id bigint NOT NULL, evidence_inspection_id bigint NOT NULL,
            compensation_snapshot jsonb NOT NULL CHECK(jsonb_typeof(compensation_snapshot)='object'),
            amount numeric(16,2) NOT NULL CHECK(amount>0), verified_at timestamptz NOT NULL DEFAULT now(),
            verified_by bigint NOT NULL, idempotency_key text NOT NULL CHECK(btrim(idempotency_key)<>''),
            UNIQUE(id,shg_id,member_id), UNIQUE(shg_id,idempotency_key),
            FOREIGN KEY(member_id,shg_id) REFERENCES public.members(id,shg_id),
            FOREIGN KEY(allocation_id,member_id,shg_id) REFERENCES public.work_allocations(id,member_id,shg_id),
            FOREIGN KEY(evidence_inspection_id,shg_id) REFERENCES public.production_inspections(id,shg_id),
            FOREIGN KEY(verified_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE UNIQUE INDEX uq20_earning_inspection ON public.verified_member_earnings(allocation_id,evidence_inspection_id)
            WHERE evidence_inspection_id IS NOT NULL;
        CREATE INDEX ix20_earnings_member ON public.verified_member_earnings(shg_id,member_id,verified_at);
        CREATE TABLE public.payout_proposals (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL, policy_version integer NOT NULL,
            proposed_by bigint NOT NULL, proposed_at timestamptz NOT NULL DEFAULT now(),
            approved_at timestamptz, resolution_reference text, UNIQUE(id,shg_id),
            FOREIGN KEY(shg_id,policy_version) REFERENCES public.financial_policies(shg_id,version),
            FOREIGN KEY(proposed_by,shg_id) REFERENCES public.users(id,shg_id),
            CHECK((approved_at IS NULL AND resolution_reference IS NULL)
               OR (approved_at IS NOT NULL AND resolution_reference IS NOT NULL AND btrim(resolution_reference)<>''))
        );
        CREATE TABLE public.payout_items (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL, proposal_id bigint NOT NULL,
            member_id bigint NOT NULL, earning_id bigint, kind text NOT NULL CHECK(kind IN ('earning','advance','profit')),
            amount numeric(16,2) NOT NULL CHECK(amount>0), UNIQUE(id,shg_id),
            FOREIGN KEY(proposal_id,shg_id) REFERENCES public.payout_proposals(id,shg_id),
            FOREIGN KEY(member_id,shg_id) REFERENCES public.members(id,shg_id),
            FOREIGN KEY(earning_id,shg_id,member_id) REFERENCES public.verified_member_earnings(id,shg_id,member_id),
            CHECK((kind='earning')=(earning_id IS NOT NULL)), UNIQUE(earning_id)
        );
        CREATE INDEX ix20_payout_items_proposal ON public.payout_items(proposal_id);
        CREATE TABLE public.payout_eligible_members (
            proposal_id bigint NOT NULL, shg_id bigint NOT NULL, member_id bigint NOT NULL,
            PRIMARY KEY(proposal_id,member_id), UNIQUE(proposal_id,member_id,shg_id),
            FOREIGN KEY(proposal_id,shg_id) REFERENCES public.payout_proposals(id,shg_id),
            FOREIGN KEY(member_id,shg_id) REFERENCES public.members(id,shg_id)
        );
        CREATE TABLE public.payout_votes (
            proposal_id bigint NOT NULL, shg_id bigint NOT NULL, member_id bigint NOT NULL,
            approves boolean NOT NULL, recorded_by bigint NOT NULL, recorded_at timestamptz NOT NULL DEFAULT now(),
            source text NOT NULL CHECK(btrim(source)<>''),
            PRIMARY KEY(proposal_id,member_id),
            FOREIGN KEY(proposal_id,member_id,shg_id) REFERENCES public.payout_eligible_members(proposal_id,member_id,shg_id),
            FOREIGN KEY(recorded_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE TABLE public.payout_transactions (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL, payout_item_id bigint NOT NULL,
            amount numeric(16,2) NOT NULL CHECK(amount>0), method text NOT NULL CHECK(method IN ('cash','upi')),
            external_reference text, recorded_by bigint NOT NULL, occurred_at timestamptz NOT NULL,
            idempotency_key text NOT NULL CHECK(btrim(idempotency_key)<>''),
            payload_hash bytea NOT NULL CHECK(octet_length(payload_hash)=32), reverses_id bigint UNIQUE,
            UNIQUE(id,payout_item_id,shg_id), UNIQUE(shg_id,idempotency_key),
            FOREIGN KEY(payout_item_id,shg_id) REFERENCES public.payout_items(id,shg_id),
            FOREIGN KEY(reverses_id,payout_item_id,shg_id) REFERENCES public.payout_transactions(id,payout_item_id,shg_id),
            FOREIGN KEY(recorded_by,shg_id) REFERENCES public.users(id,shg_id),
            CHECK(method<>'upi' OR (external_reference IS NOT NULL AND btrim(external_reference)<>''))
        );
        CREATE UNIQUE INDEX uq20_payout_upi_reference ON public.payout_transactions(shg_id,external_reference)
            WHERE method='upi' AND reverses_id IS NULL;
        CREATE INDEX ix20_payout_transaction_item ON public.payout_transactions(payout_item_id);
        CREATE TABLE public.business_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shg_id bigint NOT NULL REFERENCES public.shgs(id),
            event_type text NOT NULL CHECK(btrim(event_type)<>''), occurred_at timestamptz NOT NULL DEFAULT now(),
            order_id bigint, actor_id bigint, deduplication_key text NOT NULL CHECK(btrim(deduplication_key)<>''),
            payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'),
            UNIQUE(shg_id,deduplication_key), UNIQUE(id,shg_id),
            FOREIGN KEY(order_id,shg_id) REFERENCES public.orders(id,shg_id),
            FOREIGN KEY(actor_id,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE TABLE public.business_event_outbox (
            event_id bigint PRIMARY KEY, shg_id bigint NOT NULL, published_at timestamptz,
            attempts integer NOT NULL DEFAULT 0 CHECK(attempts>=0),
            FOREIGN KEY(event_id,shg_id) REFERENCES public.business_events(id,shg_id)
        );
        CREATE INDEX ix20_outbox_pending ON public.business_event_outbox(event_id) WHERE published_at IS NULL;
        CREATE FUNCTION public.yf20_enqueue_event() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public AS $func$
        BEGIN
            INSERT INTO public.business_event_outbox(event_id,shg_id) VALUES (NEW.id,NEW.shg_id);
            RETURN NEW;
        END $func$;
        CREATE TRIGGER yf20_outbox AFTER INSERT ON public.business_events
            FOR EACH ROW EXECUTE FUNCTION public.yf20_enqueue_event()
    """)
    op.execute("""
        CREATE FUNCTION public.yf20_guard_earning_evidence() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public AS $func$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM public.production_inspections i
                JOIN public.production_collections c ON c.id=i.collection_id AND c.shg_id=i.shg_id
                JOIN public.production_reports r ON r.id=c.report_id AND r.shg_id=c.shg_id
                WHERE i.id=NEW.evidence_inspection_id AND i.shg_id=NEW.shg_id
                    AND r.allocation_id=NEW.allocation_id AND i.accepted>0
            ) THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Verified accepted work evidence is required'; END IF;
            RETURN NEW;
        END $func$;
        CREATE TRIGGER yf20_earning_evidence BEFORE INSERT ON public.verified_member_earnings
            FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_earning_evidence();
        CREATE FUNCTION public.yf20_guard_payout_proposal() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public AS $func$
        DECLARE quorum integer; threshold numeric; votes integer; yes_votes integer;
        BEGIN
            IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND OLD.approved_at IS NOT NULL) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payout proposal history is immutable';
            END IF;
            IF TG_OP='UPDATE' AND (NEW.id,NEW.shg_id,NEW.policy_version,NEW.proposed_by,NEW.proposed_at)
                IS DISTINCT FROM (OLD.id,OLD.shg_id,OLD.policy_version,OLD.proposed_by,OLD.proposed_at) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payout proposal identity and policy are immutable';
            END IF;
            IF NEW.approved_at IS NULL THEN RETURN NEW; END IF;
            IF TG_OP='INSERT' THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payout needs recorded votes'; END IF;
            SELECT minimum_voters,minimum_yes_fraction INTO quorum,threshold FROM public.financial_policies
                WHERE shg_id=NEW.shg_id AND version=NEW.policy_version;
            SELECT count(*),count(*) FILTER(WHERE approves) INTO votes,yes_votes FROM public.payout_votes WHERE proposal_id=NEW.id;
            IF quorum IS NULL OR votes<quorum OR yes_votes < votes*threshold
               OR NOT EXISTS (SELECT 1 FROM public.payout_items WHERE proposal_id=NEW.id) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Configured payout approval requirements are unmet';
            END IF;
            RETURN NEW;
        END $func$;
        CREATE TRIGGER yf20_payout_approval BEFORE INSERT OR UPDATE OR DELETE ON public.payout_proposals
            FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_payout_proposal();
        CREATE FUNCTION public.yf20_guard_payout_snapshot() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public AS $func$
        DECLARE approved timestamptz; evidence_amount numeric;
        BEGIN
            SELECT approved_at INTO approved FROM public.payout_proposals
                WHERE id=NEW.proposal_id AND shg_id=NEW.shg_id FOR UPDATE;
            IF approved IS NOT NULL THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Approved payout snapshots are frozen'; END IF;
            IF TG_TABLE_NAME='payout_items' AND to_jsonb(NEW)->>'earning_id' IS NOT NULL THEN
                SELECT amount INTO evidence_amount FROM public.verified_member_earnings
                    WHERE id=(to_jsonb(NEW)->>'earning_id')::bigint;
                IF (to_jsonb(NEW)->>'amount')::numeric > evidence_amount THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payout exceeds verified earning';
                END IF;
            END IF;
            RETURN NEW;
        END $func$;
        CREATE FUNCTION public.yf20_guard_payout_transaction() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,public AS $func$
        DECLARE approved timestamptz; cap numeric; net numeric; original public.payout_transactions%ROWTYPE;
        BEGIN
            SELECT item.amount,proposal.approved_at INTO cap,approved
                FROM public.payout_items item JOIN public.payout_proposals proposal ON proposal.id=item.proposal_id
                WHERE item.id=NEW.payout_item_id AND item.shg_id=NEW.shg_id FOR UPDATE OF item;
            IF approved IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Collective approval is required'; END IF;
            IF NEW.reverses_id IS NOT NULL THEN
                SELECT * INTO original FROM public.payout_transactions WHERE id=NEW.reverses_id
                    AND shg_id=NEW.shg_id AND payout_item_id=NEW.payout_item_id;
                IF NOT FOUND OR original.reverses_id IS NOT NULL OR original.amount<>NEW.amount
                    OR original.method<>NEW.method OR original.occurred_at>NEW.occurred_at THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid payment reversal';
                END IF;
            ELSE
                SELECT coalesce(sum(CASE WHEN reverses_id IS NULL THEN amount ELSE -amount END),0) INTO net
                    FROM public.payout_transactions WHERE payout_item_id=NEW.payout_item_id;
                IF net+NEW.amount>cap THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Payment exceeds approved balance'; END IF;
            END IF;
            RETURN NEW;
        END $func$;
        CREATE TRIGGER yf20_payout_balance BEFORE INSERT ON public.payout_transactions
            FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_payout_transaction()
    """)
    for name in ("payout_items", "payout_eligible_members", "payout_votes"):
        op.execute(f"""
            CREATE TRIGGER yf20_payout_freeze BEFORE INSERT ON public.{name}
            FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_payout_snapshot()
        """)
    for name in ("financial_policies", "verified_member_earnings", "payout_items", "payout_eligible_members",
                 "payout_votes", "payout_transactions", "business_events", "shg_settings_revisions"):
        op.execute(f"""
            CREATE TRIGGER yf20_immutable BEFORE UPDATE OR DELETE ON public.{name}
            FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only()
        """)


def downgrade():
    op.execute("DROP TRIGGER yf20_immutable ON public.shg_settings_revisions")
    for name in ("business_event_outbox", "business_events", "payout_transactions", "payout_votes",
                 "payout_eligible_members", "payout_items", "payout_proposals", "verified_member_earnings",
                 "financial_policies"):
        op.drop_table(name, schema="public")
    for name in ("yf20_guard_payout_transaction", "yf20_guard_payout_snapshot",
                 "yf20_guard_payout_proposal", "yf20_enqueue_event", "yf20_guard_earning_evidence"):
        op.execute(f"DROP FUNCTION public.{name}()")
    op.drop_constraint("uq20_allocation_member", "work_allocations", schema="public")
    op.drop_constraint("uq20_inspection_tenant", "production_inspections", schema="public")
