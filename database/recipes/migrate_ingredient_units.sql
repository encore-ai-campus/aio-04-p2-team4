-- 기존의 수량/단위 동시 NULL 제약을 사용자 지정 규칙으로 완화한다. 재실행 가능.
ALTER TABLE public.recipe_ingredients
    DROP CONSTRAINT IF EXISTS recipe_ingredients_check,
    DROP CONSTRAINT IF EXISTS recipe_ingredients_check1,
    DROP CONSTRAINT IF EXISTS recipe_ingredients_quantity_ver1_unit_check,
    DROP CONSTRAINT IF EXISTS recipe_ingredients_quantity_ver2_unit_check;
ALTER TABLE public.recipe_ingredients
    ADD CONSTRAINT recipe_ingredients_quantity_ver1_unit_check CHECK (
        unit_code_ver1 IS NULL OR quantity_ver1 IS NOT NULL
        OR unit_code_ver1 IN ('적당량','약간','적당히','조금')),
    ADD CONSTRAINT recipe_ingredients_quantity_ver2_unit_check CHECK (
        unit_code_ver2 IS NULL OR quantity_ver2 IS NOT NULL
        OR unit_code_ver2 IN ('적당량','약간','적당히','조금'));
COMMENT ON COLUMN public.recipe_ingredients.quantity_ver1 IS '수량만 확인되면 단위 NULL로 보존. 범위는 사용자 요청에 따라 앞 숫자(하한) 사용.';
COMMENT ON COLUMN public.recipe_ingredients.unit_code_ver1 IS 'Ts와 ts는 구분해 보존. 적당량/약간 등은 수량 NULL인 단독 단위로 허용.';
