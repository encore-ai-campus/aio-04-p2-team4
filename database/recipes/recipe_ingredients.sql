CREATE TABLE IF NOT EXISTS public.recipe_ingredients (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recipe_id uuid NOT NULL REFERENCES public.recipes(id) ON DELETE CASCADE,
    ingredient_name text NOT NULL CHECK (btrim(ingredient_name) <> ''),
    raw_ingredient text NOT NULL CHECK (btrim(raw_ingredient) <> ''),
    raw_text text NOT NULL CHECK (btrim(raw_text) <> ''),
    quantity_ver1 numeric(12,3) CHECK (quantity_ver1 > 0),
    unit_code_ver1 text CHECK (unit_code_ver1 IS NULL OR btrim(unit_code_ver1) <> ''),
    quantity_ver2 numeric(12,3) CHECK (quantity_ver2 > 0),
    unit_code_ver2 text CHECK (unit_code_ver2 IS NULL OR btrim(unit_code_ver2) <> ''),
    use_yn boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT recipe_ingredients_quantity_ver1_unit_check CHECK (
        unit_code_ver1 IS NULL OR quantity_ver1 IS NOT NULL
        OR unit_code_ver1 IN ('적당량','약간','적당히','조금')),
    CONSTRAINT recipe_ingredients_quantity_ver2_unit_check CHECK (
        unit_code_ver2 IS NULL OR quantity_ver2 IS NOT NULL
        OR unit_code_ver2 IN ('적당량','약간','적당히','조금'))
);
COMMENT ON COLUMN public.recipe_ingredients.quantity_ver1 IS '수량만 확인되면 단위 NULL로 보존. 범위는 사용자 요청에 따라 앞 숫자(하한) 사용.';
COMMENT ON COLUMN public.recipe_ingredients.unit_code_ver1 IS 'Ts와 ts는 구분해 보존. 적당량/약간 등은 수량 NULL인 단독 단위로 허용.';
CREATE INDEX IF NOT EXISTS recipe_ingredients_recipe_idx ON public.recipe_ingredients(recipe_id);
CREATE INDEX IF NOT EXISTS recipe_ingredients_name_idx ON public.recipe_ingredients(ingredient_name, recipe_id);
ALTER TABLE public.recipe_ingredients ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS recipe_ingredients_read ON public.recipe_ingredients;
CREATE POLICY recipe_ingredients_read ON public.recipe_ingredients FOR SELECT TO anon, authenticated
    USING (use_yn AND EXISTS (SELECT 1 FROM public.recipes r WHERE r.id = recipe_id AND r.use_yn));
GRANT SELECT ON public.recipe_ingredients TO anon, authenticated;
