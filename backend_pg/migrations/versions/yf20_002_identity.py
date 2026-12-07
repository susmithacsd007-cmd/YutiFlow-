"""Scope inherited records and introduce onboarding and verified workforce identity."""

from alembic import op

revision = "yf20_002_identity"
down_revision = "yf20_001_actor_tenant"

# In dependency order. Legacy writes can omit shg_id; the trigger fills it.
parents = (
    ("member_availability", "member_id", "members"),
    ("production_events", "allocation_id", "work_allocations"),
    ("inventory_movements", "lot_id", "material_lots"),
    ("recovery_plans", "order_id", "orders"),
    ("recovery_candidates", "plan_id", "recovery_plans"),
)
links = (
    ("member_availability", "confirmed_by", "users"),
    ("production_events", "recorded_by", "users"),
    ("production_events", "voided_by", "users"),
    ("production_events", "rework_of_id", "production_events"),
    ("inventory_movements", "created_by", "users"),
    ("inventory_movements", "reservation_id", "material_reservations"),
    ("inventory_movements", "production_event_id", "production_events"),
    ("inventory_movements", "reverses_id", "inventory_movements"),
    ("recovery_plans", "created_by", "users"),
    ("recovery_plans", "approved_by", "users"),
    ("recovery_plans", "disruption_id", "disruption_events"),
)


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    for table in ("work_allocations", "material_reservations", "disruption_events"):
        op.execute(f"ALTER TABLE public.{table} ADD CONSTRAINT uq20_{table}_tenant UNIQUE(id, shg_id)")
    op.execute("""
        CREATE FUNCTION public.yf20_inherit_tenant() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, public AS $func$
        DECLARE scope_id bigint;
        BEGIN
            EXECUTE format('SELECT shg_id FROM public.%I WHERE id = $1', TG_ARGV[1])
                INTO scope_id USING (to_jsonb(NEW)->>TG_ARGV[0])::bigint;
            IF scope_id IS NULL OR (NEW.shg_id IS NOT NULL AND NEW.shg_id <> scope_id) THEN
                RAISE EXCEPTION USING ERRCODE='23503', MESSAGE='Invalid parent SHG scope';
            END IF;
            NEW.shg_id := scope_id;
            RETURN NEW;
        END $func$
    """)
    for table, column, parent in parents:
        op.execute(f"ALTER TABLE public.{table} ADD COLUMN shg_id bigint")
        # Preserve original update timestamps and permit the internal ledger
        # backfill under the transactional table lock.
        guard = {
            "inventory_movements": "trg_mv_guard",
            "production_events": "trg_pe_guard",
            "member_availability": "trg_member_availability_upd",
            "recovery_plans": "trg_recovery_plans_upd",
            "recovery_candidates": "trg_recovery_candidates_upd",
        }[table]
        op.execute(f"ALTER TABLE public.{table} DISABLE TRIGGER {guard}")
        op.execute(f"""
            UPDATE public.{table} AS child SET shg_id = parent.shg_id
            FROM public.{parent} AS parent WHERE parent.id = child.{column}
        """)
        op.execute(f"ALTER TABLE public.{table} ENABLE TRIGGER {guard}")
        op.execute(f"ALTER TABLE public.{table} ALTER COLUMN shg_id SET NOT NULL")
        op.execute(f"ALTER TABLE public.{table} ADD CONSTRAINT uq20_{table}_tenant UNIQUE(id, shg_id)")
        op.execute(f"""
            ALTER TABLE public.{table} ADD CONSTRAINT fk20_{table}_parent
            FOREIGN KEY ({column}, shg_id) REFERENCES public.{parent}(id, shg_id)
        """)
        op.execute(f"""
            CREATE TRIGGER aa_yf20_scope BEFORE INSERT OR UPDATE ON public.{table}
            FOR EACH ROW EXECUTE FUNCTION public.yf20_inherit_tenant('{column}', '{parent}')
        """)
        op.execute(f"CREATE INDEX ix20_{table}_scope ON public.{table}(shg_id, {column})")
    for table, column, target in links:
        op.execute(f"""
            ALTER TABLE public.{table} ADD CONSTRAINT fk20_{table}_{column}
            FOREIGN KEY ({column}, shg_id) REFERENCES public.{target}(id, shg_id)
        """)
    op.execute("""
        CREATE TABLE public.shg_role_assignments (
            shg_id bigint NOT NULL, user_id bigint NOT NULL, role text NOT NULL CHECK (btrim(role) <> ''),
            granted_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (shg_id, user_id, role), FOREIGN KEY (user_id, shg_id) REFERENCES public.users(id, shg_id)
        );
        INSERT INTO public.shg_role_assignments(shg_id,user_id,role) SELECT shg_id,id,role FROM public.users;
        CREATE TABLE public.onboarding_sessions (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            resume_token_hash bytea UNIQUE NOT NULL CHECK (octet_length(resume_token_hash)=32),
            questionnaire_version integer NOT NULL CHECK (questionnaire_version>0),
            answers jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(answers)='object'),
            revision integer NOT NULL DEFAULT 1 CHECK (revision>0),
            language text NOT NULL DEFAULT 'en',
            expires_at timestamptz NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            confirmed_at timestamptz, shg_id bigint UNIQUE REFERENCES public.shgs(id), confirmed_by bigint,
            CHECK (expires_at>created_at),
            CHECK ((confirmed_at IS NULL AND shg_id IS NULL AND confirmed_by IS NULL)
                OR (confirmed_at IS NOT NULL AND shg_id IS NOT NULL AND confirmed_by IS NOT NULL
                    AND confirmed_at BETWEEN created_at AND expires_at)),
            FOREIGN KEY (confirmed_by, shg_id) REFERENCES public.users(id, shg_id)
        );
        CREATE TABLE public.shg_settings_revisions (
            shg_id bigint NOT NULL REFERENCES public.shgs(id), revision integer NOT NULL CHECK (revision>0),
            snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot)='object'),
            actor_id bigint, recorded_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(shg_id, revision), FOREIGN KEY(actor_id, shg_id) REFERENCES public.users(id, shg_id)
        );
        INSERT INTO public.shg_settings_revisions(shg_id,revision,snapshot)
            SELECT id,1,to_jsonb(shgs) FROM public.shgs;
        CREATE TABLE public.workers (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE public.worker_memberships (
            worker_id bigint NOT NULL REFERENCES public.workers(id), shg_id bigint NOT NULL,
            member_id bigint NOT NULL, verified_by bigint NOT NULL, verified_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(worker_id,shg_id), UNIQUE(member_id), UNIQUE(worker_id,shg_id,member_id),
            FOREIGN KEY(member_id,shg_id) REFERENCES public.members(id,shg_id),
            FOREIGN KEY(verified_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE TABLE public.worker_daily_participation (
            worker_id bigint NOT NULL, shg_id bigint NOT NULL, member_id bigint NOT NULL,
            work_date date NOT NULL, state text NOT NULL CHECK(state IN ('join','not_join','pending')),
            confirmed_minutes integer, recorded_by bigint NOT NULL, recorded_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(worker_id,shg_id,work_date),
            FOREIGN KEY(worker_id,shg_id,member_id) REFERENCES public.worker_memberships(worker_id,shg_id,member_id),
            FOREIGN KEY(recorded_by,shg_id) REFERENCES public.users(id,shg_id),
            CHECK ((state='join' AND confirmed_minutes IS NOT NULL AND confirmed_minutes BETWEEN 1 AND 1440)
                OR (state<>'join' AND confirmed_minutes IS NULL))
        );
        CREATE UNIQUE INDEX uq20_worker_daily_join ON public.worker_daily_participation(worker_id,work_date) WHERE state='join';
        CREATE INDEX ix20_daily_shg_date ON public.worker_daily_participation(shg_id,work_date,state)
    """)


def downgrade():
    for table in ("worker_daily_participation", "worker_memberships", "workers",
                  "shg_settings_revisions", "onboarding_sessions", "shg_role_assignments"):
        op.drop_table(table, schema="public")
    for table, column, _ in reversed(links):
        op.drop_constraint(f"fk20_{table}_{column}", table, schema="public")
    for table, _, _ in reversed(parents):
        op.execute(f"DROP TRIGGER aa_yf20_scope ON public.{table}")
        op.drop_column(table, "shg_id", schema="public")
    op.execute("DROP FUNCTION public.yf20_inherit_tenant()")
    for table in ("disruption_events", "material_reservations", "work_allocations"):
        op.drop_constraint(f"uq20_{table}_tenant", table, schema="public")
