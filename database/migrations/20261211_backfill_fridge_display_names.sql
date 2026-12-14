-- 기존 상품명을 표시명으로 복사한다. ingredient_name은 변경하지 않는다.
-- 재고 원장은 UPDATE 금지이므로 묶음별 새 이력을 추가한다.
-- 표시명이 이미 있는 묶음은 제외하여 반복 실행해도 중복 이력이 생기지 않는다.
DO $backfill$
BEGIN
    -- 재고 쓰기 트리거와 같은 냉장고 잠금으로 동시 구매/소비를 직렬화한다.
    PERFORM id FROM public.fridges ORDER BY id FOR UPDATE;

    INSERT INTO public.fridge_ingredients
        (fridge_id, lot_id, ingredient_name, display_name, quantity, unit,
         storage_method, use_by_date, is_available, created_by)
    SELECT fridge_id, lot_id, ingredient_name, ingredient_name,
           CASE WHEN total_quantity IS NULL THEN NULL ELSE 0 END, unit,
           storage_method, use_by_date, is_available, created_by
    FROM public.fridge_ingredients_current
    WHERE nullif(btrim(display_name), '') IS NULL
    ORDER BY fridge_id, lot_id;
END;
$backfill$;
