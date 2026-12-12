"""Accept Odia and Bengali during workspace registration."""

from alembic import op


revision = "yf20_044_regional_languages"
down_revision = "yf20_043_order_actuals"


def replace_registration(languages):
    op.execute(f"""
        CREATE OR REPLACE FUNCTION public.yf41_register(p_name text,p_email text,p_hash text,p_language text)
        RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE group_id bigint;
        BEGIN
            IF nullif(btrim(p_name),'') IS NULL OR p_email IS NULL
                OR p_hash IS NULL OR p_hash NOT LIKE 'stage07-pbkdf2$%'
                OR p_language IS NULL OR p_language NOT IN ({languages}) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Registration details are incomplete';
            END IF;
            INSERT INTO public.shgs(name,preferred_language,settings)
                VALUES(p_name,p_language,jsonb_build_object('schema_version',1,'workspace_setup_pending',true)) RETURNING id INTO group_id;
            INSERT INTO public.users(shg_id,full_name,email,password_hash,role)
                VALUES(group_id,p_name,lower(p_email),p_hash,'coordinator');
            RETURN group_id;
        END $$;
    """)


def upgrade():
    replace_registration("'en','hi','te','mr','ta','gu','kn','or','bn'")


def downgrade():
    replace_registration("'en','hi','te','mr','ta','gu','kn'")
