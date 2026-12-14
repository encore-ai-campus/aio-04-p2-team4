-- 기존 인증 프로필 RPC에 전체 집계/상위 5개/단위별 사용량을 추가합니다.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='45s';
SELECT pg_advisory_xact_lock(2026121402);
CREATE OR REPLACE FUNCTION aimeal_private.consumption_statistics(p_user_id uuid)
RETURNS jsonb LANGUAGE sql STABLE SET search_path='' AS $$
WITH bounds AS MATERIALIZED (
    SELECT (statement_timestamp() AT TIME ZONE 'Asia/Seoul')::date AS today,
           (((statement_timestamp() AT TIME ZONE 'Asia/Seoul')::date-29)::timestamp AT TIME ZONE 'Asia/Seoul') AS start_at,
           statement_timestamp() AS end_at
), events AS MATERIALIZED (
    SELECT 'usage:'||e.event_key AS event_key,e.ingredient_name AS name,e.unit,e.amount
    FROM public.ingredient_usage_events e CROSS JOIN bounds b
    WHERE e.actor_id=p_user_id AND e.event_type IN ('use','cook')
      AND e.occurred_at BETWEEN b.start_at AND b.end_at
    UNION ALL
    SELECT 'profile:'||c.completion_id,c.ingredient,c.unit,c.amount
    FROM aimeal_private.consumption c CROSS JOIN bounds b
    WHERE c.user_id=p_user_id AND c.consumed_at BETWEEN b.start_at AND b.end_at
      AND NOT EXISTS (SELECT 1 FROM public.ingredient_usage_events e
                      WHERE e.actor_id=c.user_id AND e.event_key='cook:'||c.completion_id)
    UNION ALL
    SELECT 'home:'||c.id::text,c.name,c.unit,c.amount
    FROM public.consumptions c CROSS JOIN bounds b
    WHERE c.actor_id=p_user_id AND c.at::timestamptz BETWEEN b.start_at AND b.end_at
), amounts AS (
    SELECT name,unit,round(sum(amount),6) AS total,
           count(*) FILTER (WHERE amount IS NULL) AS unknown_count
    FROM events GROUP BY name,unit
), ingredients AS MATERIALIZED (
    SELECT e.name,count(DISTINCT e.event_key) AS uses,
           (SELECT jsonb_agg(jsonb_build_object('unit',a.unit,'total',a.total,'unknown_count',a.unknown_count) ORDER BY a.unit)
            FROM amounts a WHERE a.name=e.name) AS amounts
    FROM events e GROUP BY e.name
)
SELECT jsonb_build_object(
    'period_start',(b.today-29)::text,'period_end',b.today::text,
    'usage_record_count',coalesce((SELECT sum(uses) FROM ingredients),0),
    'ingredient_kind_count',(SELECT count(*) FROM ingredients),
    'removal_record_count',(SELECT count(DISTINCT (e.event_key,e.ingredient_name))
        FROM public.ingredient_usage_events e WHERE e.actor_id=p_user_id
          AND e.event_type IN ('use','discard') AND e.occurred_at BETWEEN b.start_at AND b.end_at),
    'top_ingredients',coalesce((SELECT jsonb_agg(to_jsonb(i) ORDER BY i.uses DESC,i.name)
                               FROM (SELECT * FROM ingredients ORDER BY uses DESC,name LIMIT 5) i),'[]'::jsonb),
    'ingredient_totals',coalesce((SELECT jsonb_agg(jsonb_build_object('name',i.name,'amounts',i.amounts) ORDER BY i.name)
                                 FROM ingredients i),'[]'::jsonb)
) FROM bounds b;
$$;
REVOKE ALL ON FUNCTION aimeal_private.consumption_statistics(uuid) FROM PUBLIC,anon,authenticated;

-- 다른 프로필 항목·인증 조건을 유지하고 기존 반환값에 집계만 추가합니다.
DO $$
DECLARE definition text;
BEGIN
    SELECT pg_get_functiondef('public.aimeal_profile()'::regprocedure) INTO definition;
    IF position('aimeal_private.consumption_statistics(current_id)' IN definition)=0 THEN
        IF position('RETURN result;' IN definition)=0 THEN
            RAISE EXCEPTION 'Profile function differs from expected definition; no changes applied';
        END IF;
        EXECUTE replace(definition,'RETURN result;',
            'RETURN result || jsonb_build_object(''consumption_statistics'', aimeal_private.consumption_statistics(current_id));');
    END IF;
END;
$$;
NOTIFY pgrst,'reload schema';
COMMIT;
