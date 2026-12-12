"""Self-service SHG setup and inventory with optional cost evidence."""

from alembic import op

revision = "yf20_041_workspace_setup"
down_revision = "yf20_040_workflow_reads"


def upgrade():
    op.execute("""
        ALTER TABLE public.material_lots ALTER COLUMN unit_cost DROP NOT NULL;

        CREATE FUNCTION public.yf41_register(p_name text,p_email text,p_hash text,p_language text)
        RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE group_id bigint;
        BEGIN
            IF nullif(btrim(p_name),'') IS NULL OR p_email IS NULL
                OR p_hash IS NULL OR p_hash NOT LIKE 'stage07-pbkdf2$%'
                OR p_language NOT IN ('en','hi','te','mr','ta','gu','kn') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Registration details are incomplete';
            END IF;
            INSERT INTO public.shgs(name,preferred_language,settings)
                VALUES(p_name,p_language,jsonb_build_object('schema_version',1,'workspace_setup_pending',true)) RETURNING id INTO group_id;
            INSERT INTO public.users(shg_id,full_name,email,password_hash,role)
                VALUES(group_id,p_name,lower(p_email),p_hash,'coordinator');
            RETURN group_id;
        END $$;

        CREATE FUNCTION public.yf41_setup(p_revision integer,p_name text,p_type text,p_member_count integer,
            p_language text,p_products text[],p_location text) RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE actor bigint := public.yf20_transaction_actor(); scope bigint := public.yf20_tenant_id();
            group_row public.shgs%ROWTYPE; new_revision integer; product_id bigint;
        BEGIN
            SELECT * INTO group_row FROM public.shgs WHERE id=scope FOR UPDATE;
            IF NOT FOUND OR group_row.settings_revision<>p_revision THEN
                RAISE EXCEPTION USING ERRCODE='P4101', MESSAGE='Workspace settings changed';
            END IF;
            UPDATE public.shgs SET name=p_name,preferred_language=p_language,
                settings=(settings-'workspace_setup_pending')||jsonb_build_object(
                    'organization_type',p_type,'declared_member_count',p_member_count)
                WHERE id=scope RETURNING settings_revision INTO new_revision;
            FOR product_id IN INSERT INTO public.products(shg_id,name)
                SELECT scope,product FROM unnest(p_products) AS input(product)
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
            RETURN new_revision;
        END $$;

        REVOKE ALL ON FUNCTION public.yf41_register(text,text,text,text),
            public.yf41_setup(integer,text,text,integer,text,text[],text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf41_register(text,text,text,text),
            public.yf41_setup(integer,text,text,integer,text,text[],text) TO yukti_runtime;
    """)


def downgrade():
    raise RuntimeError("Preserve registered groups and stock entered without a known cost")
