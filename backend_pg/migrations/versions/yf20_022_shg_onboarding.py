"""Expose narrow invite-based onboarding and coordinator settings operations."""

from alembic import op

revision = "yf20_022_shg_onboarding"
down_revision = "yf20_021_decision_boundary"


def upgrade():
    op.execute("""
        ALTER TABLE public.onboarding_sessions ADD COLUMN started_at timestamptz;

        CREATE FUNCTION public.yf22_onboarding_access(p_hash bytea, p_start boolean)
        RETURNS TABLE(questionnaire_version integer, revision integer, answers jsonb,
                      expires_at timestamptz, shg_id bigint)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        BEGIN
            IF p_start THEN
                UPDATE public.onboarding_sessions s SET started_at=now()
                WHERE s.resume_token_hash=p_hash AND s.started_at IS NULL AND s.expires_at>now();
            END IF;
            RETURN QUERY SELECT s.questionnaire_version,s.revision,s.answers,s.expires_at,s.shg_id
                FROM public.onboarding_sessions s
                WHERE s.resume_token_hash=p_hash AND s.started_at IS NOT NULL AND s.expires_at>now();
        END $$;

        CREATE FUNCTION public.yf22_onboarding_save(p_hash bytea,p_revision integer,p_answers jsonb)
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        BEGIN
            IF jsonb_typeof(p_answers) IS DISTINCT FROM 'object'
                OR p_answers - ARRAY['name','registration_no','village','district','state','preferred_language',
                                     'production_modes','work_modes','product_categories','facility_details',
                                     'equipment_needed','equipment_details','assisted_access','accessibility_notes',
                                     'pricing_preference','finance_notes'] <> '{}'::jsonb THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Unsupported onboarding field';
            END IF;
            UPDATE public.onboarding_sessions s
            SET answers=p_answers, revision=s.revision+1,
                language=coalesce(p_answers->>'preferred_language',s.language)
            WHERE s.resume_token_hash=p_hash AND s.revision=p_revision AND s.started_at IS NOT NULL
                AND s.confirmed_at IS NULL AND s.expires_at>now();
            RETURN FOUND;
        END $$;

        CREATE FUNCTION public.yf22_onboarding_confirm(
            p_hash bytea,p_revision integer,p_email text,p_name text,p_password_hash text)
        RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE s public.onboarding_sessions%ROWTYPE; group_id bigint; actor bigint;
        BEGIN
            SELECT * INTO s FROM public.onboarding_sessions
                WHERE resume_token_hash=p_hash AND started_at IS NOT NULL AND expires_at>now() FOR UPDATE;
            IF NOT FOUND OR s.revision<>p_revision OR s.questionnaire_version<>1 THEN
                RAISE EXCEPTION USING ERRCODE='P2201', MESSAGE='Onboarding revision conflict';
            END IF;
            IF s.shg_id IS NOT NULL THEN
                IF NOT EXISTS (SELECT 1 FROM public.users u WHERE u.id=s.confirmed_by AND u.email=p_email) THEN
                    RAISE EXCEPTION USING ERRCODE='P2201', MESSAGE='Onboarding already confirmed';
                END IF;
                RETURN s.shg_id;
            END IF;
            IF nullif(btrim(s.answers->>'name'),'') IS NULL OR s.answers->>'preferred_language' IS NULL
                OR NOT (s.answers ?& ARRAY['production_modes','work_modes','product_categories','assisted_access'])
                OR nullif(btrim(p_email),'') IS NULL OR nullif(btrim(p_name),'') IS NULL
                OR p_password_hash NOT LIKE 'stage07-pbkdf2$%' THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Onboarding draft is incomplete';
            END IF;
            INSERT INTO public.shgs(name,registration_no,village,district,state,preferred_language,settings)
                VALUES (s.answers->>'name',s.answers->>'registration_no',s.answers->>'village',
                    s.answers->>'district',s.answers->>'state',s.answers->>'preferred_language',
                    (s.answers - ARRAY['name','registration_no','village','district','state'])
                     - 'preferred_language' || jsonb_build_object('schema_version',1))
                RETURNING id INTO group_id;
            INSERT INTO public.users(shg_id,full_name,email,password_hash,role)
                VALUES(group_id,p_name,p_email,p_password_hash,'coordinator') RETURNING id INTO actor;
            UPDATE public.onboarding_sessions SET shg_id=group_id,confirmed_by=actor,confirmed_at=now()
                WHERE id=s.id;
            INSERT INTO public.audit_events(shg_id,actor_id,action,entity_type,entity_id,new_values)
                VALUES(group_id,actor,'shg.onboarding_confirmed','shg',group_id,
                    jsonb_build_object('questionnaire_version',s.questionnaire_version));
            RETURN group_id;
        END $$;

        CREATE OR REPLACE FUNCTION public.yf20_settings_record() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        BEGIN
            IF TG_OP='INSERT' OR NEW.settings_revision<>OLD.settings_revision THEN
                INSERT INTO public.shg_settings_revisions(shg_id,revision,snapshot,actor_id)
                    VALUES(NEW.id,NEW.settings_revision,to_jsonb(NEW),
                        CASE WHEN TG_OP='UPDATE' AND public.yf20_tenant_id()=NEW.id
                             THEN nullif(current_setting('yuktiflow.actor_id',true),'')::bigint END);
            END IF;
            RETURN NEW;
        END $$;

        CREATE FUNCTION public.yf22_settings_update(p_revision integer,p_profile jsonb,p_operating jsonb)
        RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE actor bigint := public.yf20_transaction_actor(); scope bigint := public.yf20_tenant_id();
                before_row public.shgs%ROWTYPE; after_row public.shgs%ROWTYPE;
        BEGIN
            IF jsonb_typeof(p_profile) IS DISTINCT FROM 'object' OR jsonb_typeof(p_operating) IS DISTINCT FROM 'object'
                OR p_profile - ARRAY['name','registration_no','village','district','state','preferred_language'] <> '{}'::jsonb
                OR p_operating - ARRAY['production_modes','work_modes','product_categories','facility_details',
                                       'equipment_needed','equipment_details','assisted_access','accessibility_notes'] <> '{}'::jsonb THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Unsupported settings field';
            END IF;
            SELECT * INTO before_row FROM public.shgs WHERE id=scope FOR UPDATE;
            IF NOT FOUND OR before_row.settings_revision<>p_revision THEN
                RAISE EXCEPTION USING ERRCODE='P2201', MESSAGE='Settings revision conflict';
            END IF;
            UPDATE public.shgs SET
                name=coalesce(p_profile->>'name',name),
                registration_no=CASE WHEN p_profile ? 'registration_no' THEN p_profile->>'registration_no' ELSE registration_no END,
                village=CASE WHEN p_profile ? 'village' THEN p_profile->>'village' ELSE village END,
                district=CASE WHEN p_profile ? 'district' THEN p_profile->>'district' ELSE district END,
                state=CASE WHEN p_profile ? 'state' THEN p_profile->>'state' ELSE state END,
                preferred_language=coalesce(p_profile->>'preferred_language',preferred_language),
                settings=settings || p_operating
                WHERE id=scope RETURNING * INTO after_row;
            IF before_row.settings_revision<>after_row.settings_revision THEN
                INSERT INTO public.audit_events(shg_id,actor_id,action,entity_type,entity_id,old_values,new_values)
                VALUES(scope,actor,'shg.settings_updated','shg',scope,to_jsonb(before_row),to_jsonb(after_row));
            END IF;
            RETURN after_row.settings_revision;
        END $$;
    """)

    for signature in (
        "yf22_onboarding_access(bytea,boolean)",
        "yf22_onboarding_save(bytea,integer,jsonb)",
        "yf22_onboarding_confirm(bytea,integer,text,text,text)",
        "yf22_settings_update(integer,jsonb,jsonb)",
    ):
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{signature} TO yukti_runtime")
    op.execute("GRANT SELECT ON public.shg_settings_revisions TO yukti_runtime")


def downgrade():
    raise RuntimeError("Use forward recovery to preserve onboarding and settings history")
