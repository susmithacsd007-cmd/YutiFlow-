"""Scoped writes for the staged production evidence ledger."""

from alembic import op

revision = "yf20_033_production"
down_revision = "yf20_032_stage_resources"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.yf33_production_actor(p_allocation bigint,p_member bigint)
        RETURNS bigint LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE actor bigint := nullif(current_setting('yuktiflow.actor_id',true),'')::bigint;
        BEGIN
            IF p_member IS NOT NULL THEN PERFORM public.yf20_transaction_actor(); END IF;
            IF EXISTS(SELECT 1 FROM public.work_allocations w
                JOIN public.members m ON m.id=w.member_id AND m.shg_id=w.shg_id
                JOIN public.users u ON u.id=actor AND u.shg_id=w.shg_id AND u.archived_at IS NULL
                WHERE w.id=p_allocation AND w.shg_id=public.yf20_tenant_id()
                AND ((p_member IS NOT NULL AND m.id=p_member)
                    OR (p_member IS NULL AND u.role='viewer' AND m.user_id=u.id AND EXISTS(
                        SELECT 1 FROM public.worker_memberships wm WHERE wm.member_id=m.id AND wm.shg_id=m.shg_id)))) THEN
                RETURN actor;
            END IF;
            RETURN NULL;
        END $$;

        CREATE FUNCTION public.yf33_report(p_allocation bigint,p_batch bigint,p_member bigint,p_mode text,
            p_quantity numeric,p_key text,p_evidence text)
        RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint;
                assignment public.work_allocations; previous public.production_reports; result public.production_reports;
                predecessor bigint;
                signature bytea := sha256(convert_to(jsonb_build_array(p_allocation,p_batch,p_member,p_mode,p_quantity,p_evidence)::text,'UTF8'));
                event_key text := 'b6:'||p_allocation||':'||p_key;
        BEGIN
            actor := public.yf33_production_actor(p_allocation,p_member);
            IF actor IS NULL THEN RETURN NULL; END IF;
            SELECT * INTO assignment FROM public.work_allocations WHERE id=p_allocation AND shg_id=scope FOR UPDATE;
            SELECT * INTO previous FROM public.production_reports WHERE shg_id=scope AND business_event_key=event_key;
            IF FOUND THEN
                IF previous.payload_hash<>signature OR previous.reported_by<>actor THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Production request key already used';
                END IF;
                RETURN to_jsonb(previous)-'payload_hash';
            END IF;
            IF p_key IS NULL OR char_length(p_key) NOT BETWEEN 1 AND 128 OR p_mode IS NULL
                OR p_mode NOT IN ('incremental','complete')
                OR (p_mode='incremental' AND (p_quantity IS NULL OR p_quantity<=0 OR p_quantity<>round(p_quantity,3)))
                OR (p_mode='complete' AND p_quantity IS NOT NULL)
                OR (p_member IS NOT NULL AND (nullif(btrim(p_evidence),'') IS NULL OR length(p_evidence)>500))
                OR assignment.status NOT IN ('planned','active')
                OR NOT EXISTS(SELECT 1 FROM public.orders WHERE id=assignment.order_id AND shg_id=scope
                    AND status IN ('confirmed','in_production'))
                OR NOT EXISTS(SELECT 1 FROM public.audit_events WHERE shg_id=scope AND entity_id=p_allocation
                    AND entity_type='work_allocation' AND action='member.work_response'
                    AND new_values->>'decision'='accept') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Confirmed order, member acceptance and valid report required';
            END IF;
            PERFORM 1 FROM public.production_batches WHERE id=p_batch AND shg_id=scope
                AND order_item_id=assignment.order_item_id AND product_version_id=assignment.product_version_id FOR UPDATE;
            IF NOT FOUND THEN RETURN NULL; END IF;
            SELECT predecessor_id INTO predecessor FROM public.product_tasks WHERE id=assignment.task_id;
            INSERT INTO public.production_reports(shg_id,batch_id,order_item_id,product_version_id,allocation_id,
                reported_by,quantity,idempotency_key,payload_hash,business_event_key,report_mode)
                VALUES(scope,p_batch,assignment.order_item_id,assignment.product_version_id,p_allocation,
                    actor,coalesce(p_quantity,1),event_key,signature,event_key,p_mode) RETURNING * INTO result;
            IF predecessor IS NOT NULL AND (
                SELECT coalesce(sum(i.accepted),0) FROM public.production_inspections i
                JOIN public.production_collections c ON c.id=i.collection_id AND c.shg_id=i.shg_id
                JOIN public.production_reports r ON r.id=c.report_id AND r.shg_id=c.shg_id
                JOIN public.work_allocations w ON w.id=r.allocation_id AND w.shg_id=r.shg_id
                WHERE r.batch_id=p_batch AND r.shg_id=scope AND w.task_id=predecessor
            ) < (
                SELECT sum(r.quantity) FROM public.production_reports r
                JOIN public.work_allocations w ON w.id=r.allocation_id AND w.shg_id=r.shg_id
                WHERE r.batch_id=p_batch AND r.shg_id=scope AND w.task_id=assignment.task_id
            ) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Predecessor accepted output is insufficient';
            END IF;
            INSERT INTO public.audit_events(shg_id,actor_id,order_id,action,entity_type,entity_id,new_values)
                VALUES(scope,actor,assignment.order_id,'production.reported','production_report',result.id,
                    jsonb_build_object('member_id',assignment.member_id,'confirmation_reference',p_evidence,
                        'source',CASE WHEN p_member IS NULL THEN 'direct' ELSE 'assisted' END));
            RETURN to_jsonb(result)-'payload_hash';
        END $$;

        CREATE FUNCTION public.yf33_history(p_allocation bigint) RETURNS SETOF jsonb
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
            SELECT (to_jsonb(r)-'payload_hash'-'business_event_key'-'idempotency_key')
                || jsonb_build_object('collected',coalesce((SELECT sum(c.quantity) FROM public.production_collections c
                    WHERE c.report_id=r.id),0),'accepted',coalesce((SELECT sum(i.accepted)
                    FROM public.production_inspections i JOIN public.production_collections c ON c.id=i.collection_id
                    WHERE c.report_id=r.id),0))
            FROM public.production_reports r WHERE r.shg_id=public.yf20_tenant_id()
                AND (p_allocation IS NULL OR r.allocation_id=p_allocation)
                AND public.yf33_production_actor(r.allocation_id,NULL) IS NOT NULL
            ORDER BY r.id DESC LIMIT 200
        $$;
        CREATE FUNCTION public.yf33_quality(p_kind text,p_parent bigint,p_key text,p_data jsonb)
        RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                report public.production_reports; collection public.production_collections;
                inspection public.production_inspections; result jsonb; prior jsonb; order_id_value bigint;
                final_stage boolean; reason text := nullif(btrim(p_data->>'reason'),'');
                signature jsonb := jsonb_build_array(p_kind,p_parent,p_data);
        BEGIN
            IF p_key IS NULL OR length(p_key) NOT BETWEEN 1 AND 128 THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Operation key required';
            END IF;
            PERFORM pg_advisory_xact_lock(hashtextextended('yf33:'||scope||':'||actor||':'||p_key,0));
            SELECT new_values INTO prior FROM public.audit_events WHERE shg_id=scope AND actor_id=actor
                AND action='production.quality' AND new_values->>'key'=p_key;
            IF FOUND THEN
                IF prior->'signature'<>signature THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Operation key already used';
                END IF;
                RETURN prior->'result';
            END IF;
            IF p_kind='collect' THEN
                SELECT * INTO report FROM public.production_reports WHERE id=p_parent AND shg_id=scope FOR UPDATE;
                IF NOT FOUND THEN RETURN NULL; END IF;
                INSERT INTO public.production_collections(shg_id,report_id,batch_id,quantity,collected_by)
                    VALUES(scope,report.id,report.batch_id,(p_data->>'quantity')::numeric,actor)
                    RETURNING * INTO collection;
                result := to_jsonb(collection);
            ELSIF p_kind='inspect' THEN
                SELECT * INTO collection FROM public.production_collections WHERE id=p_parent AND shg_id=scope FOR UPDATE;
                IF NOT FOUND THEN RETURN NULL; END IF;
                SELECT * INTO STRICT report FROM public.production_reports WHERE id=collection.report_id AND shg_id=scope;
                IF ((p_data->>'rejected')::numeric+(p_data->>'rework')::numeric>0
                    OR p_data->>'reinspection_of_id' IS NOT NULL) AND reason IS NULL THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Quality failure or reinspection evidence required';
                END IF;
                INSERT INTO public.production_inspections(shg_id,collection_id,batch_id,reinspection_of_id,
                    accepted,rejected,rework,inspected_by,reason)
                    VALUES(scope,collection.id,collection.batch_id,(p_data->>'reinspection_of_id')::bigint,
                        (p_data->>'accepted')::numeric,(p_data->>'rejected')::numeric,
                        (p_data->>'rework')::numeric,actor,reason) RETURNING * INTO inspection;
                SELECT t.is_final INTO final_stage FROM public.work_allocations w JOIN public.product_tasks t ON t.id=w.task_id
                    WHERE w.id=report.allocation_id AND w.shg_id=scope;
                IF p_data->>'location_id' IS NOT NULL THEN
                    IF final_stage IS DISTINCT FROM true OR inspection.accepted<=0 THEN
                        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Finished stock requires final accepted output';
                    END IF;
                    INSERT INTO public.finished_stock_lots(shg_id,product_version_id,inspection_id,location_id,quantity)
                        VALUES(scope,report.product_version_id,inspection.id,(p_data->>'location_id')::bigint,inspection.accepted);
                END IF;
                result := to_jsonb(inspection);
            ELSE
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Unknown quality operation';
            END IF;
            SELECT order_id INTO order_id_value FROM public.work_allocations WHERE id=report.allocation_id AND shg_id=scope;
            IF p_kind='inspect' AND inspection.rejected+inspection.rework>0 THEN
                result := result || jsonb_build_object('risk',jsonb_build_object('cause','quality_failure',
                    'severity',CASE WHEN inspection.rejected>0 THEN 'critical' ELSE 'warning' END,
                    'order_id',order_id_value,'inspection_id',inspection.id,'evidence',reason));
            END IF;
            INSERT INTO public.audit_events(shg_id,actor_id,order_id,action,entity_type,entity_id,new_values)
                VALUES(scope,actor,order_id_value,'production.quality',
                    CASE WHEN p_kind='inspect' THEN 'production_inspection' ELSE 'production_collection' END,
                    (result->>'id')::bigint,jsonb_build_object('key',p_key,'signature',signature,'result',result));
            RETURN result;
        END $$;
        REVOKE ALL ON FUNCTION public.yf33_quality(text,bigint,text,jsonb) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf33_quality(text,bigint,text,jsonb) TO yukti_runtime;
        REVOKE ALL ON FUNCTION public.yf33_production_actor(bigint,bigint),
            public.yf33_report(bigint,bigint,bigint,text,numeric,text,text), public.yf33_history(bigint) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf33_report(bigint,bigint,bigint,text,numeric,text,text),
            public.yf33_history(bigint) TO yukti_runtime;
    """)


def downgrade():
    op.execute("DROP FUNCTION public.yf33_quality(text,bigint,text,jsonb)")
    op.execute("DROP FUNCTION public.yf33_history(bigint), public.yf33_report(bigint,bigint,bigint,text,numeric,text,text)")
    op.execute("DROP FUNCTION public.yf33_production_actor(bigint,bigint)")
