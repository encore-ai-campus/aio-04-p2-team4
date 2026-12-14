-- 재고 기록과 벡터 버전 변경은 같은 트랜잭션에서 처리한다.
CREATE OR REPLACE FUNCTION public.aimeal_fridge_ingredient_before_insert()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
DECLARE
    previous public.fridge_ingredients%ROWTYPE;
    before_names text[]; after_names text[]; has_items boolean;
BEGIN
    -- 냉장고 단위 직렬화: 동시 구매/소비가 동일한 이전 잔액을 읽지 않게 한다.
    PERFORM 1 FROM public.fridges WHERE id = NEW.fridge_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION '냉장고가 존재하지 않습니다.'; END IF;
    -- identity 기본값은 잠금 대기 전에 할당될 수 있으므로 잠금 획득 후 최종 순서를 부여한다.
    NEW.record_no := nextval(pg_get_serial_sequence('public.fridge_ingredients','record_no'));
    SELECT * INTO previous FROM public.fridge_ingredients
    WHERE fridge_id = NEW.fridge_id AND lot_id = NEW.lot_id
    ORDER BY record_no DESC LIMIT 1;
    IF FOUND THEN
        IF previous.unit IS DISTINCT FROM NEW.unit THEN
            RAISE EXCEPTION '같은 묶음의 단위는 변경할 수 없습니다. 단위를 변환하거나 새 묶음을 사용하세요.';
        END IF;
        NEW.total_quantity := previous.total_quantity + NEW.quantity;
    ELSE
        NEW.total_quantity := NEW.quantity;
    END IF;
    -- NULL + 숫자는 NULL: 수량 미상의 잔액을 임의로 추정하지 않는다.
    IF NEW.total_quantity IS NOT NULL THEN
        NEW.is_available := NEW.total_quantity > 0;
    END IF;
    -- BEFORE에서 비교하므로 한 INSERT로 여러 행을 추가해도 각 행이 순서대로 반영된다.
    SELECT coalesce(array_agg(DISTINCT ingredient_name ORDER BY ingredient_name), ARRAY[]::text[])
    INTO before_names FROM public.fridge_ingredients_current
    WHERE fridge_id = NEW.fridge_id AND is_available;
    SELECT coalesce(array_agg(DISTINCT ingredient_name ORDER BY ingredient_name), ARRAY[]::text[])
    INTO after_names FROM (
        SELECT ingredient_name FROM public.fridge_ingredients_current
        WHERE fridge_id = NEW.fridge_id AND lot_id <> NEW.lot_id AND is_available
        UNION ALL SELECT NEW.ingredient_name WHERE NEW.is_available
    ) current_names;
    IF before_names IS DISTINCT FROM after_names THEN
        has_items := cardinality(after_names) > 0;
        UPDATE public.fridges SET ingredients_version = ingredients_version + 1,
            embedding_status = CASE WHEN has_items THEN 'pending' ELSE 'empty' END,
            embedding = CASE WHEN has_items THEN embedding ELSE NULL END,
            embedding_text = CASE WHEN has_items THEN embedding_text ELSE NULL END,
            embedding_model = CASE WHEN has_items THEN embedding_model ELSE NULL END,
            embedding_version = CASE WHEN has_items THEN embedding_version ELSE NULL END,
            embedded_ingredients_version = CASE WHEN has_items THEN embedded_ingredients_version ELSE NULL END,
            embedded_at = CASE WHEN has_items THEN embedded_at ELSE NULL END
        WHERE id = NEW.fridge_id;
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS aimeal_fridge_ingredient_before_insert ON public.fridge_ingredients;
CREATE TRIGGER aimeal_fridge_ingredient_before_insert BEFORE INSERT
    ON public.fridge_ingredients FOR EACH ROW
    EXECUTE FUNCTION public.aimeal_fridge_ingredient_before_insert();

CREATE OR REPLACE FUNCTION public.aimeal_fridge_history_immutable()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
    RAISE EXCEPTION '재고 이력은 수정·삭제하지 않습니다. 새 행을 INSERT하세요.';
END;
$$;
DROP TRIGGER IF EXISTS aimeal_fridge_history_immutable ON public.fridge_ingredients;
CREATE TRIGGER aimeal_fridge_history_immutable BEFORE UPDATE OR DELETE
    ON public.fridge_ingredients FOR EACH ROW
    EXECUTE FUNCTION public.aimeal_fridge_history_immutable();

-- 기존 방식의 전체 이력 조회·행별 무조건 무효화는 제거한다.
DROP TRIGGER IF EXISTS aimeal_fridge_ingredients_changed ON public.fridge_ingredients;
DROP FUNCTION IF EXISTS public.aimeal_fridge_ingredients_changed();
DROP FUNCTION IF EXISTS public.aimeal_invalidate_fridge(uuid);

CREATE OR REPLACE FUNCTION public.aimeal_invalidate_preferences(target uuid)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
DECLARE has_items boolean;
BEGIN
    INSERT INTO public.user_ingredient_preferences_embeddings(user_id)
        SELECT id FROM public.profiles WHERE id = target ON CONFLICT DO NOTHING;
    PERFORM 1 FROM public.user_ingredient_preferences_embeddings WHERE user_id = target FOR UPDATE;
    SELECT EXISTS (SELECT 1 FROM public.user_ingredient_preferences
        WHERE user_id = target AND preference = 'like') INTO has_items;
    UPDATE public.user_ingredient_preferences_embeddings
    SET preferences_version = preferences_version + 1,
        embedding_status = CASE WHEN has_items THEN 'pending' ELSE 'empty' END,
        embedding = CASE WHEN has_items THEN embedding ELSE NULL END,
        embedding_text = CASE WHEN has_items THEN embedding_text ELSE NULL END,
        embedding_model = CASE WHEN has_items THEN embedding_model ELSE NULL END,
        embedding_version = CASE WHEN has_items THEN embedding_version ELSE NULL END,
        embedded_preferences_version = CASE WHEN has_items THEN embedded_preferences_version ELSE NULL END,
        embedded_at = CASE WHEN has_items THEN embedded_at ELSE NULL END
    WHERE user_id = target;
END;
$$;

CREATE OR REPLACE FUNCTION public.aimeal_preferences_changed()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.preference = 'like' THEN PERFORM public.aimeal_invalidate_preferences(NEW.user_id); END IF;
    ELSIF TG_OP = 'DELETE' THEN
        IF OLD.preference = 'like' THEN PERFORM public.aimeal_invalidate_preferences(OLD.user_id); END IF;
    ELSIF (OLD.user_id, OLD.ingredient_name, OLD.preference)
        IS DISTINCT FROM (NEW.user_id, NEW.ingredient_name, NEW.preference) THEN
        IF OLD.preference = 'like' THEN PERFORM public.aimeal_invalidate_preferences(OLD.user_id); END IF;
        IF NEW.preference = 'like' AND (OLD.preference <> 'like' OR NEW.user_id <> OLD.user_id) THEN
            PERFORM public.aimeal_invalidate_preferences(NEW.user_id);
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
DROP TRIGGER IF EXISTS aimeal_preferences_changed ON public.user_ingredient_preferences;
CREATE TRIGGER aimeal_preferences_changed AFTER INSERT OR UPDATE OR DELETE
    ON public.user_ingredient_preferences FOR EACH ROW EXECUTE FUNCTION public.aimeal_preferences_changed();

-- 기존 레시피 재료 행별 버전 증가 로직 제거. 냉장고·선호 트리거는 유지한다.
DROP TRIGGER IF EXISTS aimeal_recipe_ingredients_changed ON public.recipe_ingredients;
DROP FUNCTION IF EXISTS public.aimeal_recipe_ingredients_changed();

DO $$
DECLARE tab text;
BEGIN
    FOREACH tab IN ARRAY ARRAY['profiles','user_ingredient_preferences',
        'user_ingredient_preferences_embeddings','fridges','fridge_members','fridge_ingredients_notes',
        'recipes','recipe_ingredients','recipe_embeddings']
    LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS aimeal_updated_at ON public.%I', tab);
        EXECUTE format('CREATE TRIGGER aimeal_updated_at BEFORE UPDATE ON public.%I '
            'FOR EACH ROW EXECUTE FUNCTION public.aimeal_touch_updated_at()', tab);
    END LOOP;
END;
$$;
-- 캐시 무효화 함수를 브라우저 RPC로 직접 호출하지 못하게 한다.
REVOKE ALL ON FUNCTION public.aimeal_invalidate_preferences(uuid) FROM PUBLIC, anon, authenticated;
