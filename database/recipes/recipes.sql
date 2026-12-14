CREATE TABLE IF NOT EXISTS public.recipes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    title text NOT NULL CHECK (btrim(title) <> ''),
    source_recipe_id text NOT NULL UNIQUE CHECK (btrim(source_recipe_id) <> ''),
    cooking_method text,
    dish_type text,
    serving_weight_g numeric(10,3) CHECK (serving_weight_g > 0),
    energy_kcal numeric(10,3) CHECK (energy_kcal >= 0),
    carbohydrate_g numeric(10,3) CHECK (carbohydrate_g >= 0),
    protein_g numeric(10,3) CHECK (protein_g >= 0),
    fat_g numeric(10,3) CHECK (fat_g >= 0),
    sodium_mg numeric(10,3) CHECK (sodium_mg >= 0),
    source_hashtag text,
    cover_small_source_url text,
    cover_large_source_url text,
    ingredients_raw text,
    sodium_reduction_tip text,
    raw_payload jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    use_yn boolean NOT NULL DEFAULT true
);
COMMENT ON TABLE public.recipes IS '식약처 COOKRCP01 원본. 영양값은 원본 기준 보존; 확인 없이 100g/전체 인분으로 재해석하지 않음.';
ALTER TABLE public.recipes ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS recipes_read ON public.recipes;
CREATE POLICY recipes_read ON public.recipes FOR SELECT TO anon, authenticated USING (use_yn);
GRANT SELECT ON public.recipes TO anon, authenticated;
