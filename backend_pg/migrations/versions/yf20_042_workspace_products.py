"""Save the products an SHG lists on its profile independently of order history."""

from alembic import op

revision = "yf20_042_workspace_products"
down_revision = "yf20_041_workspace_setup"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.yf42_setup(p_revision integer,p_name text,p_type text,p_member_count integer,
            p_language text,p_products text[],p_location text) RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE
            actor bigint := public.yf20_transaction_actor();
            scope bigint := public.yf20_tenant_id();
            current_revision integer;
            saved_revision integer;
            product_names text[];
            product_id bigint;
        BEGIN
            SELECT settings_revision INTO current_revision FROM public.shgs WHERE id=scope FOR UPDATE;
            IF NOT FOUND OR current_revision<>p_revision THEN
                RAISE EXCEPTION USING ERRCODE='P4101', MESSAGE='Workspace settings changed';
            END IF;

            SELECT coalesce(array_agg(name ORDER BY position),ARRAY[]::text[]) INTO product_names
                FROM (SELECT DISTINCT ON (lower(name)) name,position
                      FROM unnest(p_products) WITH ORDINALITY AS input(name,position)
                      ORDER BY lower(name),position) AS products;

            UPDATE public.shgs SET name=p_name,preferred_language=p_language,
                settings=(settings-'workspace_setup_pending')||jsonb_build_object(
                    'organization_type',p_type,'declared_member_count',p_member_count,'workspace_products',product_names)
                WHERE id=scope RETURNING settings_revision INTO saved_revision;

            FOR product_id IN INSERT INTO public.products(shg_id,name)
                SELECT scope,product FROM unnest(product_names) AS input(product)
                ON CONFLICT (shg_id,lower(name)) DO NOTHING RETURNING id
            LOOP
                INSERT INTO public.audit_events(shg_id,actor_id,action,entity_type,entity_id)
                    VALUES(scope,actor,'catalog.product_created','product',product_id);
            END LOOP;

            IF NOT EXISTS(SELECT 1 FROM public.stock_locations WHERE shg_id=scope) THEN
                INSERT INTO public.stock_locations(shg_id,name,kind,purpose)
                    VALUES(scope,p_location,'facility','storage') ON CONFLICT (shg_id,name) DO NOTHING;
            END IF;
            INSERT INTO public.audit_events(shg_id,actor_id,action,entity_type,entity_id)
                VALUES(scope,actor,'shg.workspace_setup_saved','shg',scope);
            RETURN saved_revision;
        END $$;

        REVOKE ALL ON FUNCTION public.yf42_setup(integer,text,text,integer,text,text[],text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf42_setup(integer,text,text,integer,text,text[],text) TO yukti_runtime;
    """)


def downgrade():
    op.execute("DROP FUNCTION public.yf42_setup(integer,text,text,integer,text,text[],text)")
