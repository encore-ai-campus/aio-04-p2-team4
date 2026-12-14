-- 재고 감소 사유와 소비 통계 원본. 재고/활동과 같은 트랜잭션에서 기록합니다.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '45s';
SELECT pg_advisory_xact_lock(2026121401);

-- 과거 채팅 기록 중 실제 사용으로 명시된 항목만 조리와 구분합니다.
UPDATE public.activities SET type='use'
WHERE type='cook' AND source='AI 채팅 재료 사용' AND metadata->>'requestedAction'='consume';

CREATE TABLE IF NOT EXISTS public.ingredient_usage_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    fridge_id uuid NOT NULL REFERENCES public.fridges(id),
    actor_id uuid NOT NULL REFERENCES public.profiles(id),
    event_key text NOT NULL CHECK (btrim(event_key) <> ''),
    event_type text NOT NULL CHECK (event_type IN ('use','cook','discard','correction')),
    ingredient_name text NOT NULL CHECK (btrim(ingredient_name) <> ''),
    amount numeric CHECK (amount IS NULL OR (amount > 0 AND amount < 'Infinity'::numeric)),
    unit text NOT NULL CHECK (btrim(unit) <> ''),
    occurred_at timestamptz NOT NULL,
    activity_id bigint REFERENCES public.activities(id) ON DELETE SET NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (fridge_id,actor_id,event_key,ingredient_name,unit)
);
CREATE INDEX IF NOT EXISTS ingredient_usage_actor_date
    ON public.ingredient_usage_events(actor_id,occurred_at DESC) WHERE event_type IN ('use','cook');
ALTER TABLE public.ingredient_usage_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.ingredient_usage_events FROM PUBLIC,anon,authenticated;
COMMENT ON TABLE public.ingredient_usage_events IS '재고 감소 원본: use/cook만 소비 통계, discard/correction 제외. 활동 삭제와 독립 보존.';

CREATE OR REPLACE FUNCTION aimeal_private.record_inventory_usage(
    p_fridge uuid,p_actor uuid,p_key text,p_kind text,p_at timestamptz,
    p_ingredients jsonb,p_activity bigint,p_metadata jsonb
) RETURNS void LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    IF p_kind NOT IN ('use','cook','discard','correction') OR jsonb_typeof(p_ingredients) <> 'array' THEN
        RAISE EXCEPTION 'Invalid inventory usage event';
    END IF;
    INSERT INTO public.ingredient_usage_events
        (fridge_id,actor_id,event_key,event_type,ingredient_name,amount,unit,occurred_at,activity_id,metadata)
    SELECT p_fridge,p_actor,p_key,p_kind,btrim(i->>'name'),
           CASE WHEN bool_or(i->>'amount' IS NULL) THEN NULL ELSE sum((i->>'amount')::numeric) END,
           coalesce(nullif(btrim(i->>'unit'),''),'-'),p_at,p_activity,coalesce(p_metadata,'{}'::jsonb)
    FROM jsonb_array_elements(p_ingredients) i
    WHERE nullif(btrim(i->>'name'),'') IS NOT NULL
      AND (i->>'amount' IS NULL OR (i->>'amount')::numeric > 0)
    GROUP BY btrim(i->>'name'),coalesce(nullif(btrim(i->>'unit'),''),'-')
    ON CONFLICT (fridge_id,actor_id,event_key,ingredient_name,unit) DO NOTHING;
END;
$$;
REVOKE ALL ON FUNCTION aimeal_private.record_inventory_usage(uuid,uuid,text,text,timestamptz,jsonb,bigint,jsonb) FROM PUBLIC,anon,authenticated;

CREATE OR REPLACE FUNCTION aimeal_private.capture_inventory_usage()
RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE kind text; key text; ingredients jsonb;
BEGIN
    IF NEW.type='cook' AND NEW.source='레시피 조리 완료' THEN
        kind := 'cook';
        key := CASE WHEN nullif(NEW.metadata->>'requestId','') IS NOT NULL
                    THEN 'cook:' || (NEW.metadata->>'requestId') ELSE 'activity:' || NEW.id::text END;
    ELSIF NEW.metadata->>'event'='fridge_removal' AND NEW.type IN ('use','discard') THEN
        kind := NEW.type;
        key := NEW.metadata->>'eventKey';
    ELSE RETURN NEW;
    END IF;
    ingredients := coalesce(NEW.metadata->'usageIngredients',NEW.metadata->'usedIngredients');
    IF jsonb_typeof(ingredients)='array' THEN
        PERFORM aimeal_private.record_inventory_usage(NEW.fridge_id,NEW.actor_id,key,kind,
            NEW.occurred_at::timestamptz,ingredients,NEW.id,NEW.metadata);
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION aimeal_private.capture_inventory_usage() FROM PUBLIC,anon,authenticated;
DROP TRIGGER IF EXISTS capture_inventory_usage ON public.activities;
CREATE TRIGGER capture_inventory_usage AFTER INSERT ON public.activities
    FOR EACH ROW EXECUTE FUNCTION aimeal_private.capture_inventory_usage();

-- 과거 삭제 사유는 추측하지 않습니다. 구조화된 레시피 조리 완료만 보완합니다.
SELECT aimeal_private.record_inventory_usage(a.fridge_id,a.actor_id,
    CASE WHEN nullif(a.metadata->>'requestId','') IS NOT NULL THEN 'cook:'||(a.metadata->>'requestId')
         ELSE 'activity:'||a.id::text END,
    'cook',a.occurred_at::timestamptz,
    coalesce(a.metadata->'usageIngredients',a.metadata->'usedIngredients'),a.id,a.metadata)
FROM public.activities a WHERE a.type='cook' AND a.source='레시피 조리 완료'
    AND jsonb_typeof(coalesce(a.metadata->'usageIngredients',a.metadata->'usedIngredients'))='array';

CREATE OR REPLACE FUNCTION aimeal_private.profile_consumption_events(p_user_id uuid)
RETURNS TABLE(event_key text,ingredient text,unit text,amount numeric)
LANGUAGE plpgsql STABLE SET search_path = '' AS $$
BEGIN
    RETURN QUERY SELECT 'usage:'||e.event_key,e.ingredient_name,e.unit,e.amount
        FROM public.ingredient_usage_events e WHERE e.actor_id=p_user_id
          AND e.event_type IN ('use','cook')
          AND e.occurred_at BETWEEN statement_timestamp()-interval '30 days' AND statement_timestamp();
    -- 기존 별도 조리/채팅 소비 기록은 계속 읽습니다. 새 조리 경로는 이 두 테이블에 중복 적재하지 않습니다.
    RETURN QUERY SELECT 'profile:'||c.completion_id,c.ingredient,c.unit,c.amount
        FROM aimeal_private.consumption c WHERE c.user_id=p_user_id
          AND c.consumed_at BETWEEN statement_timestamp()-interval '30 days' AND statement_timestamp()
          AND NOT EXISTS (SELECT 1 FROM public.ingredient_usage_events e
              WHERE e.actor_id=c.user_id AND e.event_key='cook:'||c.completion_id);
    IF to_regclass('aimeal_home.consumptions') IS NOT NULL THEN
        RETURN QUERY SELECT 'home:'||c.id::text,c.name,c.unit,c.amount
            FROM aimeal_home.consumptions c WHERE c.actor_id=p_user_id
              AND c.at::timestamptz BETWEEN statement_timestamp()-interval '30 days' AND statement_timestamp();
    ELSIF to_regclass('public.consumptions') IS NOT NULL THEN
        RETURN QUERY SELECT 'home:'||c.id::text,c.name,c.unit,c.amount
            FROM public.consumptions c WHERE c.actor_id=p_user_id
              AND c.at::timestamptz BETWEEN statement_timestamp()-interval '30 days' AND statement_timestamp();
    END IF;
END;
$$;
REVOKE ALL ON FUNCTION aimeal_private.profile_consumption_events(uuid) FROM PUBLIC,anon,authenticated;
NOTIFY pgrst,'reload schema';
COMMIT;
