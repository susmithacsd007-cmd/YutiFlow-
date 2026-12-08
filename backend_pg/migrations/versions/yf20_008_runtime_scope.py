"""Fail closed at the PostgreSQL runtime-role boundary."""

from alembic import op

revision = "yf20_008_runtime_scope"
down_revision = "yf20_007_evidence"

direct = (
    "ai_tool_calls", "audit_events", "bom_items", "business_event_outbox", "business_events",
    "disruption_events", "equipment", "equipment_reservations", "financial_policies", "inventory_movements",
    "material_lot_commitments", "material_lots", "material_reservations", "materials", "member_availability",
    "members", "operation_requests", "order_item_deliveries", "order_items", "order_quote_revisions", "orders",
    "payments", "payout_eligible_members", "payout_items", "payout_proposals", "payout_transactions", "payout_votes",
    "procurement_lines", "procurement_orders", "procurement_receipts", "product_attribute_sets", "product_variants",
    "product_versions", "production_batches", "production_collections", "production_events", "production_inspections",
    "production_reports", "products", "recovery_candidates", "recovery_plans", "recovery_resource_snapshots",
    "shg_role_assignments", "shg_settings_revisions", "stakeholders", "stock_locations", "supplier_material_quotes",
    "users", "verified_member_earnings", "work_allocations", "worker_daily_participation", "worker_memberships",
)
inherited = (
    ("member_skills", "members", "member_id"),
    ("product_tasks", "product_versions", "product_version_id"),
    ("quality_checks", "product_versions", "product_version_id"),
)


def policy(table, predicate):
    op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY yf20_tenant ON public.{table} FOR ALL USING ({predicate}) WITH CHECK ({predicate})")


def upgrade():
    op.execute("""
        SET LOCAL lock_timeout='5s';
        DO $roles$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='yukti_runtime') THEN
                CREATE ROLE yukti_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='yukti_runtime'
                AND (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolcanlogin OR rolreplication))
                OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member='yukti_runtime'::regrole) THEN
                RAISE EXCEPTION 'yukti_runtime must be an unprivileged, isolated group role';
            END IF;
        END $roles$;
        GRANT USAGE ON SCHEMA public TO yukti_runtime;
        CREATE FUNCTION public.yf20_tenant_id() RETURNS bigint LANGUAGE sql STABLE
          SET search_path=pg_catalog AS $$
            SELECT nullif(current_setting('yuktiflow.shg_id',true),'')::bigint
          $$;
        CREATE FUNCTION public.yf20_auth_account(p_email text)
        RETURNS TABLE(id bigint,shg_id bigint,full_name text,password_hash text,role text,archived_at timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
            SELECT u.id,u.shg_id,u.full_name,u.password_hash,u.role,u.archived_at
            FROM public.users u
            WHERE lower(u.email)=p_email AND u.role='coordinator' AND u.archived_at IS NULL
        $$;
        REVOKE ALL ON FUNCTION public.yf20_auth_account(text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf20_auth_account(text) TO yukti_runtime
    """)
    for table in direct:
        policy(table, "shg_id = public.yf20_tenant_id()")
    policy("shgs", "id = public.yf20_tenant_id()")
    for table, parent, column in inherited:
        policy(table, f"EXISTS (SELECT 1 FROM public.{parent} p WHERE p.id = {table}.{column} AND p.shg_id = public.yf20_tenant_id())")
    # No direct worker or onboarding access exists in the current coordinator routes.
    for table in ("workers", "onboarding_sessions"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
    op.execute("""
        ALTER VIEW public.v_lot_balance SET (security_invoker=true);
        ALTER VIEW public.v_reservation_balance SET (security_invoker=true);
        ALTER VIEW public.v_order_accepted SET (security_invoker=true);
        ALTER VIEW public.v_order_item_accepted SET (security_invoker=true);
        GRANT SELECT ON public.shgs, public.materials, public.material_lots,
          public.material_reservations, public.inventory_movements, public.products, public.product_variants,
          public.product_versions, public.product_tasks, public.bom_items, public.members, public.member_skills,
          public.member_availability, public.work_allocations, public.orders, public.order_items,
          public.production_events, public.disruption_events, public.audit_events,
          public.v_lot_balance, public.v_reservation_balance, public.v_order_accepted, public.v_order_item_accepted
          TO yukti_runtime;
        GRANT SELECT (id,shg_id,full_name,role,archived_at) ON public.users TO yukti_runtime;
        GRANT INSERT ON public.orders, public.order_items, public.material_reservations,
          public.work_allocations, public.disruption_events, public.audit_events TO yukti_runtime;
        GRANT UPDATE(product_version_id,customer_name,quantity,offered_unit_price,due_at,status,current_version,
          cost_snapshot,price_override_reason,confirmed_at,confirmed_by) ON public.orders TO yukti_runtime;
        GRANT UPDATE(product_version_id,quantity,offered_unit_price,cost_snapshot,price_override_reason)
          ON public.order_items TO yukti_runtime;
        -- PostgreSQL requires UPDATE on at least one column for SELECT FOR UPDATE.
        GRANT UPDATE(updated_at) ON public.materials,public.member_availability TO yukti_runtime;
        REVOKE EXECUTE ON FUNCTION public.approve_recovery_plan(bigint,bigint,bigint,text,text,boolean) FROM PUBLIC;
        REVOKE EXECUTE ON FUNCTION public.settle_order(bigint,jsonb,bigint) FROM PUBLIC;
        REVOKE EXECUTE ON FUNCTION public.reopen_settlement(bigint,text,bigint) FROM PUBLIC
    """)


def downgrade():
    raise RuntimeError("Forward recovery required; do not downgrade the tenant-security boundary.")
