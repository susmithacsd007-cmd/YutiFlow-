"""Canonical, owner-only fingerprint for the future recovery cutover."""

from alembic import op

revision = "yf20_012_recovery_snapshot"
down_revision = "yf20_011_entitlement_views"

# Read all related tenant resources conservatively. Building a smaller scope
# requires a solver-backed dependency model. The snapshot includes every row
# in these scopes so additions and removals affect the digest.
scoped = (
    "orders", "order_items", "order_quote_revisions", "product_versions",
    "bom_items", "work_allocations", "member_availability", "worker_memberships",
    "worker_daily_participation", "material_lots", "material_reservations",
    "material_lot_commitments", "material_lot_activity", "inventory_movements",
    "equipment", "equipment_reservations", "stock_locations", "financial_policies", "payout_proposals",
    "payout_votes", "payout_eligible_members",
    "payout_items", "payout_transactions", "payments", "verified_member_earnings",
    "disruption_events", "procurement_lines", "procurement_receipts",
)

linked = {
    "settings": "SELECT settings_revision,settings,timezone,working_hours_per_day FROM public.shgs WHERE id=p_shg",
    "member_eligibility": """SELECT id,work_mode,archived_at FROM public.members WHERE shg_id=p_shg""",
    "member_skills": """SELECT k.* FROM public.member_skills k JOIN public.members m ON m.id=k.member_id WHERE m.shg_id=p_shg""",
    "product_tasks": """SELECT t.* FROM public.product_tasks t JOIN public.product_versions v
                        ON v.id=t.product_version_id WHERE v.shg_id=p_shg""",
    "cross_group_busy": """SELECT p.worker_id,p.work_date,p.state,p.confirmed_minutes
                           FROM public.worker_daily_participation p
                           WHERE EXISTS(SELECT 1 FROM public.worker_memberships m
                                        WHERE m.worker_id=p.worker_id AND m.shg_id=p_shg)""",
}


def upgrade():
    sources = {table: f"SELECT * FROM public.{table} WHERE shg_id=p_shg" for table in scoped} | linked
    components = [
        f"""SELECT '{name}',coalesce(jsonb_agg(j ORDER BY j::text COLLATE "C"),'[]'::jsonb)
            FROM (SELECT to_jsonb(x) AS j FROM ({query}) x) s"""
        for name, query in sources.items()
    ]
    combined = " UNION ALL ".join(components)
    op.execute(f"""
        CREATE FUNCTION public.yf20_recovery_fingerprint(p_shg bigint, p_order bigint)
        RETURNS text LANGUAGE sql STABLE SET search_path=pg_catalog,public SET TimeZone='UTC' AS $$
          SELECT encode(sha256(convert_to(jsonb_build_object('version',1,'order',p_order,
                     'resources',(SELECT jsonb_object_agg(name,entries) FROM ({combined}) AS resource(name,entries)))::text,
                     'UTF8')),'hex')
          WHERE EXISTS(SELECT 1 FROM public.orders WHERE id=p_order AND shg_id=p_shg)
        $$;
        REVOKE ALL ON FUNCTION public.yf20_recovery_fingerprint(bigint,bigint) FROM PUBLIC
    """)


def downgrade():
    op.execute("DROP FUNCTION public.yf20_recovery_fingerprint(bigint,bigint)")
