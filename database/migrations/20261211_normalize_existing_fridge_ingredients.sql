-- 검토한 기존 상품만 변환한다. 표시명, 수량, 소비기한은 보존한다.
-- 과거 원장은 수정하지 않고 같은 lot_id에 수량 증감 없는 이력을 추가한다.
-- 실행 전 표준명과 영수증 근거를 다시 검증한다. 반복 실행 시 추가 변경 없음.
DO $normalize$
BEGIN
    PERFORM id FROM public.fridges ORDER BY id FOR UPDATE;

    WITH reviewed(product_name, target_name, needs_receipt) AS (
        VALUES ('*알배기(쌈배추)', '배추', true),
               ('*알통란', '달걀', true),
               ('루비 미니-사과', '사과', true),
               ('사조부산어묵압', '어묵', true),
               ('서울목장신선우', '우유', true),
               ('초당콩나물', '콩나물', true),
               ('청양고추', '청고추', false)
    ), lookup AS (
        SELECT name AS input_name, ingredient_id FROM public.recipe_ingredient_dictionary
        UNION
        SELECT alias, ingredient_id FROM public.recipe_ingredient_aliases
    ), unique_names AS (
        SELECT l.input_name, min(d.name) AS canonical_name
        FROM lookup l JOIN public.recipe_ingredient_dictionary d USING (ingredient_id)
        GROUP BY l.input_name HAVING count(DISTINCT l.ingredient_id) = 1
    ), targets AS (
        SELECT c.*, r.target_name
        FROM public.fridge_ingredients_current c
        JOIN reviewed r ON r.product_name = c.ingredient_name
        JOIN unique_names valid ON valid.input_name = r.target_name
                               AND valid.canonical_name = r.target_name
        WHERE (NOT r.needs_receipt AND EXISTS (
            SELECT 1 FROM unique_names n
            WHERE n.input_name = c.ingredient_name AND n.canonical_name = r.target_name
        )) OR (r.needs_receipt AND EXISTS (
            SELECT 1 FROM public.receipt_lines l
            JOIN public.receipts receipt ON receipt.id = l.receipt_id AND receipt.fridge_id = c.fridge_id
            JOIN unique_names n ON n.input_name = btrim(l.standard_name)
            WHERE l.fridge_id = c.fridge_id AND receipt.status = 'confirmed'
              AND c.ingredient_name IN (l.raw_name, l.fridge_name, l.brand_product)
              AND n.canonical_name = r.target_name
        ) AND NOT EXISTS (
            SELECT 1 FROM public.receipt_lines l
            JOIN public.receipts receipt ON receipt.id = l.receipt_id AND receipt.fridge_id = c.fridge_id
            LEFT JOIN unique_names n ON n.input_name = btrim(l.standard_name)
            WHERE l.fridge_id = c.fridge_id AND receipt.status = 'confirmed'
              AND c.ingredient_name IN (l.raw_name, l.fridge_name, l.brand_product)
              AND n.canonical_name IS DISTINCT FROM r.target_name
        ))
    )
    INSERT INTO public.fridge_ingredients
        (fridge_id, lot_id, ingredient_name, display_name, quantity, unit,
         storage_method, use_by_date, is_available, created_by)
    SELECT fridge_id, lot_id, target_name, display_name,
           CASE WHEN total_quantity IS NULL THEN NULL ELSE 0 END, unit,
           storage_method, use_by_date, is_available, created_by
    FROM targets ORDER BY fridge_id, lot_id;
END;
$normalize$;
